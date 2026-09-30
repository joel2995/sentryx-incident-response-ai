"""Rex - ResolveX's incident troubleshooter.

One job for every role: talk an incident through until it is fixed or properly handed over. The conversation is saved
with the ticket, so it travels L1 -> L2 -> L3 and ends as knowledge:

  L1     describes the problem; Rex asks 1-2 clarifying questions, then guides the documented fix one step at a time
  L2/L3  open the ticket and Rex picks up where the previous tier stopped: facts, steps already tried, causes left;
         L3 also gets recurrence and a problem-record draft
  Admin  turns a finished conversation into a knowledge-base article draft, and sees the conversations Rex could not
         solve (knowledge gaps)

How a turn is decided (a LangGraph StateGraph):
  guard -> understand -> {diagnose | answer | step_result | escalate | resolve_ticket | article | problem_record |
                          summary | restart | smalltalk | gaps | blocked} -> END
Diagnosis = hybrid retrieval + the ML answer selector -> candidate root causes with probabilities. Clarifying questions
are chosen by expected information gain over those candidates (Bayesian update from each cause's historical
incidents); facts are never generated, every step cites the incidents it comes from, and no LLM is required.
"""
import math
import re
from collections import Counter
from typing import TypedDict

from app.assistant.rex_nlu import RexNLU
from app.assistant.rex_store import RexStore
from app.core.config import get_settings
from app.core.guardrails import screen_input
from app.events.bus import publish
from app.observability.tracing import traceable

MAX_CANDIDATES, MAX_QUESTIONS, CONFIDENT, MIN_GAIN = 4, 2, 0.60, 0.12
CHANGE_WORDS = re.compile(r"\b(deploy|release|upgrade|update|patch|config|change|rotat|migrat|expir|renew|rollout|version)\w*", re.I)
CHECK_WORDS = re.compile(r"^(check|verify|identify|inspect|review|confirm|monitor|look|compare|run|trace|capture|test)\b", re.I)
CI_LABEL = {"app_server": "Application server", "db_server": "Database", "physical_server": "Physical server / hardware",
            "media_server": "Media server", "encoder_node": "Video encoder", "cdn_edge": "CDN / streaming edge",
            "batch_server": "Batch / scheduled jobs", "gateway": "API gateway / network", "vpn_gateway": "VPN",
            "identity": "Login / identity", "storage_array": "Storage", "load_balancer": "Load balancer"}
SCOPE = [("many", "Many users / the whole service"), ("some", "A team or some users"), ("one", "A single user or device")]
IMPACT_TO_SCOPE = {1: "many", 2: "some", 3: "one"}
STEP_REPLIES = [{"label": "✅ It worked", "action": "worked"}, {"label": "❌ Didn't work", "action": "failed"},
                {"label": "⏭ Skip step", "action": "skip"}, {"label": "⬆ Escalate", "action": "escalate"}]


# ---------------------------------------------------------------- probability helpers
def _norm(cands: list[dict]) -> None:
    live = [c for c in cands if not c.get("eliminated")]
    tot = sum(c["prob"] for c in live) or 1.0
    for c in cands:
        c["prob"] = 0.0 if c.get("eliminated") else round(c["prob"] / tot, 4)


def _entropy(ps: list[float]) -> float:
    return -sum(p * math.log2(p) for p in ps if p > 0)


def _live(state: dict) -> list[dict]:
    return sorted([c for c in state.get("candidates", []) if not c.get("eliminated")], key=lambda c: -c["prob"])


class Rex:
    def __init__(self, engine=None, workspace=None, store: RexStore | None = None, record_feedback: bool = True):
        """record_feedback=False for simulations: evaluation must never change what the live system learns,
        and never publishes events (the event log / Kafka stays a record of real traffic)."""
        s = get_settings()
        self.record_feedback = record_feedback
        self._engine, self._ws = engine, workspace
        self.store = store or RexStore(s.database_url)
        self.nlu = RexNLU(s.models_dir)
        self.graph = self._build_graph()

    # lazy heavy dependencies (tests inject their own)
    @property
    def engine(self):
        if self._engine is None:
            from app.engine import get_engine
            self._engine = get_engine()
        return self._engine

    @property
    def ws(self):
        if self._ws is None:
            from app.workspace.deps import get_workspace
            self._ws = get_workspace()
        return self._ws

    # ================================================================ diagnosis
    def _rc_rows(self, rc: str):
        df = self.engine.df
        return df[df["root_cause_id"] == rc]

    def diagnose(self, text: str) -> tuple[list[dict], float, dict]:
        """Candidate root causes for the problem, with probabilities from the ML answer selector."""
        eng = self.engine
        rr = eng.retriever.search(text, top_k=10)
        triage = {}
        if not rr.in_scope or not rr.hits:
            return [], rr.confidence, triage
        ranked = eng.selector.rank(eng.df, rr.hits, eng.rc_stats).head(MAX_CANDIDATES)
        cands = []
        for r in ranked.itertuples():
            hits = [h for h in rr.hits if eng.df.at[h.row, "root_cause_id"] == r.root_cause_id]
            best = eng.df.iloc[hits[0].row]
            cands.append({"rc": r.root_cause_id, "cause": best.root_cause, "pattern": best.pattern_id, "title": best.incident_title,
                          "category": best.category, "error": best.error_message, "prob": float(max(r.score, 1e-3)),
                          "steps": list(best.steps_list), "cites": [eng.df.at[h.row, "incident_id"] for h in hits][:3],
                          "workaround": best.workaround, "eliminated": False})
        _norm(cands)
        try:
            from app.schemas.models import TriageRequest
            t = eng.triage_svc.triage(TriageRequest(text=text))
            triage = {"category": t.category, "priority": t.priority, "team": t.assignment_group, "tier": t.support_tier}
        except Exception:  # noqa: BLE001 - triage is decoration here
            pass
        return cands, rr.confidence, triage

    # ================================================================ clarifying questions (information gain)
    def _likelihoods(self, qid: str, cands: list[dict]) -> tuple[list[tuple[str, str]], dict[str, dict[str, float]]]:
        """Answer options for a question and P(answer | cause) estimated from each cause's historical incidents."""
        lik: dict[str, dict[str, float]] = {}
        if qid == "scope":
            options = SCOPE
            for c in cands:
                cnt = Counter(IMPACT_TO_SCOPE.get(int(v), "some") for v in self._rc_rows(c["rc"])["impact"])
                tot = sum(cnt.values()) + len(options)
                lik[c["rc"]] = {k: (cnt[k] + 1) / tot for k, _ in options}
        elif qid == "change":
            options = [("yes", "Yes - right after a change"), ("no", "No recent change")]
            for c in cands:
                p = 0.85 if CHANGE_WORDS.search(c["cause"]) else 0.25
                lik[c["rc"]] = {"yes": p, "no": 1 - p}
        elif qid == "component":
            seen = Counter()
            for c in cands:
                seen.update(self._rc_rows(c["rc"])["ci_type"].tolist())
            keys = [k for k, _ in seen.most_common(4)]
            options = [(k, CI_LABEL.get(k, k.replace("_", " ").title())) for k in keys]
            for c in cands:
                cnt = Counter(self._rc_rows(c["rc"])["ci_type"])
                tot = sum(cnt.values()) + len(options)
                lik[c["rc"]] = {k: (cnt[k] + 1) / tot for k, _ in options}
        elif qid == "environment":
            options = [("Production", "Production"), ("Staging", "Staging / test"), ("DR", "Disaster-recovery site")]
            for c in cands:
                cnt = Counter(self._rc_rows(c["rc"])["environment"])
                tot = sum(cnt.values()) + len(options)
                lik[c["rc"]] = {k: (cnt[k] + 1) / tot for k, _ in options}
        else:  # "cause": which description sounds closest - decisive when the top causes share a failure pattern
            top = cands[:3]
            options = [(c["rc"], c["cause"][:90]) for c in top]
            for c in cands:
                lik[c["rc"]] = {k: (0.8 if k == c["rc"] else 0.2 / max(1, len(top) - 1)) for k, _ in options}
        return options, lik

    def _gain(self, qid: str, cands: list[dict]) -> float:
        options, lik = self._likelihoods(qid, cands)
        if len(options) < 2:
            return 0.0
        prior = [c["prob"] for c in cands]
        h0, exp_h = _entropy(prior), 0.0
        for k, _ in options:
            pa = sum(c["prob"] * lik[c["rc"]][k] for c in cands)
            if pa > 0:
                exp_h += pa * _entropy([c["prob"] * lik[c["rc"]][k] / pa for c in cands])
        return h0 - exp_h

    def _next_question(self, state: dict) -> dict | None:
        cands = _live(state)
        asked = set(state.get("asked", []))
        if len(cands) < 2 or cands[0]["prob"] >= CONFIDENT or len(asked) >= MAX_QUESTIONS:
            return None
        gains = {q: self._gain(q, cands) for q in ("scope", "change", "component", "environment") if q not in asked}
        best = max(gains, key=gains.get) if gains else None
        if best is None or gains[best] < MIN_GAIN:
            if "cause" in asked or cands[1]["prob"] < 0.15:
                return None
            best = "cause"
        options, _ = self._likelihoods(best, cands)
        prompts = {"scope": "How many people are affected?",
                   "change": "Did it start right after a change - a deployment, upgrade, config or certificate change?",
                   "component": "Which part of the system is affected?", "environment": "Which environment is it in?",
                   "cause": "Which of these sounds closest to what you're seeing?"}
        return {"id": best, "text": prompts[best], "options": [{"value": k, "label": v} for k, v in options],
                "gain": round(gains.get(best, 0.0), 3)}

    def _apply_answer(self, state: dict, qid: str, value: str | None) -> str:
        cands = _live(state)
        state.setdefault("asked", []).append(qid)
        if not value:
            return "No problem - I'll keep all possibilities open."
        options, lik = self._likelihoods(qid, cands)
        labels = dict(options)
        for c in cands:
            c["prob"] *= lik[c["rc"]].get(value, 1.0)
        _norm(state["candidates"])
        state.setdefault("facts", {})[qid] = labels.get(value, value)
        return f"Noted: **{labels.get(value, value)}**."

    @staticmethod
    def _match_option(text: str, question: dict) -> str | None:
        t = text.lower().strip()
        if re.search(r"\b(not sure|don'?t know|no idea|unsure|skip)\b", t):
            return ""
        if question["id"] == "change":
            if re.match(r"^(y|yes|yeah|yep|correct|right)\b", t) or "after" in t or "deploy" in t or "upgrade" in t:
                return "yes"
            if re.match(r"^(n|no|nope|none)\b", t):
                return "no"
        for i, o in enumerate(question["options"], 1):
            words = [w for w in re.findall(r"[a-z]{3,}", o["label"].lower()) if w not in {"the", "and", "with", "after"}]
            if t == str(i) or o["value"].lower() in t or (words and sum(w in t for w in words) >= max(1, len(words) // 3)):
                return o["value"]
        return None

    # ================================================================ guidance
    def _current(self, state: dict) -> tuple[dict | None, int | None]:
        tried = {(t["rc"], t["step"]) for t in state.get("tried", [])}
        for c in _live(state):
            for i in range(len(c["steps"])):
                if (c["rc"], i) not in tried:
                    return c, i
        return None, None

    def _guide(self, state: dict, lead: str = "") -> tuple[str, list, list]:
        q = self._next_question(state)
        if q:
            state["pending"] = q
            state["status"] = "diagnosing"
            opts = "\n".join(f"{i}. {o['label']}" for i, o in enumerate(q["options"], 1))
            quick = [{"label": o["label"][:48], "action": "answer", "value": o["value"]} for o in q["options"]] + \
                    [{"label": "Not sure", "action": "answer", "value": ""}]
            return (f"{lead}{self._candidates_line(state)}\n\nTo narrow it down: **{q['text']}**\n{opts}", quick, [])
        state["pending"] = None
        c, i = self._current(state)
        if c is None:
            state["status"] = "stuck"
            return (f"{lead}I've run out of documented fixes for the likely causes. The best next move is to **escalate** "
                    "- I'll hand over everything we've established and tried.", [], self._actions(state))
        state["status"] = "guiding"
        state["current"] = {"rc": c["rc"], "step": i}
        cites = ", ".join(c["cites"][:2])
        head = f"Most likely cause: **{c['cause']}** ({c['prob']:.0%})." if i == 0 else f"Next, still for *{c['cause'][:70]}*:"
        return (f"{lead}{head}\n\n**Step {i + 1} of {len(c['steps'])}:** {c['steps'][i]} ({cites})\n\nDid it work?",
                STEP_REPLIES, self._actions(state))

    def _candidates_line(self, state: dict) -> str:
        return "Possible causes: " + " · ".join(f"{c['cause'][:60]} **{c['prob']:.0%}**" for c in _live(state)[:3])

    def _actions(self, state: dict) -> list[dict]:
        acts = [{"label": "⬆ Escalate with handoff", "action": "escalate"}] if state.get("status") != "resolved" else []
        if state.get("status") == "resolved":
            if state.get("ticket_id") and not state.get("ticket_resolved"):
                acts.append({"label": "✔ Resolve ticket", "action": "resolve_ticket"})
            acts.append({"label": "📘 Propose KB article", "action": "article"})
        if state.get("viewer_tier") == "L3" or state.get("viewer_role") == "admin":
            acts.append({"label": "🧩 Draft problem record", "action": "problem_record"})
        return acts

    # ================================================================ summaries (the handoff)
    def summary(self, state: dict) -> str:
        facts = "; ".join(f"{k}: {v}" for k, v in (state.get("facts") or {}).items()) or "none recorded"
        tried = state.get("tried", [])
        lines = [f"- {t['tier'] or ''} {t['who']}: {t['text'][:90]} → {'✅' if t['result'] == 'worked' else '❌' if t['result'] == 'failed' else '⏭'}"
                 for t in tried[-8:]]
        live = _live(state)
        remaining = ", ".join(f"{c['cause'][:60]} ({c['prob']:.0%})" for c in live[:3]) or "none"
        ruled_out = ", ".join(c["cause"][:50] for c in state.get("candidates", []) if c.get("eliminated")) or "none"
        return (f"**Problem:** {state.get('problem', '')[:200]}\n\n**Facts:** {facts}\n\n**Steps tried:**\n" +
                ("\n".join(lines) if lines else "- none yet") + f"\n\n**Ruled out:** {ruled_out}\n\n**Still possible:** {remaining}")

    def _catch_up(self, state: dict, user: dict) -> str:
        """First time a new tier / role opens the conversation: pick up where the previous tier stopped."""
        tier = user.get("tier") if user["role"] != "admin" else "admin"
        prev = [t for t in state.get("tried", [])]
        who = ", ".join(sorted({t["tier"] or t["who"] for t in prev})) or "the previous engineer"
        live = _live(state)
        if user["role"] == "admin":
            if state.get("status") == "resolved":
                return f"This incident was solved. {self.summary(state)}\n\nYou can turn it into a knowledge-base article."
            return f"Rex couldn't close this one yet - a possible knowledge gap.\n\n{self.summary(state)}"
        text = f"Picking up from **{who}**.\n\n{self.summary(state)}"
        if tier == "L2" and live:
            done = {t["text"] for t in state.get("tried", [])}
            checks = [s for c in live[:2] for s in c["steps"] if CHECK_WORDS.match(s) and s not in done][:3]
            if checks:
                text += "\n\n**Diagnostic checks for the remaining causes:**\n" + "\n".join(f"- {s}" for s in checks)
        if tier == "L3" and live:
            rows = self._rc_rows(live[0]["rc"])
            text += (f"\n\n**Recurrence:** this root cause appears in **{len(rows)}** past incidents "
                     f"(reopened {rows['reopen_count'].gt(0).mean():.0%} of the time) - a permanent fix is worth it. "
                     "Use *Draft problem record* when ready.")
        return text

    # ================================================================ actions
    def _publish(self, kind: str, data: dict, key: str) -> None:
        if self.record_feedback:  # simulations stay out of the event log
            publish(kind, data, key=key)

    def _record_fix(self, state: dict, cand: dict, worked: str) -> None:
        if not self.record_feedback:
            return
        try:
            self.engine.feedback.add_feedback(query=state.get("problem", "")[:500], incident_id=cand["cites"][0] if cand["cites"] else None,
                                              fix_worked=worked, comment=f"Rex conversation #{state.get('id')}")
        except Exception:  # noqa: BLE001
            pass

    def _escalate(self, state: dict, user: dict) -> tuple[str, list, list]:
        from app.workspace import service
        summary = self.summary(state)
        tid = state.get("ticket_id")
        if not tid:
            t = service.create_ticket(self.ws, user["username"], state.get("problem", "Incident")[:120],
                                      f"{state.get('problem', '')}\n\nRex troubleshooting so far:\n{summary}", "Production", None,
                                      [c for cand in _live(state) for c in cand["cites"]][:5], user.get("tier"))
            tid = t["id"]
            state["ticket_id"], state["ticket_number"] = tid, t["number"]
        self.ws.add_event(tid, user["username"], "comment", f"[Rex handoff]\n{summary}"[:3900])
        try:
            t = service.escalate_ticket(self.ws, user["username"], tid, "Rex: documented fixes tried at this tier did not resolve it")
        except ValueError as e:
            return f"{e}", [], self._actions(state)
        self.ws.audit(user["username"], user["role"], "ticket_escalated", t["number"], {"via": "rex", "final_tier": t["support_tier"]})
        state["status"] = "escalated"
        return (f"Escalated **{t['number']}** to **{t['support_tier']}** ({t['assignee']}). The handoff includes the facts, "
                f"every step tried and the causes still open - {t['support_tier']} will pick up right here.", [],
                [{"label": f"Open {t['number']}", "href": f"/tickets/{tid}"}])

    def _resolve_ticket(self, state: dict, user: dict) -> tuple[str, list, list]:
        from app.workspace import service
        tid = state.get("ticket_id")
        if not tid:
            return "This conversation isn't linked to a ticket - nothing to close.", [], self._actions(state)
        worked = [t for t in state.get("tried", []) if t["result"] == "worked"]
        cand = next((c for c in state["candidates"] if worked and c["rc"] == worked[-1]["rc"]), _live(state)[0] if _live(state) else None)
        steps = [t["text"] for t in state.get("tried", []) if cand and t["rc"] == cand["rc"] and t["result"] != "skipped"]
        service.resolve_ticket(self.ws, user["username"], tid, f"Resolved with Rex.\n{self.summary(state)}"[:3900],
                               cand["cause"] if cand else "see notes", steps or ["see notes"], "yes", False,
                               cand.get("error") if cand else None, None)
        self.ws.audit(user["username"], user["role"], "ticket_resolved", state.get("ticket_number") or str(tid), {"via": "rex"})
        state["ticket_resolved"] = True
        return f"Ticket **{state.get('ticket_number')}** is resolved, with the working steps recorded.", [], self._actions(state)

    def _article(self, state: dict, user: dict) -> tuple[str, list, list]:
        from app.workspace import service
        worked = [t for t in state.get("tried", []) if t["result"] == "worked"]
        if not worked:
            return "Let's find a fix that works first - then I can turn it into an article.", [], self._actions(state)
        cand = next(c for c in state["candidates"] if c["rc"] == worked[-1]["rc"])
        steps = [t["text"] for t in state["tried"] if t["rc"] == cand["rc"] and t["result"] != "skipped"]
        facts = "; ".join(f"{k}: {v}" for k, v in (state.get("facts") or {}).items())
        payload = service.article_payload(user["username"], cand["title"] if len(state.get("problem", "")) < 12 else state["problem"][:120],
                                          f"{state.get('problem', '')}" + (f" ({facts})" if facts else ""), cand["cause"], steps,
                                          cand["category"], cand.get("error"), workaround=cand.get("workaround"), prefix="R")
        cid = service.add_reviewed_candidate(self.ws, "rex", user["username"], payload, ticket_id=state.get("ticket_id"))
        self.ws.audit(user["username"], user["role"], "kb_proposed", f"candidate #{cid}", {"via": "rex"})
        rec = (self.ws.get_candidate(cid)["payload"].get("_curator") or {}).get("recommendation", "review")
        state["article_candidate"] = cid
        return (f"Drafted knowledge-base article **#{cid}** from this conversation (curator agent: *{rec}*). "
                "It's in the admin approval queue.", [], [{"label": "Open approval queue", "href": "/admin/knowledge"}]
                if user["role"] == "admin" else [])

    def _problem_record(self, state: dict, user: dict) -> tuple[str, list, list]:
        live = _live(state) or state.get("candidates", [])
        worked = [t for t in state.get("tried", []) if t["result"] == "worked"]
        cand = next((c for c in state["candidates"] if worked and c["rc"] == worked[-1]["rc"]), live[0] if live else None)
        if not cand:
            return "I need a likely root cause first.", [], []
        rows = self._rc_rows(cand["rc"])
        record = {"title": f"Problem: {cand['cause'][:100]}", "root_cause": cand["cause"], "recurrence": int(len(rows)),
                  "reopen_rate": round(float(rows["reopen_count"].gt(0).mean()), 3),
                  "permanent_fix": cand["steps"][-2:] if len(cand["steps"]) > 1 else cand["steps"],
                  "prevention": f"Add monitoring and an alert for '{(cand.get('error') or cand['title'])[:80]}'; review after the fix",
                  "evidence": cand["cites"], "ticket": state.get("ticket_number")}
        if state.get("ticket_id"):
            self.ws.add_event(state["ticket_id"], user["username"], "problem_record", f"Problem record drafted with Rex: {record['title']}", record)
        state["problem_record"] = record
        fix = "\n".join(f"- {s}" for s in record["permanent_fix"])
        return (f"**{record['title']}**\n\nRecurrence: {record['recurrence']} past incidents (reopened {record['reopen_rate']:.0%}).\n\n"
                f"**Permanent fix:**\n{fix}\n\n**Prevention:** {record['prevention']}\n\nEvidence: {', '.join(record['evidence'])}", [], [])

    # ================================================================ the turn graph (LangGraph)
    def _build_graph(self):
        from langgraph.graph import END, START, StateGraph

        class Turn(TypedDict, total=False):
            text: str
            action: str | None
            value: str | None
            user: dict
            state: dict
            intent: str
            said: str
            blocked: str | None
            reply: str
            quick: list
            actions: list

        g = StateGraph(Turn)
        g.add_node("guard", self.n_guard)
        g.add_node("understand", self.n_understand)
        handlers = ["diagnose", "answer", "step_result", "escalate", "resolve_ticket", "article", "problem_record",
                    "summary", "restart", "smalltalk", "gaps", "blocked"]
        for h in handlers:
            g.add_node(h, getattr(self, f"n_{h}"))
            g.add_edge(h, END)
        g.add_edge(START, "guard")
        g.add_conditional_edges("guard", lambda t: "blocked" if t.get("blocked") else "understand", ["blocked", "understand"])
        g.add_conditional_edges("understand", lambda t: t["intent"], handlers)
        return g.compile()

    def n_guard(self, t):
        if t.get("action") or not t.get("text"):
            return {}
        g = screen_input(t["text"], get_settings().max_query_chars)
        return {"text": g.text, "blocked": g.reason if g.blocked else None}

    def n_understand(self, t):
        st, action = t["state"], t.get("action")
        if action:
            return {"intent": {"worked": "step_result", "failed": "step_result", "skip": "step_result"}.get(action, action)}
        text = t.get("text") or ""
        pending = st.get("pending")
        if pending:
            value = self._match_option(text, pending)
            if value is not None:
                return {"intent": "answer", "value": value}
        intent, conf = self.nlu.predict(text)
        if not st.get("problem") and intent not in ("greeting", "thanks", "gaps"):
            return {"intent": "diagnose"}
        if intent in ("worked", "failed", "skip"):
            if st.get("status") != "guiding":
                return {"intent": "smalltalk"}
            return {"intent": "step_result", "action": intent}
        if intent == "problem":
            return {"intent": "diagnose" if conf >= 0.45 or st.get("status") in ("resolved", "escalated", "stuck") else "smalltalk"}
        return {"intent": {"greeting": "smalltalk", "thanks": "smalltalk"}.get(intent, intent), "said": intent}

    def n_blocked(self, t):
        return {"reply": f"I can't process that: {t['blocked']} Describe the incident in your own words.", "quick": [], "actions": []}

    def n_diagnose(self, t):
        st, text = t["state"], t.get("text") or ""
        cands, conf, triage = self.diagnose(text)
        st.update(problem=text, candidates=cands, tried=[], asked=[], facts={}, pending=None, current=None, triage=triage,
                  confidence=round(conf, 3))
        if not cands:
            st["status"] = "stuck"
            return {"reply": "I couldn't find a sufficiently similar past incident, so I won't guess. Escalate it with the details, "
                             "and once it's solved it can become a knowledge-base article.", "quick": [], "actions": self._actions(st)}
        tri = (f"Triage: **{triage['category']} · {triage['priority']}**, team *{triage['team']}*.\n\n" if triage else "")
        reply, quick, actions = self._guide(st, tri)
        return {"reply": reply, "quick": quick, "actions": actions}

    def n_answer(self, t):
        st = t["state"]
        pending = st.get("pending")
        if not pending:
            return self.n_smalltalk(t)
        note = self._apply_answer(st, pending["id"], t.get("value"))
        reply, quick, actions = self._guide(st, note + " ")
        return {"reply": reply, "quick": quick, "actions": actions}

    def n_step_result(self, t):
        st, user, result = t["state"], t["user"], t.get("action")
        cur = st.get("current")
        if not cur:
            return self.n_smalltalk(t)
        cand = next(c for c in st["candidates"] if c["rc"] == cur["rc"])
        st.setdefault("tried", []).append({"rc": cand["rc"], "step": cur["step"], "text": cand["steps"][cur["step"]],
                                           "result": {"skip": "skipped"}.get(result, result), "who": user["username"],
                                           "tier": user.get("tier") or user["role"]})
        if result == "worked":
            st["status"], st["current"] = "resolved", None
            self._record_fix(st, cand, "yes")
            self._publish("ticket.rex_resolved" if st.get("ticket_id") else "query.rex_resolved",
                          {"conversation": st.get("id"), "rc": cand["rc"], "tier": user.get("tier")}, key=str(st.get("ticket_id") or st.get("id")))
            return {"reply": f"Great - resolved by: *{cand['steps'][cur['step']]}* (cause: **{cand['cause']}**). "
                             "I've recorded that this fix worked, so it ranks higher next time.", "quick": [], "actions": self._actions(st)}
        tried_here = {x["step"] for x in st["tried"] if x["rc"] == cand["rc"]}
        lead = ""
        if len(tried_here) >= len(cand["steps"]):
            cand["eliminated"] = True
            _norm(st["candidates"])
            if any(x["result"] == "failed" for x in st["tried"] if x["rc"] == cand["rc"]):
                self._record_fix(st, cand, "no")
            lead = f"That rules out *{cand['cause'][:80]}*. "
        reply, quick, actions = self._guide(st, lead)
        return {"reply": reply, "quick": quick, "actions": actions}

    def n_escalate(self, t):
        reply, quick, actions = self._escalate(t["state"], t["user"])
        return {"reply": reply, "quick": quick, "actions": actions}

    def n_resolve_ticket(self, t):
        reply, quick, actions = self._resolve_ticket(t["state"], t["user"])
        return {"reply": reply, "quick": quick, "actions": actions}

    def n_article(self, t):
        reply, quick, actions = self._article(t["state"], t["user"])
        return {"reply": reply, "quick": quick, "actions": actions}

    def n_problem_record(self, t):
        reply, quick, actions = self._problem_record(t["state"], t["user"])
        return {"reply": reply, "quick": quick, "actions": actions}

    def n_summary(self, t):
        return {"reply": self.summary(t["state"]) if t["state"].get("problem") else "Nothing yet - describe the incident to start.",
                "quick": [], "actions": self._actions(t["state"])}

    def n_restart(self, t):
        st = t["state"]
        for k in ("problem", "candidates", "tried", "asked", "facts", "pending", "current", "triage"):
            st.pop(k, None)
        st["status"] = "diagnosing"
        return {"reply": "Fresh start - describe the incident in your own words.", "quick": [], "actions": []}

    def n_smalltalk(self, t):
        st = t["state"]
        if t.get("said") == "thanks":
            return {"reply": "Any time. 👍", "quick": [], "actions": []}
        if st.get("status") == "guiding" and st.get("current"):
            reply, quick, actions = self._guide(st, "Let's continue. ")
            return {"reply": reply, "quick": quick, "actions": actions}
        if st.get("pending"):
            q = st["pending"]
            return {"reply": f"Pick one of the options, or say *not sure*: **{q['text']}**",
                    "quick": [{"label": o["label"][:48], "action": "answer", "value": o["value"]} for o in q["options"]], "actions": []}
        return {"reply": "I'm **Rex**, the ResolveX troubleshooter. Describe the incident in your own words - I'll ask one or two "
                         "questions, guide the documented fix step by step, and if it's not solved I'll hand it over to the next tier "
                         "with everything we tried.", "quick": [], "actions": []}

    def n_gaps(self, t):
        if t["user"]["role"] != "admin":
            return {"reply": "Knowledge gaps are for KB admins.", "quick": [], "actions": []}
        rows = self.store.unresolved(8)
        if not rows:
            return {"reply": "No unresolved Rex conversations - no gaps right now.", "quick": [], "actions": []}
        lines = "\n".join(f"- #{r['id']} {r['title'][:70]} ({r['status']})" for r in rows)
        return {"reply": f"Conversations Rex couldn't close (candidates for new articles):\n{lines}", "quick": [], "actions": []}

    # ================================================================ public API
    def view(self, conv: dict) -> dict:
        st = conv["state"]
        cur = st.get("current")
        cand = next((c for c in st.get("candidates", []) if cur and c["rc"] == cur["rc"]), None)
        return {"id": conv["id"], "ticket_id": conv.get("ticket_id"), "ticket_number": st.get("ticket_number"),
                "status": conv["status"], "title": conv.get("title"), "problem": st.get("problem"), "facts": st.get("facts", {}),
                "triage": st.get("triage"), "pending": st.get("pending"),
                "candidates": [{"cause": c["cause"], "prob": c["prob"], "title": c["title"], "eliminated": c.get("eliminated", False),
                                "steps": len(c["steps"])} for c in sorted(st.get("candidates", []), key=lambda c: -c["prob"])],
                "current": {"cause": cand["cause"], "step": cur["step"] + 1, "total": len(cand["steps"]), "text": cand["steps"][cur["step"]],
                            "cites": cand["cites"]} if cand else None,
                "tried": st.get("tried", []), "messages": conv.get("messages", [])}

    def open_for_ticket(self, ticket_id: int, user: dict) -> dict:
        """Get (or start) the conversation that belongs to a ticket; a new tier/role gets a catch-up message."""
        conv = self.store.by_ticket(ticket_id)
        t = self.ws.get_ticket(ticket_id)
        if conv is None:
            state = {"ticket_id": ticket_id, "ticket_number": t["number"], "seen": [f"{user['role']}:{user.get('tier')}"]}
            conv = self.store.create(user["username"], t["title"], state, ticket_id=ticket_id)
            problem = f"{t['title']}. {t.get('description') or ''}".strip()
            return self.turn(conv["id"], user, text=problem, author_note="(ticket description)")
        st, key = conv["state"], f"{user['role']}:{user.get('tier')}"
        if key not in st.get("seen", []) and st.get("problem"):
            st.setdefault("seen", []).append(key)
            st.update(viewer_tier=user.get("tier"), viewer_role=user["role"])
            text, quick, actions = self._catch_up(st, user), [], self._actions(st)
            if user["role"] != "admin" and st.get("status") in ("escalated", "stuck", "guiding", "diagnosing") and st.get("candidates"):
                nxt, quick, actions = self._guide(st, "")          # continue straight into the next untried step
                text += "\n\n---\n\n" + nxt
            self.store.add_message(conv["id"], "rex", text, meta={"quick": quick, "actions": actions})
            self.store.save(conv["id"], st, status=st.get("status"))
        return self.view(self.store.get(conv["id"]))

    def start(self, user: dict, text: str | None = None) -> dict:
        conv = self.store.create(user["username"], (text or "New conversation")[:200], {"seen": [f"{user['role']}:{user.get('tier')}"]})
        if text:
            return self.turn(conv["id"], user, text=text)
        return self.view(conv)

    @traceable("chain", "rex_turn")
    def turn(self, cid: int, user: dict, text: str | None = None, action: str | None = None, value: str | None = None,
             author_note: str | None = None) -> dict:
        conv = self.store.get(cid)
        st = conv["state"]
        st.update(id=cid, viewer_tier=user.get("tier"), viewer_role=user["role"])
        shown = text or next((q["label"] for q in (st.get("pending") or {}).get("options", []) if q["value"] == value), None) or \
            {"worked": "✅ It worked", "failed": "❌ Didn't work", "skip": "⏭ Skip step", "escalate": "⬆ Escalate",
             "resolve_ticket": "✔ Resolve ticket", "article": "📘 Propose KB article", "problem_record": "🧩 Draft problem record",
             "answer": "Not sure"}.get(action or "", action or "")
        out = self.graph.invoke({"text": text, "action": action, "value": value, "user": user, "state": st})
        g = screen_input(text, get_settings().max_query_chars).text if text else shown  # store the masked text only
        self.store.add_message(cid, "user", (g + (f" {author_note}" if author_note else ""))[:4000], user["username"], user["role"], user.get("tier"))
        self.store.add_message(cid, "rex", out["reply"], meta={"quick": out.get("quick", []), "actions": out.get("actions", [])})
        self.store.save(cid, st, status=st.get("status"), ticket_id=st.get("ticket_id"),
                        title=st.get("problem")[:200] if st.get("problem") else None)
        self._publish("query.rex", {"conversation": cid, "intent": out.get("intent"), "status": st.get("status"), "role": user["role"],
                                    "tier": user.get("tier")}, key=str(cid))
        return self.view(self.store.get(cid))


_rex: Rex | None = None


def get_rex() -> Rex:
    global _rex
    if _rex is None:
        _rex = Rex()
    return _rex
