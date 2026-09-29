"""Natural-language understanding for the Copilot: an ML intent classifier (TF-IDF word + char n-grams -> logistic
regression) trained on example phrasings, plus slot extraction (ticket numbers). The same pattern as enterprise virtual
agents (ServiceNow Virtual Agent, Dialogflow): classify the intent, fill slots, run a deterministic topic.

TRAIN holds the training phrasings; TEST holds *different* hand-written phrasings used only for evaluation
(reports/eval_report.md -> "Copilot intent classifier").
"""
import hashlib
import json
import re
from pathlib import Path

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline

# intent -> roles allowed ("all" = engineers and admins)
INTENT_ROLES = {"greeting": "all", "thanks": "all", "help": "all", "resolve_issue": "all", "ticket_status": "all",
                "my_work": "all", "sla_risk": "all", "knowledge_queue": "all", "kb_stats": "all",
                "system_health": "admin", "alerts": "admin", "quality": "admin"}

TRAIN: dict[str, list[str]] = {
    "greeting": ["hi", "hello", "hey there", "good morning", "hi copilot", "hello, who are you", "what can you do",
                 "what can you help me with", "hey", "good evening", "what are you", "introduce yourself", "yo",
                 "hi, what are your capabilities", "hello assistant"],
    "thanks": ["thanks", "thank you", "thanks a lot", "cheers", "great, thanks", "that helped", "perfect thank you", "bye",
               "goodbye", "see you", "ok thanks", "awesome, thank you", "that's all", "nothing else"],
    "help": ["how do I escalate a ticket", "how to propose a knowledge article", "where can I see my tickets", "what is triage",
             "what does fix accuracy mean", "how do I approve an article", "how do I add a new user", "what is the difference between L1 L2 and L3",
             "how does the feedback work", "what is a handoff packet", "how do I claim a ticket", "what does grounded mean",
             "how do I resolve a ticket", "where is the audit log", "how do I reindex the knowledge base", "explain the SLA timer",
             "what is a problem record", "how do I use filters in search", "how do I reject a proposal", "what are the agents",
             "how do I write an article as admin", "what is the curator agent", "how do I rate an answer", "how do I change a user's tier",
             "where do I find insights", "how do I check if the llm is working", "what is the confidence score", "guide me through the app"],
    "resolve_issue": ["the vpn keeps disconnecting", "users cannot log in to the portal", "database queries are timing out",
                      "the app freezes when saving records", "disk is full on the media server", "ssl certificate expired on the website",
                      "our api returns 502 bad gateway", "live stream is buffering for all viewers", "server cpu is at 100 percent",
                      "memory keeps growing until the service crashes", "backup job failed last night", "dns names not resolving",
                      "i keep getting locked out of my account", "ORA-00060 deadlock detected", "x509 certificate has expired",
                      "emails are not being delivered", "the system is very slow this morning", "kubernetes pods keep restarting",
                      "how do i fix a deadlock in the orders table", "video encoding crashes halfway", "someone leaked an api key on github",
                      "users get permission denied on the shared drive", "payment service throws timeout errors", "wifi is dropping in the office"],
    "ticket_status": ["what is the status of TCK-00012", "status of ticket 5", "where is TCK-00003", "any update on TCK-00007",
                      "who owns TCK-00002", "is TCK-00004 resolved", "show ticket TCK-00009", "what happened to my ticket TCK-00011",
                      "which tier is TCK-00006 at", "is ticket 3 escalated", "details of TCK-00001", "has TCK-00008 breached its sla",
                      "what's going on with that ticket", "is it resolved yet", "who is working on it", "open ticket 14",
                      "is it breached", "has it breached its sla", "what tier is it at now", "any update on it"],
    "my_work": ["what's in my queue", "show my tickets", "what should I work on next", "my open tickets", "what is assigned to me",
                "how many tickets do I have", "list my work", "what's on my plate today", "show the L2 queue", "my pending tickets",
                "what tickets are waiting for me", "do I have any escalations", "which of my tickets is most urgent", "my workload"],
    "sla_risk": ["which tickets are about to breach sla", "any sla breaches", "tickets at risk", "what is overdue", "show breached tickets",
                 "which tickets are late", "sla status", "are we missing any deadlines", "tickets close to their deadline",
                 "anything urgent about to expire", "what's past due", "sla risk report"],
    "knowledge_queue": ["pending proposals", "any articles waiting for approval", "what is in the review queue", "status of my proposals",
                        "how many kb candidates are pending", "did my article get approved", "articles to review", "knowledge approvals",
                        "show proposals awaiting review", "was my proposal rejected", "review backlog", "my submitted articles"],
    "kb_stats": ["how big is the knowledge base", "how many incidents are in the kb", "top root causes", "kb statistics",
                 "which categories have the most incidents", "most common problems", "how many failure patterns", "knowledge base size",
                 "what are the frequent issues", "incident count by category", "stats about the kb", "summary of the knowledge base"],
    "system_health": ["is the system healthy", "system status", "is the llm working", "are all components up", "check the llm",
                      "which model is answering", "is kafka connected", "health check", "is the reranker loaded", "is langsmith on",
                      "any component down", "llm status", "is the vector store ok", "how are the guardrails doing"],
    "alerts": ["any alerts", "show latest alerts", "any major incidents", "are there sla alerts from the stream", "what did the monitors raise",
               "recent alerts", "major incident detected?", "show kafka alerts", "anything unusual happening", "alerts today",
               "streaming alerts", "what alerts fired"],
    "quality": ["how good is the search", "evaluation results", "what is the hit rate", "how accurate are the answers",
                "show quality metrics", "how is feedback trending", "thumbs up vs down", "what is the refusal rate", "model accuracy",
                "how often do fixes work", "evaluation scorecard", "precision of retrieval"],
}

TEST: list[tuple[str, str]] = [
    ("hiya", "greeting"), ("what are you able to do for me", "greeting"), ("many thanks", "thanks"), ("ok bye for now", "thanks"),
    ("how can I hand a ticket over to L2", "help"), ("where do I submit a new kb article", "help"), ("what does the SLA countdown mean", "help"),
    ("how can I give an engineer admin rights", "help"),
    ("customers see a 502 error on checkout", "resolve_issue"), ("the nightly backup did not run", "resolve_issue"),
    ("printer offline in the finance team", "resolve_issue"), ("login page throws a certificate warning", "resolve_issue"),
    ("tell me about TCK-00005", "ticket_status"), ("is ticket 2 still open", "ticket_status"), ("who has TCK-00010 now", "ticket_status"),
    ("what am I working on", "my_work"), ("anything in my queue right now", "my_work"), ("tickets assigned to me please", "my_work"),
    ("are any tickets going to miss their sla", "sla_risk"), ("list overdue tickets", "sla_risk"),
    ("proposals waiting for me to approve", "knowledge_queue"), ("has my article been reviewed", "knowledge_queue"),
    ("which root causes happen most", "kb_stats"), ("size of the incident database", "kb_stats"),
    ("is openrouter responding", "system_health"), ("are the services healthy", "system_health"),
    ("did the stream raise anything", "alerts"), ("possible major incident right now?", "alerts"),
    ("what are the evaluation numbers", "quality"), ("how many users liked the answers", "quality"),
]

TICKET_RE = re.compile(r"\b(?:TCK-?0*(\d{1,6})|ticket\s*(?:number\s*|no\.?\s*|#\s*)?(\d{1,6}))\b", re.I)


def extract_ticket(text: str) -> int | None:
    m = TICKET_RE.search(text or "")
    return int(m.group(1) or m.group(2)) if m else None


def _fingerprint() -> str:
    return hashlib.sha256(json.dumps(TRAIN, sort_keys=True).encode()).hexdigest()[:12]


def _pipeline() -> Pipeline:
    feats = FeatureUnion([("word", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=1)),
                          ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=1))])
    return Pipeline([("tfidf", feats), ("clf", LogisticRegression(C=8.0, max_iter=3000, class_weight="balanced"))])


class IntentClassifier:
    """Trained in < 1 s; cached on disk and retrained automatically when the training phrasings change."""

    def __init__(self, model_dir: Path | None = None):
        path = (model_dir / "assistant_intent.joblib") if model_dir else None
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

    def predict(self, text: str) -> tuple[str, float, list[tuple[str, float]]]:
        proba = self.model.predict_proba([text])[0]
        ranked = sorted(zip(self.model.classes_, proba), key=lambda kv: -kv[1])
        return ranked[0][0], float(ranked[0][1]), [(k, round(float(v), 3)) for k, v in ranked[:3]]


def evaluate(clf: IntentClassifier | None = None) -> dict:
    """Accuracy on the held-out hand-written phrasings (never seen in training)."""
    clf = clf or IntentClassifier()
    rows = [(text, gold, clf.predict(text)[0]) for text, gold in TEST]
    acc = sum(g == p for _, g, p in rows) / len(rows)
    per = {}
    for intent in INTENT_ROLES:
        r = [(g == p) for _, g, p in rows if g == intent]
        if r:
            per[intent] = round(sum(r) / len(r), 2)
    return {"accuracy": round(acc, 3), "n_test": len(rows), "n_train": sum(len(v) for v in TRAIN.values()),
            "intents": len(TRAIN), "per_intent": per, "errors": [{"text": t, "gold": g, "pred": p} for t, g, p in rows if g != p]}
