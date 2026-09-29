"""In-app guide: short, role-aware how-to answers the Copilot retrieves (TF-IDF similarity over the questions)."""
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

# (questions, answer, link, roles)  roles: "all" | "engineer" | "admin"
GUIDE = [
    (["how do I escalate a ticket", "hand a ticket to L2", "move ticket to next tier"],
     "Open the ticket → **Escalate to L2/L3** → pick a reason. It moves exactly one tier to the least-busy engineer there, with a "
     "**handoff packet** (summary, steps tried, evidence). L2 also gets a root-cause analysis; L3 gets an ITIL problem record.", "/tickets", "all"),
    (["how do I claim a ticket", "take a ticket from the queue"],
     "Tickets → **L1/L2/L3 queue** tab → open a ticket → **Claim**. It becomes yours and moves to *In progress*.", "/tickets", "all"),
    (["how do I resolve a ticket", "close a ticket"],
     "Open the ticket → **Resolve** → confirm root cause and steps → say whether the suggested fix worked. Keep *Propose as article* on "
     "so the fix can join the knowledge base after admin approval.", "/tickets", "all"),
    (["how do I propose a knowledge article", "submit a new kb article", "add knowledge"],
     "Use **Propose article** (or *Propose this fix* when resolving a ticket). The curator agent checks duplicates, completeness, personal "
     "data and secrets; then a KB admin approves it and it becomes searchable within seconds.", "/kb/propose", "all"),
    (["what is triage", "how does classification work"],
     "**Triage** reads a ticket description and predicts category, ITIL priority (impact × urgency), owning team, support tier, SLA target, "
     "breach risk and time to fix.", "/triage", "all"),
    (["what does fix accuracy mean", "confidence score meaning"],
     "**Fix accuracy** (0-1) estimates how likely the suggested fix is to work: similarity of the past incidents, historical success of that "
     "fix, agreement between results and validation - adjusted by 'did the fix work?' feedback.", "/resolve", "all"),
    (["what does grounded mean", "what are the INC chips", "citations"],
     "**Grounded** = every step cites a real past incident (the blue INC-… chips) - nothing is invented. Click a chip to open that incident.",
     "/resolve", "all"),
    (["difference between L1 L2 and L3", "what are the tiers"],
     "**L1** service desk (first response, known fixes) → **L2** specialists (diagnosis, root cause) → **L3** engineering (code/infra "
     "changes, problem records). P1 and security tickets start at L2.", "/tickets", "all"),
    (["what is a handoff packet"], "Everything the next tier needs: summary, triage, SLA clock, steps already tried, comments, evidence "
     "incidents and likely root causes - so nobody starts from zero.", "/agents", "all"),
    (["what is a problem record"], "At L3 an **ITIL problem record** proposes the permanent fix and prevention for a recurring root cause, so "
     "the incident stops coming back.", "/agents", "all"),
    (["how does feedback work", "how do I rate an answer"],
     "On Resolve use 👍 / 👎 / *Correct one* and answer *Did the fix work?*. Ratings re-rank future results and adjust fix accuracy; "
     "low-confidence questions become knowledge gaps for admins.", "/resolve", "all"),
    (["how do I use filters", "search only production P1"],
     "Resolve → **Filters & options**, or just write it in the question: *\"P1 database issues in production last 3 months\"*.",
     "/resolve", "all"),
    (["what are the agents", "escalate l1 to l3 page"],
     "The **Escalate (L1 → L3)** page runs 9 AI agents orchestrated by LangGraph (triage, knowledge, validator, RCA, L1/L2/L3) that "
     "exchange A2A messages; the LangGraph tab shows which steps ran.", "/agents", "all"),
    (["where do I find insights", "analytics", "major incident detection"],
     "**Insights** shows KB analytics, emerging/major-incident clusters and warehouse analytics over 46,606 real ServiceNow tickets.",
     "/insights", "all"),
    (["what can the copilot do", "guide me through the app"],
     "Ask me about a problem (*\"VPN keeps disconnecting\"*), a ticket (*\"status of TCK-00005\"*), your queue, SLA risks, proposals or "
     "how to use any page. Admins can also ask about system health, alerts and quality.", "/", "all"),
    (["how do I approve an article", "review a proposal", "how do I reject a proposal"],
     "Knowledge base → **Approval queue**: read the curator agent's checks and closest existing articles, edit if needed, then **Approve & "
     "publish** (re-indexed in seconds) or **Reject** with a note the engineer will see.", "/admin/knowledge", "admin"),
    (["how do I write an article as admin"], "Knowledge base → **Write article** publishes directly (admins need no approval).",
     "/admin/knowledge", "admin"),
    (["how do I add a new user", "change a user's tier", "give admin rights"],
     "**Users & roles** → create a user (role engineer/admin, tier L1-L3), change the tier or role in the row, or disable the account.",
     "/admin/users", "admin"),
    (["where is the audit log"], "**Audit log** lists sign-ins, ticket actions, approvals, user changes and LLM checks, filterable by user "
     "or action.", "/admin/audit", "admin"),
    (["how do I reindex the knowledge base"], "System → **Re-index**. Approved articles are re-indexed automatically; this rebuilds on demand.",
     "/admin/system", "admin"),
    (["how do I check if the llm is working", "test the llm"],
     "System → **Test LLM chain** calls every model live and shows which fallback level answered (1-2 = OpenRouter model, 3 = ML fallback). "
     "Or run `python scripts/check_llm.py`.", "/admin/system", "admin"),
    (["what is the curator agent"], "It pre-reviews every proposed article: near-duplicate check, completeness, personal data, secrets and "
     "planted instructions - then recommends approve / merge / reject.", "/admin/knowledge", "admin"),
]


class Guide:
    def __init__(self):
        self.rows = [(q, a, link, roles) for qs, a, link, roles in GUIDE for q in qs]
        self.vec = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True).fit([r[0] for r in self.rows])
        self.mat = self.vec.transform([r[0] for r in self.rows])

    def answer(self, text: str, role: str) -> tuple[str, str, float] | None:
        sims = cosine_similarity(self.vec.transform([text]), self.mat)[0]
        for i in sims.argsort()[::-1]:
            q, a, link, roles = self.rows[i]
            if roles in ("all", role):
                return (a, link, float(sims[i])) if sims[i] >= 0.2 else None
        return None
