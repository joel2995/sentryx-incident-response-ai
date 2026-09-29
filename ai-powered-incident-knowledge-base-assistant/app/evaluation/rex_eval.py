"""Evaluate Rex with simulated troubleshooting conversations over the hand-written evaluation queries.

The simulated engineer describes the problem (the eval query), answers fact questions with "not sure" (worst case:
no extra information), picks the matching description when asked "which sounds closest?", and reports a step as
working only when Rex is guiding a cause from the query's true failure pattern. Measured:
  resolution rate            conversations that reach a working fix before running out of documented causes
  first-cause accuracy       the first cause Rex guides is from the right failure pattern
  steps to resolution        documented steps tried before the fix (lower is faster)
  questions asked            clarifying questions per conversation
"""
import statistics
import tempfile
from pathlib import Path

import pandas as pd


def simulate(rex, df: pd.DataFrame, query: str, expected_pattern: str, max_turns: int = 25) -> dict:
    user = {"username": "eval.bot", "role": "engineer", "tier": "L1", "full_name": "Eval"}
    rc_pattern = df.drop_duplicates("root_cause_id").set_index("root_cause_id")["pattern_id"].to_dict()
    v = rex.start(user, query)
    cid, questions, steps, first_ok = v["id"], 0, 0, None
    for _ in range(max_turns):
        if v["status"] in ("resolved", "stuck", "escalated"):
            break
        pending, cur = v.get("pending"), v.get("current")
        if pending:
            questions += 1
            value = ""
            if pending["id"] == "cause":
                value = next((o["value"] for o in pending["options"] if rc_pattern.get(o["value"]) == expected_pattern), "")
            v = rex.turn(cid, user, action="answer", value=value)
            continue
        if cur:
            st = rex.store.get(cid)["state"]
            rc = st["current"]["rc"]
            ok = rc_pattern.get(rc) == expected_pattern
            if first_ok is None:
                first_ok = ok
            steps += 1
            v = rex.turn(cid, user, action="worked" if ok else "failed")
            continue
        break
    return {"resolved": v["status"] == "resolved", "first_cause_ok": bool(first_ok), "steps": steps, "questions": questions,
            "status": v["status"]}


def evaluate(engine, queries: pd.DataFrame) -> dict:
    from app.assistant.rex import Rex
    from app.assistant.rex_store import RexStore

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        rex = Rex(engine=engine, workspace=None, store=RexStore(Path(tmp) / "rex_eval.db"), record_feedback=False)
        rows = [simulate(rex, engine.df, q.query, q.expected_pattern_id) for q in queries.itertuples()]
        rex.store.engine.dispose()
    solved = [r for r in rows if r["resolved"]]
    return {"n": len(rows), "resolution_rate": round(len(solved) / len(rows), 3),
            "first_cause_accuracy": round(sum(r["first_cause_ok"] for r in rows) / len(rows), 3),
            "mean_steps_to_resolution": round(statistics.mean(r["steps"] for r in solved), 2) if solved else None,
            "mean_questions": round(statistics.mean(r["questions"] for r in rows), 2),
            "asked_any_question_rate": round(sum(r["questions"] > 0 for r in rows) / len(rows), 3),
            "outcomes": pd.Series([r["status"] for r in rows]).value_counts().to_dict()}
