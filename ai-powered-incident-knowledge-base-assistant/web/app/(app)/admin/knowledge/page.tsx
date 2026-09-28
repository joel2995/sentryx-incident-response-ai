"use client";

import { BookCheck, Check, RefreshCw, Sparkles, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import ArticleForm from "@/components/ArticleForm";
import { AdminOnly, Alert, Button, Card, DataTable, PageHeader, Select, Spinner, StatusBadge, Tabs, useToast } from "@/components/ui";
import { api, CATEGORIES } from "@/lib/api";

interface Candidate {
  id: number; ts: string; source: string; ticket_id: number | null; submitted_by: string; status: string;
  reviewed_by: string | null; review_note: string | null; published_incident_id: string | null; payload: Record<string, string>;
}
interface Job { state: string; started: string | null; finished: string | null; error: string | null; meta: Record<string, unknown> | null; trigger: string | null }
interface Curator {
  recommendation: string; quality_score: number; duplicate_risk: boolean; pii_found: string[];
  checks: { check: string; passed: boolean }[]; similar_existing: { incident_id: string; title: string; similarity: number }[];
}
interface Gap { query: string; conf: number; n: number; last_seen: string; negative: number }

const SOURCE: Record<string, string> = { ticket: "resolved ticket", proposal: "engineer proposal", draft: "AI draft (knowledge gap)", admin: "admin" };
const EDITABLE: [string, string][] = [["incident_title", "Title"], ["description", "Symptoms / description"], ["root_cause", "Root cause"],
  ["resolution_steps", "Resolution steps (separate with |)"], ["resolution_summary", "Summary"], ["category", "Category"]];

function CandidateCard({ c, onDone }: { c: Candidate; onDone: (msg: string) => void }) {
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const val = (k: string) => edits[k] ?? c.payload[k] ?? "";
  const cur = (c.payload as unknown as { _curator?: Curator })._curator;
  async function review(action: "approve" | "reject") {
    setBusy(action); setErr(null);
    try {
      await api(`api/v1/admin/kb/candidates/${c.id}/${action}`, { body: { note: note || null, edits: action === "approve" ? edits : null } });
      onDone(action === "approve" ? `Published ${c.payload.incident_id} - re-indexing in the background` : "Proposal rejected");
    } catch (e) { setErr((e as Error).message); } finally { setBusy(null); }
  }
  return (
    <Card title={<span className="flex flex-wrap items-center gap-2">#{c.id} · {c.payload.incident_title}
      <span className="text-xs font-normal text-ink-2">from {SOURCE[c.source] ?? c.source} · {c.submitted_by} · {new Date(c.ts).toLocaleString()}</span></span>}>
      <div className="grid gap-3 md:grid-cols-2">
        {EDITABLE.map(([k, label]) => (
          <label key={k} className={`block text-sm ${["description", "resolution_steps"].includes(k) ? "md:col-span-2" : ""}`}>
            <span className="mb-1 block text-xs font-medium text-ink-2">{label}</span>
            {k === "category" ? (
              <select value={val(k)} onChange={(e) => setEdits({ ...edits, [k]: e.target.value })}
                className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink">{CATEGORIES.map((x) => <option key={x}>{x}</option>)}</select>
            ) : (
              <textarea value={val(k)} rows={["description", "resolution_steps"].includes(k) ? 3 : 1} onChange={(e) => setEdits({ ...edits, [k]: e.target.value })}
                className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-accent" />
            )}
          </label>
        ))}
      </div>
      {cur && (
        <div className="mt-4 rounded-lg border border-border bg-surface-2 p-3 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-semibold text-ink">Knowledge-curator agent</span>
            <StatusBadge level={cur.recommendation === "approve" ? "good" : cur.duplicate_risk ? "serious" : "warning"}>
              Recommends: {cur.recommendation}</StatusBadge>
            <span className="text-xs text-ink-2">quality {Math.round(cur.quality_score * 100)}%</span>
          </div>
          <ul className="mt-2 grid gap-x-4 gap-y-0.5 text-xs sm:grid-cols-2">
            {cur.checks.map((k) => <li key={k.check} className={k.passed ? "text-ink-2" : "text-ink"}>{k.passed ? "✓" : "✗"} {k.check}</li>)}
          </ul>
          <p className="mt-2 text-xs text-ink-2">Closest existing: {cur.similar_existing.map((x) => `${x.incident_id} "${x.title}" (${x.similarity})`).join(" · ")}</p>
        </div>
      )}
      <p className="mt-2 text-xs text-muted">Publishes as <span className="font-mono">{c.payload.incident_id}</span> · {c.payload.priority} · {c.payload.assignment_group}</p>
      {err && <div className="mt-3"><Alert kind="error">{err}</Alert></div>}
      <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-border pt-4">
        <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Review note (shown to the author)"
          className="min-w-[200px] flex-1 rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-accent" />
        <Button variant="secondary" loading={busy === "reject"} onClick={() => review("reject")}><X size={14} /> Reject</Button>
        <Button loading={busy === "approve"} onClick={() => review("approve")}><Check size={14} /> Approve & publish</Button>
      </div>
    </Card>
  );
}

function Knowledge() {
  const [pending, setPending] = useState<Candidate[] | null>(null);
  const [history, setHistory] = useState<Candidate[]>([]);
  const [job, setJob] = useState<Job | null>(null);
  const [gaps, setGaps] = useState<Gap[]>([]);
  const [draftFor, setDraftFor] = useState("");
  const [draft, setDraft] = useState<Record<string, unknown> | null>(null);
  const [draftCat, setDraftCat] = useState("Application");
  const [busy, setBusy] = useState<string | null>(null);
  const { toast, toastNode } = useToast();

  const load = useCallback(() => {
    api<Candidate[]>("api/v1/admin/kb/candidates", { params: { status: "pending" } }).then(setPending).catch(() => setPending([]));
    api<Candidate[]>("api/v1/admin/kb/candidates").then((all) => setHistory(all.filter((c) => c.status !== "pending"))).catch(() => {});
    api<Job>("api/v1/admin/reindex").then(setJob).catch(() => {});
    api<{ knowledge_gaps: Gap[] }>("api/v1/feedback/summary")
      .then((d) => { setGaps(d.knowledge_gaps); setDraftFor((f) => f || d.knowledge_gaps[0]?.query || ""); }).catch(() => {});
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (job?.state !== "running") return;
    const t = setInterval(() => api<Job>("api/v1/admin/reindex").then((j) => { setJob(j); if (j.state !== "running") toast(`Re-index ${j.state}`); }), 1500);
    return () => clearInterval(t);
  }, [job?.state, toast]);

  const done = (msg: string) => { toast(msg); load(); api<Job>("api/v1/admin/reindex").then(setJob).catch(() => {}); };
  async function reindex() {
    setBusy("reindex");
    try { setJob(await api<Job>("api/v1/admin/reindex", { method: "POST" })); } finally { setBusy(null); }
  }
  async function makeDraft() {
    setBusy("draft");
    try { setDraft(await api("api/v1/knowledge-gaps/draft", { method: "POST", params: { query: draftFor } })); } finally { setBusy(null); }
  }
  async function submitDraft() {
    setBusy("submit");
    try { await api("api/v1/admin/kb/drafts/promote", { body: { draft, category: draftCat } }); setDraft(null); done("Draft added to the approval queue"); }
    finally { setBusy(null); }
  }

  return (
    <div className="space-y-6">
      {toastNode}
      <Card>
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <RefreshCw size={16} className={`text-accent ${job?.state === "running" ? "animate-spin" : ""}`} />
          <span className="text-ink">Search index: <b>{job?.state === "running" ? "re-indexing…" : job?.state === "failed" ? "last re-index failed" : "up to date"}</b></span>
          {job?.finished && <span className="text-xs text-muted">last run {new Date(job.finished).toLocaleString()} ({job.trigger})
            {job.meta ? ` · ${job.meta.rows} incidents, ${job.meta.re_embedded} re-embedded, ${job.meta.reload_seconds}s` : ""}
            {job.meta && Number(job.meta.rejected_rows) > 0 ? ` · ${job.meta.rejected_rows} row(s) failed validation and were quarantined` : ""}</span>}
          {job?.error && <span className="text-xs text-[var(--critical)]">{job.error}</span>}
          <div className="flex-1" />
          <Button variant="secondary" onClick={reindex} loading={busy === "reindex" || job?.state === "running"}>Re-index now</Button>
        </div>
      </Card>
      <Tabs tabs={[
        { id: "pending", label: `Approval queue (${pending?.length ?? 0})`, content: !pending ? <Spinner /> : pending.length === 0 ? (
          <Alert>Nothing to review. Proposals arrive from engineers (resolved tickets or the Propose-article page) and from AI drafts of knowledge gaps.</Alert>
        ) : <div className="space-y-4">{pending.map((c) => <CandidateCard key={c.id} c={c} onDone={done} />)}</div> },
        { id: "new", label: "Write article", content: <ArticleForm mode="publish" onDone={done} /> },
        { id: "gaps", label: `Knowledge gaps (${gaps.length})`, content: (
          <div className="space-y-4">
            <p className="text-sm text-ink-2">Questions the knowledge base answered with low confidence, or that users down-voted. Draft an article with AI, check it, then submit it for approval.</p>
            {gaps.length === 0 ? <Alert>No gaps yet.</Alert> : (
              <>
                <DataTable rows={gaps as unknown as Record<string, unknown>[]} />
                <div className="flex flex-wrap items-end gap-3">
                  <div className="min-w-[260px] flex-1"><Select label="Draft an article for" value={draftFor} onChange={setDraftFor} options={gaps.map((g) => g.query)} /></div>
                  <Button onClick={makeDraft} loading={busy === "draft"} disabled={!draftFor}><Sparkles size={14} /> Draft with AI</Button>
                </div>
              </>
            )}
            {draft && (
              <Card title={String(draft.title ?? "Draft")}>
                <div className="grid gap-4 text-sm md:grid-cols-2">
                  {(["symptoms", "possible_causes", "diagnostic_steps", "open_questions"] as const).map((k) => (
                    <div key={k}><p className="mb-1 text-xs font-medium capitalize text-ink-2">{k.replace("_", " ")}</p>
                      <ul className="ml-4 list-disc text-ink">{((draft[k] as string[]) ?? []).map((x) => <li key={x}>{x}</li>)}</ul></div>
                  ))}
                </div>
                <p className="mt-3 text-xs text-muted">Generated by: {String(draft.generated_by)} · {String(draft.status)}</p>
                <div className="mt-4 flex flex-wrap items-end gap-3 border-t border-border pt-4">
                  <div className="w-56"><Select label="Category" value={draftCat} onChange={setDraftCat} options={CATEGORIES} /></div>
                  <Button onClick={submitDraft} loading={busy === "submit"}>Submit for approval</Button>
                </div>
              </Card>
            )}
          </div>
        ) },
        { id: "history", label: "Review history", content: (
          <DataTable rows={history.map((c) => ({ id: c.id, title: c.payload.incident_title, source: SOURCE[c.source] ?? c.source, submitted_by: c.submitted_by,
            status: c.status, reviewed_by: c.reviewed_by, published_as: c.published_incident_id, note: c.review_note }))} />
        ) },
      ]} />
    </div>
  );
}

export default function KnowledgePage() {
  return (
    <>
      <PageHeader title="Knowledge base management" icon={<BookCheck size={26} />}
        subtitle="Engineers propose, admins approve. Fixes from resolved tickets, engineer proposals and AI drafts for knowledge gaps are reviewed here, then published and indexed without downtime. Admins can also write articles directly." />
      <AdminOnly><Knowledge /></AdminOnly>
    </>
  );
}
