"""Rex's language understanding: what does the engineer mean by this message?

An ML intent classifier (TF-IDF word + character n-grams -> logistic regression) trained on example phrasings. TRAIN
is used for training; TEST holds *different* hand-written phrasings used only for evaluation (reports/eval_report.md).
Buttons in the UI send the action directly; typed text goes through this classifier.
"""
import hashlib
import json
import re
from pathlib import Path

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline

TRAIN: dict[str, list[str]] = {
    "problem": ["users cannot log in to the portal", "the app freezes when saving records", "vpn keeps disconnecting",
                "database queries are timing out", "disk is full on the media server", "website shows certificate expired",
                "api returns 502 bad gateway", "live stream is buffering for all viewers", "server cpu is at 100 percent",
                "memory keeps growing until the service crashes", "backup job failed last night", "dns names are not resolving",
                "i keep getting locked out of my account", "ORA-00060 deadlock detected", "emails are not being delivered",
                "the system is very slow this morning", "pods keep restarting in kubernetes", "video encoding crashes halfway",
                "someone leaked an api key", "users get permission denied on the shared drive", "payment service times out",
                "new issue: printer offline for finance", "we have another problem, checkout page is blank",
                "x509 certificate has expired", "customers see a 500 error on the orders page"],
    "worked": ["that worked", "yes it worked", "fixed", "it's fixed now", "that solved it", "resolved", "working now",
               "issue is gone", "yes, that fixed the problem", "all good now", "problem solved", "the fix worked", "success",
               "users can log in again", "back to normal", "done and it works"],
    "failed": ["didn't work", "it did not work", "no change", "still failing", "still broken", "same error", "nope, still happening",
               "that didn't help", "no luck", "it failed", "the issue persists", "still slow", "doesn't fix it",
               "tried it, nothing changed", "error still there", "not fixed"],
    "skip": ["skip", "skip this step", "next step", "i can't do that", "not possible here", "show me the next one",
             "move on", "i don't have access to do that", "next", "try something else", "skip it"],
    "escalate": ["escalate", "escalate this", "send it to L2", "hand over to the next tier", "i need a specialist",
                 "raise to L3", "this needs to go up", "get me level 2 support", "can't solve it, escalate", "pass it on",
                 "create a ticket and escalate"],
    "article": ["make this an article", "save this as knowledge", "propose a kb article", "add this to the knowledge base",
                "draft an article from this", "turn this into a kb entry", "document this fix", "write it up for the kb"],
    "problem_record": ["draft a problem record", "permanent fix", "how do we stop this recurring", "create problem record",
                       "root cause fix for good", "prevent it from happening again", "problem management"],
    "summary": ["summary", "what have we tried", "where are we", "status of this", "recap please", "what's left",
                "show progress", "what did l1 try", "what happened so far"],
    "restart": ["start over", "new conversation", "reset", "forget that", "let's start again", "clear this"],
    "greeting": ["hi", "hello", "hey rex", "good morning", "what can you do", "who are you", "help", "how does this work",
                 "hi rex, what do you do"],
    "thanks": ["thanks", "thank you", "cheers", "great, thanks", "bye", "ok thanks", "appreciate it"],
    "gaps": ["what knowledge is missing", "show gaps", "which conversations were not solved", "unresolved conversations",
             "knowledge gaps", "what couldn't rex solve", "where did troubleshooting fail"],
}

TEST: list[tuple[str, str]] = [
    ("our checkout api throws 504 timeouts", "problem"), ("the nightly batch did not finish", "problem"),
    ("users see a blank dashboard since the upgrade", "problem"), ("wifi keeps dropping in building 3", "problem"),
    ("great, that did the trick", "worked"), ("it's working again", "worked"), ("yep all sorted", "worked"),
    ("nothing changed", "failed"), ("still the same error message", "failed"), ("that did not resolve it", "failed"),
    ("i can't run that command", "skip"), ("give me the next step", "skip"),
    ("please escalate to level 2", "escalate"), ("hand this to a specialist", "escalate"),
    ("add this fix to the kb", "article"), ("can you write this up as an article", "article"),
    ("draft the problem record please", "problem_record"), ("how do we make sure it never happens again", "problem_record"),
    ("what's been tried so far", "summary"), ("give me a recap", "summary"),
    ("start again please", "restart"), ("hello there", "greeting"), ("what are you for", "greeting"),
    ("thanks a lot", "thanks"), ("which issues did rex fail to solve", "gaps"),
]

TICKET_RE = re.compile(r"\b(?:TCK-?0*(\d{1,6})|ticket\s*(?:number\s*|no\.?\s*|#\s*)?(\d{1,6}))\b", re.I)


def extract_ticket(text: str) -> int | None:
    m = TICKET_RE.search(text or "")
    return int(m.group(1) or m.group(2)) if m else None


def _fingerprint() -> str:
    return hashlib.sha256(json.dumps(TRAIN, sort_keys=True).encode()).hexdigest()[:12]


def _pipeline() -> Pipeline:
    feats = FeatureUnion([("word", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)),
                          ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True))])
    return Pipeline([("tfidf", feats), ("clf", LogisticRegression(C=8.0, max_iter=3000, class_weight="balanced"))])


class RexNLU:
    """Trained in < 1 s; cached on disk; retrained automatically when the training phrasings change."""

    def __init__(self, model_dir: Path | None = None):
        path = (model_dir / "rex_intent.joblib") if model_dir else None
        fp = _fingerprint()
        if path and path.exists():
            bundle = joblib.load(path)
            if bundle.get("fingerprint") == fp:
                self.model = bundle["model"]
                return
        x = [u for utts in TRAIN.values() for u in utts]
        y = [i for i, utts in TRAIN.items() for _ in utts]
        self.model = _pipeline().fit(x, y)
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            joblib.dump({"model": self.model, "fingerprint": fp}, path)

    def predict(self, text: str) -> tuple[str, float]:
        proba = self.model.predict_proba([text])[0]
        i = int(proba.argmax())
        return str(self.model.classes_[i]), float(proba[i])


def evaluate(nlu: RexNLU | None = None) -> dict:
    """Accuracy on held-out phrasings (never seen in training)."""
    nlu = nlu or RexNLU()
    rows = [(t, g, nlu.predict(t)[0]) for t, g in TEST]
    per: dict[str, list[bool]] = {}
    for _, g, p in rows:
        per.setdefault(g, []).append(g == p)
    return {"accuracy": round(sum(g == p for _, g, p in rows) / len(rows), 3), "n_test": len(rows),
            "n_train": sum(len(v) for v in TRAIN.values()), "intents": len(TRAIN),
            "per_intent": {k: round(sum(v) / len(v), 2) for k, v in per.items()},
            "errors": [{"text": t, "gold": g, "pred": p} for t, g, p in rows if g != p]}
