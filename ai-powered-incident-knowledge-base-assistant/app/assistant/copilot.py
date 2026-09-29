"""Incident Copilot - a role-aware chat assistant for engineers and KB admins.

Dialogue = a LangGraph StateGraph with a per-user checkpointer (conversation memory):

  START -> guard -> understand -> {greeting | thanks | help | resolve_issue | ticket_status | my_work | sla_risk |
                                   knowledge_queue | kb_stats | system_health | alerts | quality | forbidden | clarify} -> END

  guard       input guardrails (injection refused, secrets / personal data masked)
  understand  ML intent classifier + slot filling (ticket number); memory resolves "is *it* breached?" to the last
              ticket; low-confidence messages fall back to the in-app guide, then to KB retrieval confidence
  topics      deterministic tools over live data (tickets, SLA clocks, KB, proposals, health, Kafka alerts, evaluation)
              - answers are facts from the system, never generated, so the Copilot cannot hallucinate a ticket status
Role policy: admin-only topics (system health, alerts, quality) are refused for engineers.
"""
import json
import re
from datetime import datetime, timezone
from typing import TypedDict
from urllib.parse import quote

from app.assistant.guide import Guide
from app.assistant.intents import INTENT_ROLES, IntentClassifier, extract_ticket
from app.core.config import ROOT_DIR, get_settings
from app.core.guardrails import screen_input
from app.events.bus import publish
from app.observability.tracing import traceable

ACTIVE = ["open", "in_progress", "escalated"]
REFERENCE = re.compile(r"(it|its|it's|that|this|the ticket|that one|this one)", re.I)
FOLLOW_UP = re.compile(r"(breach\w*|status|resolved|closed|owner|owns|who|escalat\w*|update|tier|sla|assigned|progress)", re.I)
SUGGEST = {"engineer": ["What's in my queue?", "Any tickets about to breach SLA?", "The VPN keeps disconnecting for remote users",
                        "How do I escalate a ticket?", "Status of my proposals"],
           "admin": ["Is the system healthy?", "Any alerts?", "Pending proposals", "How good is the search?", "Any SLA breaches?"]}


class ChatState(TypedDict, total=False):
    message: str
    user: dict
    blocked: str | None
    intent: str
    confidence: float
    alternatives: list
    ticket_id: int | None
    last_ticket: int | None     # conversation memory (kept by the checkpointer between turns)
    turns: int
    reply: str
    actions: list
    suggestions: list


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _due(t: dict) -> str:
    if not t.get("sla_due_at"):
        return "no SLA"
    due = datetime.fromisoformat(t["sla_due_at"])
    due = due if due.tzinfo else due.replace(tzinfo=timezone.utc)
    if t.get("status") in ("resolved", "closed"):
        return "closed"
    h = (due - _now()).total_seconds() / 3600
    return f"**breached** {abs(h):.1f} h ago" if h < 0 else f"{h:.1f} h left"


def _ticket_line(t: dict) -> str:
    return (f"**{t['number']}** · {t['priority']} · {t['status'].replace('_', ' ')} · {t['support_tier']} · "
            f"{t.get('assignee') or 'unassigned'} · SLA {_due(t)} - {t['title'][:70]}")


class Copilot:
    def __init__(self, engine=None, workspace=None):
        from langgraph.checkpoint.memory import InMemorySaver
        from langgraph.graph import END, START, StateGraph

        s = get_settings()
        self._engine, self._ws = engine, workspace
        self.nlu = IntentClassifier(s.models_dir)
        self.guide = Guide()
        g = StateGraph(ChatState)
        g.add_node("guard", self.guard)
        g.add_node("understand", self.understand)
        topics = list(INTENT_ROLES) + ["forbidden", "clarify", "blocked"]
        for name in topics:
            g.add_node(name, getattr(self, f"t_{name}"))
            g.add_edge(name, END)
        g.add_edge(START, "guard")
        g.add_conditional_edges("guard", lambda st: "blocked" if st.get("blocked") else "understand", ["blocked", "understand"])
        g.add_conditional_edges("understand", self.route, topics)
        self.graph = g.compile(checkpointer=InMemorySaver())

    # lazy dependencies (the engine is heavy; tests inject their own)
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

    # ------------------------------------------------------------------ nodes
    def guard(self, st: ChatState) -> dict:
        g = screen_input(st["message"], get_settings().max_query_chars)
        return {"message": g.text, "blocked": g.reason if g.blocked else None, "turns": st.get("turns", 0) + 1,
                "intent": "blocked" if g.blocked else None, "confidence": None, "alternatives": [], "ticket_id": None}

    def understand(self, st: ChatState) -> dict:
        text, role = st["message"], st["user"]["role"]
        intent, conf, alts = self.nlu.predict(text)
        tid = extract_ticket(text)
        if tid and intent != "ticket_status" and conf < 0.6:
            intent, conf = "ticket_status", max(conf, 0.6)          # an explicit ticket number is strong evidence
        ticket_words = {"ticket_status", "sla_risk", "my_work"} & ({intent} | {a for a, _ in alts})
        if (not tid and st.get("last_ticket") and REFERENCE.search(text)
                and (ticket_words or FOLLOW_UP.search(text))):
            intent, conf = "ticket_status", max(conf, 0.7)            # follow-up about the ticket discussed before
        elif conf < 0.40:
            hit = self.guide.answer(text, role)
            if hit and hit[2] >= 0.35:
                intent, conf = "help", hit[2]
            else:  # does it look like an incident? use the retriever's calibrated out-of-scope gate as a second opinion
                rr = self.engine.retriever.search(text, top_k=3)
                intent, conf = ("resolve_issue", rr.confidence) if rr.in_scope else ("clarify", conf)
        return {"intent": intent, "confidence": round(conf, 3), "alternatives": alts, "ticket_id": tid,
                "last_ticket": tid or st.get("last_ticket")}

    def route(self, st: ChatState) -> str:
        intent = st["intent"]
        if INTENT_ROLES.get(intent) == "admin" and st["user"]["role"] != "admin":
            return "forbidden"
        return intent

    # ------------------------------------------------------------------ topics
    def _out(self, reply: str, actions: list | None = None, suggestions: list | None = None) -> dict:
        return {"reply": reply, "actions": actions or [], "suggestions": suggestions or []}

    def t_blocked(self, st):
        return self._out(f"I can't process that message: {st['blocked']} Ask me about an incident, a ticket or how to use the app.")

    def t_forbidden(self, st):
        return self._out("That topic is for knowledge-base admins. I can help with your tickets, SLA risks, incidents and how-to questions.",
                         suggestions=SUGGEST["engineer"][:3])

    def t_clarify(self, st):
        role = st["user"]["role"]
        return self._out("I'm not sure what you need. I can answer questions about **incidents** (describe the problem), **tickets** "
                         "(e.g. *status of TCK-00005*), your **queue** and **SLA risks**, **knowledge proposals**, or **how to use** any page.",
                         suggestions=SUGGEST.get(role, SUGGEST["engineer"]))

    def t_greeting(self, st):
        u = st["user"]
        who = "KB admin" if u["role"] == "admin" else f"{u.get('tier') or 'L1'} engineer"
        extra = " As an admin you can also ask about system health, alerts and search quality." if u["role"] == "admin" else ""
        return self._out(f"Hi {u.get('full_name') or u['username']} ({who}) - I'm the Incident Copilot. Describe a problem and I'll find the "
                         f"documented fix, or ask about a ticket, your queue, SLA risks or how to use the app.{extra}",
                         suggestions=SUGGEST.get(u["role"], SUGGEST["engineer"]))

    def t_thanks(self, st):
        return self._out("You're welcome - ask any time.")

    def t_help(self, st):
        hit = self.guide.answer(st["message"], st["user"]["role"])
        if not hit:
            return self.t_clarify(st)
        answer, link, _ = hit
        return self._out(answer, [{"label": "Open the page", "href": link}])

    def t_resolve_issue(self, st):
        r = self.engine.resolve(st["message"], include_triage=True, log_endpoint="copilot", use_llm=False)
        q = quote(st["message"][:300])
        if not r.in_scope or not r.resolution or not r.resolution.steps:
            return self._out("I couldn't find a sufficiently similar past incident, so I won't guess. You can propose a knowledge "
                             "article once it's solved, or create a ticket.",
                             [{"label": "Propose article", "href": "/kb/propose"}, {"label": "Create ticket", "href": "/tickets"}])
        res, tri = r.resolution, r.triage or {}
        rc = res.likely_root_causes[0].root_cause if res.likely_root_causes else "unknown"
        steps = "\n".join(f"{i}. {s.action} ({', '.join(s.citations[:2])})" for i, s in enumerate(res.steps[:4], 1))
        tri_line = (f"\n\nTriage: **{tri.get('category')}**, **{tri.get('priority')}**, team *{tri.get('assignment_group')}*, "
                    f"tier {tri.get('support_tier')}.") if tri else ""
        return self._out(f"Most likely root cause: **{rc}** (confidence {res.confidence:.2f}).\n\n{steps}{tri_line}\n\n"
                         f"Top match: {r.results[0].incident_id} - {r.results[0].title}.",
                         [{"label": "Full AI answer on Resolve", "href": f"/resolve?q={q}"}, {"label": "Create ticket", "href": "/tickets"}])

    def t_ticket_status(self, st):
        tid = st.get("ticket_id") or st.get("last_ticket")
        if not tid:
            return self._out("Which ticket? Give me the number, e.g. *status of TCK-00005*.")
        t = self.ws.get_ticket(int(tid))
        if not t:
            return self._out(f"I can't find TCK-{int(tid):05d}.")
        ev = [e for e in t.get("events", []) if e["kind"] not in ("comment",)][-3:]
        hist = "\n".join(f"- {e['ts'][:16].replace('T', ' ')} · {e['kind']} · {e['message'][:90]}" for e in ev)
        dup = f"\n\nPossible duplicate of {t['duplicate_of']}." if t.get("duplicate_of") else ""
        return self._out(f"{_ticket_line(t)}\n\nCategory {t['category']} · team {t['assignment_group']} · "
                         f"estimated fix time P50 {t.get('eta_p50') or '?'} h.\n\nLatest activity:\n{hist}{dup}",
                         [{"label": f"Open {t['number']}", "href": f"/tickets/{t['id']}"}],
                         ["Is it breached?", "What's in my queue?"])

    def t_my_work(self, st):
        u = st["user"]
        mine = self.ws.list_tickets(assignee=u["username"], status=ACTIVE)
        mine.sort(key=lambda t: t.get("sla_due_at") or "9")
        lines = "\n".join(f"- {_ticket_line(t)}" for t in mine[:6]) or "- nothing assigned to you right now"
        queue = ""
        if u.get("tier"):
            q = [t for t in self.ws.list_tickets(tier=u["tier"], status=ACTIVE) if t.get("assignee") != u["username"]]
            queue = f"\n\nYour **{u['tier']} queue** has {len(q)} other active ticket(s)."
        nxt = f"\n\nStart with **{mine[0]['number']}** - it has the nearest SLA deadline." if mine else ""
        return self._out(f"You have **{len(mine)}** active ticket(s):\n{lines}{queue}{nxt}",
                         [{"label": "Open Tickets", "href": "/tickets"}], ["Any tickets about to breach SLA?"])

    def t_sla_risk(self, st):
        u = st["user"]
        pool = self.ws.list_tickets(status=ACTIVE, assignee=None if u["role"] == "admin" else u["username"])
        risky = []
        for t in pool:
            if not t.get("sla_due_at"):
                continue
            due = datetime.fromisoformat(t["sla_due_at"])
            due = due if due.tzinfo else due.replace(tzinfo=timezone.utc)
            left = (due - _now()).total_seconds() / 3600
            total = float(t.get("sla_target_hrs") or 24)
            if left < 0 or left <= 0.2 * total:
                risky.append((left, t))
        risky.sort(key=lambda x: x[0])
        scope = "across all queues" if u["role"] == "admin" else "among your tickets"
        if not risky:
            return self._out(f"No ticket {scope} is breached or within 20% of its SLA. 👍")
        lines = "\n".join(f"- {_ticket_line(t)}" for _, t in risky[:8])
        breached = sum(1 for left, _ in risky if left < 0)
        return self._out(f"**{len(risky)}** ticket(s) {scope} need attention ({breached} breached):\n{lines}",
                         [{"label": "Open Tickets", "href": "/tickets"}])

    def t_knowledge_queue(self, st):
        u = st["user"]
        if u["role"] == "admin":
            pend = self.ws.candidates("pending")
            lines = "\n".join(f"- #{c['id']} {c['payload'].get('incident_title', '')[:60]} - curator: "
                              f"{(c['payload'].get('_curator') or {}).get('recommendation', 'n/a')}" for c in pend[:6])
            return self._out(f"**{len(pend)}** proposal(s) waiting for review." + (f"\n{lines}" if lines else ""),
                             [{"label": "Open approval queue", "href": "/admin/knowledge"}])
        mine = [c for c in self.ws.candidates() if c["submitted_by"] == u["username"]]
        lines = "\n".join(f"- #{c['id']} {c['payload'].get('incident_title', '')[:60]} - **{c['status']}**"
                          + (f" ({c['review_note']})" if c.get("review_note") else "") for c in mine[:6])
        return self._out(f"You have submitted **{len(mine)}** proposal(s)." + (f"\n{lines}" if lines else ""),
                         [{"label": "Propose article", "href": "/kb/propose"}])

    def t_kb_stats(self, st):
        k = self.engine.kb_stats()
        cats = ", ".join(f"{c} ({n})" for c, n in list(k["by_category"].items())[:5])
        rcs = "\n".join(f"- {rc} ({n})" for rc, n in list(k["top_root_causes"].items())[:5])
        return self._out(f"The knowledge base has **{k['incidents']:,}** incidents, {k['patterns']} failure patterns and "
                         f"{k['root_causes']} root causes.\n\nLargest categories: {cats}.\n\nMost frequent root causes:\n{rcs}",
                         [{"label": "Open Insights", "href": "/insights"}])

    def t_system_health(self, st):
        from app.events import get_bus
        from app.observability import tracing
        h = self.engine.health()
        llm, bus, ls = h["llm"], get_bus().status(), tracing.status()
        sel = "ML answer selector" if self.engine.selector.is_ml else "heuristic"
        lines = [f"- Knowledge base: **{h['incidents']:,}** incidents indexed ({h['vector_backend']}, reranker "
                 f"{'on' if h['reranker'] else 'off'}, ML models {'loaded' if h['models_loaded'] else 'missing'})",
                 f"- LLM gateway: {'enabled' if llm['enabled'] else 'offline'}, primary *{llm['primary_model']}*, "
                 f"{len(llm['fallback_models'])} fallbacks, circuit {'OPEN' if llm['circuit_open'] else 'closed'}; last resort = {sel}",
                 f"- Event bus: {bus['backend']}" + ((" (connected)" if bus.get("connected") else " (not connected)")
                                                      if bus["backend"] == "kafka" else ""),
                 f"- LangSmith tracing: {'on' if ls['enabled'] else 'off'}"]
        return self._out("System status:\n" + "\n".join(lines) + "\n\nTo prove the LLM answers right now, use **Test LLM chain**.",
                         [{"label": "Open System", "href": "/admin/system"}])

    def t_alerts(self, st):
        from app.workspace.service import streaming_overview
        o = streaming_overview(limit=5)
        if not o["alert_counts"]:
            return self._out("No alerts from the stream consumers yet (`python -m app.streaming.consumers`).",
                             [{"label": "Open System", "href": "/admin/system"}])
        counts = ", ".join(f"{k.replace('alert.', '').replace('_', ' ')}: {v}" for k, v in o["alert_counts"].items())
        latest = "\n".join(f"- {a['type'].replace('alert.', '').replace('_', ' ')} · {a.get('message', '')}" for a in o["alerts"][:5])
        return self._out(f"Alerts raised by the stream consumers - {counts}.\n\nLatest:\n{latest}",
                         [{"label": "Open System", "href": "/admin/system"}])

    def t_quality(self, st):
        p = ROOT_DIR / "reports/eval_results.json"
        fb = self.engine.feedback.stats()
        lines = []
        if p.exists():
            r = json.loads(p.read_text(encoding="utf-8"))
            best = r["retrieval_ablation"].get("Hybrid + rerank + expansion") or list(r["retrieval_ablation"].values())[-1]
            lines.append(f"- Retrieval: Hit@1 **{best['hit@1']}**, Hit@5 **{best['hit@5']}**, nDCG@10 {best['ndcg@10']}")
            lines.append(f"- Out-of-scope refusal {r['ood']['ood_refusal_rate']}, false refusal {r['ood']['false_refusal_rate']}")
            if r.get("fallback"):
                lines.append(f"- ML fallback: correct fix pattern {r['fallback']['ml']['pattern_accuracy']} vs rule "
                             f"{r['fallback']['heuristic']['pattern_accuracy']}")
            if r.get("scorecard"):
                lines.append(f"- Scorecard: **{r['scorecard']['passed']}/{r['scorecard']['total']}** quality gates passed")
        f = fb["feedback"]
        lines.append(f"- Feedback: {f['up'] or 0} 👍 / {f['down'] or 0} 👎; fix worked yes {f['fy'] or 0}, partly {f['fp'] or 0}, no {f['fn'] or 0}")
        return self._out("Quality:\n" + "\n".join(lines), [{"label": "Open Evaluation", "href": "/evaluation"}])

    # ------------------------------------------------------------------ entry point
    @traceable("chain", "copilot_chat")
    def chat(self, message: str, user: dict, thread_id: str = "default") -> dict:
        cfg = {"configurable": {"thread_id": f"{user['username']}:{thread_id}"}}  # users never share memory
        st = self.graph.invoke({"message": message, "user": user}, cfg)
        publish("query.assistant", {"intent": st.get("intent"), "confidence": st.get("confidence"), "role": user["role"],
                                  "blocked": bool(st.get("blocked"))}, key=user["username"])
        return {"reply": st["reply"], "intent": st.get("intent") or "blocked", "confidence": st.get("confidence"),
                "alternatives": st.get("alternatives", []), "actions": st.get("actions", []),
                "suggestions": st.get("suggestions") or [], "memory": {"last_ticket": st.get("last_ticket"), "turns": st.get("turns")},
                "thread_id": thread_id}


_copilot: Copilot | None = None


def get_copilot() -> Copilot:
    global _copilot
    if _copilot is None:
        _copilot = Copilot()
    return _copilot
