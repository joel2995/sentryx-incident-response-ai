"""IT-support workflow on top of the engine: tickets, escalation, closed-loop KB learning, reindex jobs, admin KPIs."""
import csv
import threading
import time
from datetime import datetime, timezone

import pandas as pd

from app.core.config import get_settings
from app.core.logging import get_logger
from app.engine import get_engine, reload_engine
from app.retrieval.index import build_index
from app.schemas.models import TriageRequest
from app.workspace.store import WorkspaceStore

log = get_logger(__name__)
DUPLICATE_SIM = 0.88
KB_COLUMNS = ["incident_id", "ticket_id", "source", "pattern_id", "root_cause_id", "kb_article_id", "category", "subcategory",
              "incident_title", "short_description", "description", "error_message", "ci_name", "ci_type", "ci_category",
              "environment", "region", "contact_type", "impact", "urgency", "priority", "assignment_group", "support_tier",
              "assigned_to", "status", "opened_at", "resolved_at", "closed_at", "resolution_time_hrs", "sla_target_hrs",
              "made_sla", "reassignment_count", "reopen_count", "root_cause", "resolution_summary", "resolution_steps",
              "workaround", "resolution_notes", "closure_code", "tags", "seed_original_category", "seed_original_description"]


def _naive(ts: str) -> str:
    """ISO (UTC, tz-aware) -> 'YYYY-MM-DD HH:MM:SS', the KB's timestamp format."""
    return datetime.fromisoformat(ts).astimezone(timezone.utc).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- tickets
def find_duplicates(ws: WorkspaceStore, text: str) -> list[dict]:
    """Semantic duplicate detection against currently open tickets."""
    open_t = ws.list_tickets(status=["open", "in_progress", "escalated"])
    if not open_t:
        return []
    emb = get_engine().embedder
    q = emb.encode_docs([text])[0]
    m = emb.encode_docs([f"{t['title']}. {t['description']}" for t in open_t])
    sims = m @ q
    out = [{"number": t["number"], "id": t["id"], "title": t["title"], "status": t["status"], "similarity": round(float(s), 3)}
           for t, s in zip(open_t, sims) if s >= DUPLICATE_SIM]
    return sorted(out, key=lambda d: -d["similarity"])[:3]


def create_ticket(ws: WorkspaceStore, actor: str, title: str, description: str, environment: str,
                  resolution: dict | None, similar_incidents: list[str] | None, actor_tier: str | None = None) -> dict:
    from app.core.guardrails import mask_sensitive
    eng = get_engine()
    title, description = mask_sensitive(title)[0], mask_sensitive(description)[0]  # tickets never store secrets / PII
    text = f"{title}. {description}".strip()
    tri = eng.triage_svc.triage(TriageRequest(text=text, environment=environment))
    if resolution is None:  # created directly (not from the Resolve page): attach a suggestion now
        r = eng.resolve(text, include_triage=False, log_endpoint=None, use_llm=False)  # instant, grounded; LLM answer on /resolve
        resolution = r.resolution.model_dump() if r.resolution else None
        similar_incidents = [h.incident_id for h in r.results]
    dups = find_duplicates(ws, text)
    # ITIL tiered model: every ticket enters at the service desk (L1); P1 and security go straight to L2.
    # The triage model's recommended resolver tier is recorded and drives escalation decisions.
    start_tier = "L2" if tri.priority == "P1" or tri.category == "Security" else "L1"
    t = ws.create_ticket(actor, title=title, description=description, priority=tri.priority, category=tri.category,
                         assignment_group=tri.assignment_group, support_tier=start_tier, environment=environment,
                         sla_target_hrs=tri.sla_target_hrs, sla_breach_risk=tri.sla_breach_risk, eta_p50=tri.eta_hours["p50"],
                         eta_p90=tri.eta_hours["p90"], suggested_resolution=resolution,
                         similar_incidents=similar_incidents or tri.similar_incidents,
                         duplicate_of=dups[0]["number"] if dups else None)
    ws.add_event(t["id"], "triage-agent", "triage",
                 f"Auto-triaged: {tri.category} · {tri.priority} · {tri.assignment_group} · starts at {start_tier} "
                 f"(model recommends resolution at {tri.support_tier}; SLA breach risk {tri.sla_breach_risk:.0%}, "
                 f"ETA p50 {tri.eta_hours['p50']} h)", tri.model_dump())
    owner = actor if actor_tier == start_tier else (ws.least_loaded_engineer(start_tier) or actor)
    if owner != t["assignee"]:
        ws.update_ticket(t["id"], "system", "assigned", f"Assigned to {owner} ({start_tier} queue)", assignee=owner)
    if dups:
        ws.add_event(t["id"], "system", "duplicate", f"Possible duplicate of {dups[0]['number']} (similarity {dups[0]['similarity']})",
                     {"duplicates": dups})
    t = ws.get_ticket(t["id"])
    t["duplicates"] = dups
    return t


NEXT_TIER = {"L1": "L2", "L2": "L3"}
TIER_GROUP = {"L3": "Application Engineering (L3)"}


def escalate_ticket(ws: WorkspaceStore, actor: str, tid: int, reason: str | None = None) -> dict:
    """Move a ticket exactly one tier up (L1 -> L2 -> L3). The agent workflow supplies the evidence:
    L1 -> L2 carries a handoff packet + root-cause hypotheses; L2 -> L3 adds an ITIL problem-record draft."""
    t = ws.get_ticket(tid)
    cur = t["support_tier"] or "L1"
    nxt = NEXT_TIER.get(cur)
    if not nxt:
        raise ValueError("Already at L3 - the highest support tier. Raise a problem record / change request instead.")
    # The ticket already carries triage + a suggested fix, so escalation only needs fresh root-cause analysis:
    # one call to the rca-agent over the A2A bus (1 LLM call, statistical fallback) instead of the full agent chain.
    orch, trace = get_engine().orchestrator, []
    rca = orch.bus.send(trace, f"esc-{t['number']}", f"{cur.lower()}-agent", "rca-agent", "rca",
                        {"text": f"{t['title']}. {t['description']}"})
    hyps = rca.get("hypotheses") or []
    tried = [e["message"] for e in t.get("events", []) if e["kind"] == "comment"][-5:]
    sug = t.get("suggested_resolution") or {}
    packet = {
        "handoff": f"{cur} -> {nxt}", "ticket": t["number"], "requested_by": actor,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "reason": reason or "Fix at current tier did not resolve the issue", "ticket_summary": f"{t['title']}. {t['description']}"[:500],
        "triage": {k: t[k] for k in ("category", "priority", "assignment_group", "environment")},
        "sla": {"target_hrs": t["sla_target_hrs"], "due_at": t["sla_due_at"], "breach_risk": t["sla_breach_risk"],
                "eta_hours": {"p50": t["eta_p50"], "p90": t["eta_p90"]}},
        "steps_already_suggested": [s.get("action") for s in sug.get("steps", [])], "work_notes_so_far": tried,
        "evidence_incidents": t.get("similar_incidents") or [],
        "root_cause_hypotheses": [{"root_cause": h.get("root_cause"), "confidence": h.get("confidence")} for h in hyps],
        "next_actions": [c for h in hyps[:1] for c in (h.get("diagnostic_checks") or [])],
    }
    history = ((t.get("handoff") or {}).get("history") or []) + [packet]
    problem = rca.get("problem_record") if nxt == "L3" else None  # L3 = problem management
    top = hyps or [{}]
    timeline = [{"stage": cur, "summary": f"handoff to {nxt}: {packet['reason']}"},
                {"stage": "RCA", "summary": f"{top[0].get('root_cause', 'no hypothesis')} ({float(top[0].get('confidence') or 0):.0%}) "
                                            f"via {rca.get('method', '-')}"}]
    if problem:
        timeline.append({"stage": "L3", "summary": f"problem record: {problem.get('title', '')}"})
    handoff = {"final_tier": nxt, "timeline": timeline, "packet": packet, "history": history, "rca": rca,
               "problem_record": problem,
               "change_request": {"summary": (problem or {}).get("permanent_fix", "Implement permanent fix"), "type": "normal",
                                  "requires_cab": True} if nxt == "L3" else None,
               "a2a_trace": trace, "summary": " → ".join(f"{s['stage']}: {s['summary']}" for s in timeline)}
    owner = ws.least_loaded_engineer(nxt) or t["assignee"]
    fields = {"status": "escalated", "support_tier": nxt, "handoff": handoff, "assignee": owner}
    if nxt in TIER_GROUP:
        fields["assignment_group"] = TIER_GROUP[nxt]
    msg = f"Escalated {cur} → {nxt}, assigned to {owner}. " + (
        f"Top root-cause hypothesis: {top[0].get('root_cause')} ({float(top[0].get('confidence') or 0):.0%})." if top[0] else "")
    return ws.update_ticket(tid, actor, "escalated", msg, {"from": cur, "to": nxt, "reason": reason}, **fields)


def resolve_ticket(ws: WorkspaceStore, actor: str, tid: int, resolution_notes: str, root_cause: str, steps: list[str],
                   fix_worked: str, propose_to_kb: bool, error_message: str | None, ci_name: str | None) -> dict:
    t = ws.get_ticket(tid)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    t = ws.update_ticket(tid, actor, "resolved", f"Resolved by {actor} (KB fix worked: {fix_worked})",
                         {"root_cause": root_cause, "steps": steps}, status="resolved", resolved_at=now,
                         resolution_notes=resolution_notes, root_cause=root_cause, fix_worked=fix_worked)
    eng = get_engine()
    top = (t.get("similar_incidents") or [None])[0]
    if top and top in eng.inc_to_rc:  # close the loop: outcome feeds fix-accuracy + ranking
        eng.feedback.add_feedback(query=t["title"], incident_id=top, fix_worked=fix_worked,
                                  rating="up" if fix_worked == "yes" else "down" if fix_worked == "no" else None,
                                  comment=f"from {t['number']}")
    if propose_to_kb:
        payload = kb_payload_from_ticket(t, steps, error_message, ci_name)
        cid = add_reviewed_candidate(ws, "ticket", actor, payload, ticket_id=tid)
        ws.add_event(tid, actor, "kb_proposed", f"Proposed as new knowledge-base article (candidate #{cid}) - awaiting admin approval")
        t = ws.get_ticket(tid)
    return t


def kb_payload_from_ticket(t: dict, steps: list[str], error_message: str | None, ci_name: str | None) -> dict:
    """Map a resolved ticket to a full KB incident record. CI/sub-category metadata is borrowed from the nearest incident."""
    df = get_engine().df
    near = df[df["incident_id"].isin(t.get("similar_incidents") or [])]
    ref = near.iloc[0] if len(near) else df[df["category"] == t["category"]].iloc[0]
    opened, resolved = _naive(t["created_at"]), _naive(t["resolved_at"])
    hrs = max(0.25, round((pd.Timestamp(resolved) - pd.Timestamp(opened)).total_seconds() / 3600, 2))
    n = t["id"]
    return {
        "incident_id": f"INC-L{n:05d}", "ticket_id": t["number"], "source": "ticket_learned", "pattern_id": f"LRN-{n:05d}",
        "root_cause_id": f"LRN-{n:05d}-RC1", "kb_article_id": f"KB-LRN-{n:05d}", "category": t["category"],
        "subcategory": ref["subcategory"], "incident_title": t["title"], "short_description": t["title"],
        "description": t["description"], "error_message": error_message or "n/a", "ci_name": ci_name or ref["ci_name"],
        "ci_type": ref["ci_type"], "ci_category": ref["ci_category"], "environment": t["environment"], "region": ref["region"],
        "contact_type": "Self-service Portal", "impact": {"P1": 1, "P2": 1, "P3": 2, "P4": 3}[t["priority"]],
        "urgency": {"P1": 1, "P2": 2, "P3": 2, "P4": 3}[t["priority"]], "priority": t["priority"],
        "assignment_group": t["assignment_group"], "support_tier": t["support_tier"], "assigned_to": t["assignee"],
        "status": "Closed", "opened_at": opened, "resolved_at": resolved, "closed_at": resolved, "resolution_time_hrs": hrs,
        "sla_target_hrs": t["sla_target_hrs"], "made_sla": hrs <= float(t["sla_target_hrs"] or 24),
        "reassignment_count": 1 if t.get("handoff") else 0, "reopen_count": 0, "root_cause": t["root_cause"],
        "resolution_summary": steps[0] if steps else t["resolution_notes"][:200], "resolution_steps": " | ".join(steps),
        "workaround": "n/a", "resolution_notes": t["resolution_notes"], "closure_code": "Learned from ticket",
        "tags": f"learned,{t['category'].lower().replace(' ', '-')}", "seed_original_category": "", "seed_original_description": "",
    }


# ---------------------------------------------------------------- knowledge-curator agent
# Measured on the KB (doc-to-doc cosine, bge-small): incidents of *different* failure patterns never exceed 0.849,
# incidents sharing a root cause are >= 0.865 at the 5th percentile -> 0.86 separates "same problem" from "different".
CURATOR_DUPLICATE_SIM = 0.86


def curate(payload: dict) -> dict:
    """Knowledge-curator agent: reviews a proposed article before a human admin does.
    Flags near-duplicates of existing KB incidents, missing substance, personal data, secrets and planted instructions."""
    from app.core.guardrails import normalize, redact_secrets
    from app.core.security import detect_prompt_injection, redact_pii

    eng = get_engine()
    # embed the proposal exactly like an indexed KB document, so the comparison is document-to-document
    from app.ingestion.pipeline import build_document
    doc = build_document(pd.Series({k: str(payload.get(k, "")) for k in (
        "incident_title", "description", "error_message", "category", "subcategory", "ci_name", "ci_type", "root_cause",
        "resolution_summary", "resolution_steps", "tags")}))
    q = eng.embedder.encode_docs([doc])[0]
    sims = eng.emb @ q
    top = sims.argsort()[::-1][:3]
    similar = [{"incident_id": eng.df.at[int(i), "incident_id"], "title": eng.df.at[int(i), "incident_title"],
                "root_cause": eng.df.at[int(i), "root_cause"], "similarity": round(float(sims[i]), 3)} for i in top]
    steps = [x for x in str(payload.get("resolution_steps", "")).split("|") if x.strip()]
    text_fields = [str(v) for k, v in payload.items() if not k.startswith("_") and isinstance(v, str)]
    pii = sorted({t for v in text_fields for t in redact_pii(v)[1]})
    secrets = sorted({t for v in text_fields for t in redact_secrets(v)[1]})
    injection = any(detect_prompt_injection(normalize(v)) for v in text_fields)
    checks = [
        {"check": "at least 2 resolution steps", "passed": len(steps) >= 2},
        {"check": "root cause is specific (>= 4 words)", "passed": len(str(payload.get("root_cause", "")).split()) >= 4},
        {"check": "symptoms described (>= 8 words)", "passed": len(str(payload.get("description", "")).split()) >= 8},
        {"check": "no personal data (emails, phones, IPs)", "passed": not pii},
        {"check": "no secrets (passwords, keys, tokens)", "passed": not secrets},
        {"check": "no instruction-like text aimed at the AI", "passed": not injection},
        {"check": f"not a near-duplicate (similarity < {CURATOR_DUPLICATE_SIM})", "passed": similar[0]["similarity"] < CURATOR_DUPLICATE_SIM},
    ]
    passed = sum(c["passed"] for c in checks)
    return {"agent": "knowledge-curator", "similar_existing": similar, "duplicate_risk": similar[0]["similarity"] >= CURATOR_DUPLICATE_SIM,
            "pii_found": pii, "secrets_found": secrets, "injection_suspected": injection,
            "checks": checks, "quality_score": round(passed / len(checks), 2),
            "recommendation": "reject - unsafe content" if (secrets or injection)
            else "merge with existing article" if similar[0]["similarity"] >= CURATOR_DUPLICATE_SIM
            else "approve" if passed == len(checks) else "review carefully"}


def add_reviewed_candidate(ws: WorkspaceStore, source: str, submitted_by: str, payload: dict, ticket_id: int | None = None) -> int:
    """Every proposal passes through the curator agent; its review travels with the candidate."""
    return ws.add_candidate(source, submitted_by, {**payload, "_curator": curate(payload)}, ticket_id=ticket_id)


# ---------------------------------------------------------------- publishing + reindex jobs
class ReindexJob:
    def __init__(self):
        self.state, self.started, self.finished, self.meta, self.error, self.trigger = "idle", None, None, None, None, None
        self._lock = threading.Lock()

    def status(self) -> dict:
        return {"state": self.state, "started": self.started, "finished": self.finished, "meta": self.meta,
                "error": self.error, "trigger": self.trigger}

    def start(self, trigger: str, force: bool = False) -> dict:
        with self._lock:
            if self.state == "running":
                return self.status()
            self.state, self.error, self.meta, self.trigger = "running", None, None, trigger
            self.started, self.finished = datetime.now(timezone.utc).isoformat(timespec="seconds"), None
        threading.Thread(target=self._run, args=(force,), daemon=True).start()
        return self.status()

    def _run(self, force: bool) -> None:
        t0 = time.perf_counter()
        try:
            self.meta = build_index(get_settings(), force=force, embedder=get_engine().embedder)
            reload_engine()
            self.meta["reload_seconds"] = round(time.perf_counter() - t0, 1)
            self.state = "done"
        except Exception as e:  # reported in the admin console
            log.exception("reindex failed")
            self.state, self.error = "failed", f"{e.__class__.__name__}: {e}"
        self.finished = datetime.now(timezone.utc).isoformat(timespec="seconds")


reindex_job = ReindexJob()


def publish_candidate(ws: WorkspaceStore, reviewer: str, cid: int, edits: dict | None, note: str | None) -> dict:
    c = ws.get_candidate(cid)
    payload = {k: v for k, v in {**c["payload"], **{k: v for k, v in (edits or {}).items() if v not in (None, "")}}.items()
               if not k.startswith("_")}
    missing = [k for k in ("incident_title", "description", "root_cause", "resolution_steps") if not str(payload.get(k, "")).strip()]
    if missing:
        raise ValueError(f"Cannot publish: missing {', '.join(missing)}")
    path = get_settings().kb_additions_path
    new_file = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=KB_COLUMNS)
        if new_file:
            w.writeheader()
        w.writerow({k: payload.get(k, "") for k in KB_COLUMNS})
    c = ws.review_candidate(cid, reviewer, "approved", note, payload, payload["incident_id"])
    if c.get("ticket_id"):
        ws.add_event(c["ticket_id"], reviewer, "kb_published", f"Published to the knowledge base as {payload['incident_id']}")
    c["job"] = reindex_job.start(trigger=f"publish candidate #{cid}")
    return c


def article_payload(actor: str, title: str, description: str, root_cause: str, steps: list[str], category: str,
                    error_message: str | None = None, environment: str = "Production", priority: str = "P3",
                    workaround: str | None = None, prefix: str = "A") -> dict:
    """KB record for an article written by a person (engineer proposal or admin-authored)."""
    df = get_engine().df
    ref = df[df["category"] == category].iloc[0] if (df["category"] == category).any() else df.iloc[0]
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    n = int(time.time() * 1000) % 1_000_000
    return {
        "incident_id": f"INC-{prefix}{n:06d}", "ticket_id": "", "source": "ticket_learned", "pattern_id": f"ART-{n:06d}",
        "root_cause_id": f"ART-{n:06d}-RC1", "kb_article_id": f"KB-ART-{n:06d}", "category": category,
        "subcategory": ref["subcategory"], "incident_title": title, "short_description": title, "description": description,
        "error_message": error_message or "n/a", "ci_name": "n/a", "ci_type": ref["ci_type"], "ci_category": ref["ci_category"],
        "environment": environment, "region": ref["region"], "contact_type": "Self-service Portal",
        "impact": {"P1": 1, "P2": 1, "P3": 2, "P4": 3}[priority], "urgency": {"P1": 1, "P2": 2, "P3": 2, "P4": 3}[priority],
        "priority": priority, "assignment_group": ref["assignment_group"], "support_tier": ref["support_tier"], "assigned_to": actor,
        "status": "Closed", "opened_at": now, "resolved_at": now, "closed_at": now, "resolution_time_hrs": 1.0,
        "sla_target_hrs": {"P1": 4, "P2": 8, "P3": 24, "P4": 72}[priority], "made_sla": True, "reassignment_count": 0,
        "reopen_count": 0, "root_cause": root_cause, "resolution_summary": steps[0] if steps else "",
        "resolution_steps": " | ".join(steps), "workaround": workaround or "n/a",
        "resolution_notes": f"Knowledge article authored by {actor}.", "closure_code": "Knowledge article",
        "tags": f"article,{category.lower().replace(' ', '-')}", "seed_original_category": "", "seed_original_description": "",
    }


def candidate_from_draft(ws: WorkspaceStore, actor: str, draft: dict, category: str) -> int:
    """Turn an LLM-drafted KB article (from a knowledge gap) into a reviewable candidate."""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    n = int(time.time()) % 100000
    steps = draft.get("diagnostic_steps") or []
    payload = {
        "incident_id": f"INC-D{n:05d}", "ticket_id": "", "source": "ticket_learned", "pattern_id": f"DRF-{n:05d}",
        "root_cause_id": f"DRF-{n:05d}-RC1", "kb_article_id": f"KB-DRF-{n:05d}", "category": category, "subcategory": "General",
        "incident_title": draft.get("title", "").replace("DRAFT: ", ""), "short_description": draft.get("title", ""),
        "description": " ".join(draft.get("symptoms", [])), "error_message": "n/a", "ci_name": "n/a", "ci_type": "app_server",
        "ci_category": "application", "environment": "Production", "region": "Chennai-DC", "contact_type": "Self-service Portal",
        "impact": 2, "urgency": 2, "priority": "P3", "assignment_group": "Service Desk (L1)", "support_tier": "L1",
        "assigned_to": actor, "status": "Closed", "opened_at": now, "resolved_at": now, "closed_at": now, "resolution_time_hrs": 1.0,
        "sla_target_hrs": 24, "made_sla": True, "reassignment_count": 0, "reopen_count": 0,
        "root_cause": (draft.get("possible_causes") or [""])[0], "resolution_summary": steps[0] if steps else "",
        "resolution_steps": " | ".join(steps), "workaround": "n/a", "resolution_notes": "Drafted from a knowledge gap; SME reviewed.",
        "closure_code": "Knowledge gap article", "tags": "draft,knowledge-gap", "seed_original_category": "", "seed_original_description": "",
    }
    return add_reviewed_candidate(ws, "draft", actor, payload)


# ---------------------------------------------------------------- admin KPIs
def streaming_overview(limit: int = 15) -> dict:
    """Producer status, consumer-group lag and latest alerts, for the admin console."""
    import json
    import sqlite3

    from app.core.config import get_settings
    from app.events import get_bus

    s = get_settings()
    wh = s.storage_dir / "warehouse.db"
    out = {"bus": get_bus().status(), "consumer_groups": {}, "alerts": [], "alert_counts": {},
           "stream_events": 0}
    offsets_dir = s.events_dir / "_offsets"
    if offsets_dir.exists():
        for f in offsets_dir.glob("*.json"):
            offs = json.loads(f.read_text() or "{}")
            lag = {}
            for topic, pos in offs.items():
                p = s.events_dir / f"{topic}.jsonl"
                if p.exists():
                    lag[topic] = max(0, p.stat().st_size - pos)
            out["consumer_groups"][f.stem] = {"lag_bytes": sum(lag.values()), "topics": len(offs)}
    if wh.exists():
        with sqlite3.connect(wh) as c:
            c.row_factory = sqlite3.Row
            names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "stream_events" in names:
                out["stream_events"] = c.execute("SELECT COUNT(*) FROM stream_events").fetchone()[0]
                out["alert_counts"] = {r["type"]: r["n"] for r in c.execute(
                    "SELECT type, COUNT(*) n FROM stream_events WHERE type LIKE 'alert.%' GROUP BY type")}
                out["alerts"] = [{"type": r["type"], "event_time": r["event_time"], **json.loads(r["data"])} for r in c.execute(
                    "SELECT type, event_time, data FROM stream_events WHERE type LIKE 'alert.%' ORDER BY ts DESC, event_time DESC LIMIT ?",
                    (limit,))]
    return out


def admin_overview(ws: WorkspaceStore) -> dict:
    eng = get_engine()
    fb = eng.feedback.stats()
    q, f = fb["queries"], fb["feedback"]
    outcomes = (f["fy"] or 0) + (f["fp"] or 0) + (f["fn"] or 0)
    llm_rows = fb["llm_usage"]
    total_resolve = sum(r["n"] for r in llm_rows) or 0
    fallback_rate = sum(r["n"] for r in llm_rows if (r["fallback_level"] or 0) >= 2) / total_resolve if total_resolve else None
    tickets = ws.ticket_stats()
    em = eng.emerging(window_hours=24 * 7, min_size=3, sim=0.8)
    return {
        "kb": {"incidents": len(eng.df), "learned": int((eng.df["source"] == "ticket_learned").sum()),
               "patterns": int(eng.df.pattern_id.nunique()), "built_at": eng.index_meta.get("built_at")},
        "usage": {"queries": q["n"] or 0, "avg_confidence": round(q["conf"] or 0, 3),
                  "in_scope_rate": round(q["scope"], 3) if q["scope"] is not None else None,
                  "avg_latency_ms": round(q["lat"] or 0, 1)},
        "quality": {"fix_success_rate": round((f["fy"] or 0) / outcomes, 3) if outcomes else None, "outcomes": outcomes,
                    "thumbs_up": f["up"] or 0, "thumbs_down": f["down"] or 0,
                    "llm_fallback_rate": round(fallback_rate, 3) if fallback_rate is not None else None},
        "tickets": tickets,
        "pending_kb_candidates": len(ws.candidates("pending")),
        "knowledge_gaps": len(eng.feedback.knowledge_gaps()),
        "major_incident_alerts": [c for c in em["clusters"] if c["major_incident_suspected"]][:3],
        "llm": eng.llm.status(),
        "reindex": reindex_job.status(),
        "recent_activity": ws.audit_log(limit=12),
    }

