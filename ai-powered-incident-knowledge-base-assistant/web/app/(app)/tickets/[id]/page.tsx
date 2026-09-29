"use client";

import { ArrowLeft, ArrowUpRight, CheckCircle2, Hand, MessageSquare, Play, Plus, X } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Card, Chip, JsonView, Meter, PriorityBadge, Select, SlaTimer, Spinner, StatusPill, Toggle, useToast } from "@/components/ui";
import RexTicketPanel from "@/components/RexTicketPanel";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Ticket } from "@/lib/types";

const NEXT_TIER: Record<string, string> = { L1: "L2", L2: "L3" };
const TIER_ROLE: Record<string, string> = { L1: "Service desk", L2: "Technical specialists", L3: "Engineering experts" };

const EVENT_DOT: Record<string, string> = {
  created: "bg-accent", triage: "bg-accent", duplicate: "bg-[var(--warning)]", comment: "bg-[var(--muted)]", status: "bg-[var(--warning)]",
  assigned: "bg-[var(--muted)]", escalated: "bg-[var(--serious)]", resolved: "bg-[var(--good)]", kb_proposed: "bg-[var(--good)]",
  kb_published: "bg-[var(--good)]", kb_rejected: "bg-[var(--critical)]",
};

export default function TicketDetail() {
  const { id } = useParams<{ id: string }>();
  const [t, setT] = useState<Ticket | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [comment, setComment] = useState("");
  const [showResolve, setShowResolve] = useState(false);
  const [notes, setNotes] = useState("");
  const [rootCause, setRootCause] = useState("");
  const [steps, setSteps] = useState<string[]>([""]);
  const [fixWorked, setFixWorked] = useState<"yes" | "partly" | "no">("yes");
  const [propose, setPropose] = useState(true);
  const [errorMsg, setErrorMsg] = useState("");
  const [showEscalate, setShowEscalate] = useState(false);
  const [reason, setReason] = useState("");
  const { user } = useAuth();
  const { toast, toastNode } = useToast();

  const load = useCallback(() => api<Ticket>(`api/v1/tickets/${id}`).then(setT).catch((e) => setErr(e.message)), [id]);
  useEffect(() => { load(); }, [load]);

  function prefillFromSuggestion() {
    const r = t?.suggested_resolution;
    if (!r) return;
    setRootCause(r.likely_root_causes[0]?.root_cause ?? "");
    setSteps(r.steps.map((s) => s.action));
    setNotes(r.summary.replace(/^\[LLM unavailable - [^\]]*\] /, ""));
  }

  async function act(name: string, fn: () => Promise<Ticket>, msg: string): Promise<boolean> {
    setBusy(name); setErr(null);
    try { setT(await fn()); toast(msg); return true; } catch (e) { setErr((e as Error).message); return false; } finally { setBusy(null); }
  }

  if (err && !t) return <Alert kind="error">{err}</Alert>;
  if (!t) return <Spinner />;
  const done = ["resolved", "closed"].includes(t.status);
  const r = t.suggested_resolution;

  return (
    <>
      {toastNode}
      <Link href="/tickets" className="mb-4 inline-flex items-center gap-1.5 text-sm text-ink-2 hover:text-ink"><ArrowLeft size={15} /> Tickets</Link>
      <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="font-mono text-muted">{t.number}</span><PriorityBadge p={t.priority} /><StatusPill s={t.status} />
            {t.duplicate_of && <span className="text-xs text-ink-2">· possible duplicate of <b>{t.duplicate_of}</b></span>}
          </div>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight text-ink">{t.title}</h1>
          <p className="mt-2 max-w-3xl whitespace-pre-line text-sm leading-6 text-ink-2">{t.description}</p>
        </div>
        {!done && (
          <div className="flex flex-wrap gap-2">
            {t.status === "open" && (
              <Button variant="secondary" loading={busy === "start"} onClick={() => act("start", () => api(`api/v1/tickets/${t.id}/status`, { body: { status: "in_progress" } }), "Work started")}>
                <Play size={14} /> Start work
              </Button>
            )}
            {t.assignee !== user?.username && (
              <Button variant="secondary" loading={busy === "claim"} onClick={() => act("claim", () => api(`api/v1/tickets/${t.id}/claim`, { method: "POST" }), "You own this ticket now")}>
                <Hand size={14} /> Claim
              </Button>
            )}
            {NEXT_TIER[t.support_tier] && (
              <Button variant="secondary" onClick={() => setShowEscalate(!showEscalate)}>
                <ArrowUpRight size={14} /> Escalate to {NEXT_TIER[t.support_tier]}
              </Button>
            )}
            <Button onClick={() => { setShowResolve(true); if (!steps[0]) prefillFromSuggestion(); }}><CheckCircle2 size={14} /> Resolve</Button>
          </div>
        )}
      </div>
      {err && <div className="mb-4"><Alert kind="error">{err}</Alert></div>}
      {showEscalate && !done && NEXT_TIER[t.support_tier] && (
        <Card className="mb-6" title={`Escalate ${t.support_tier} → ${NEXT_TIER[t.support_tier]} (${TIER_ROLE[NEXT_TIER[t.support_tier]]})`}
          action={<button onClick={() => setShowEscalate(false)} className="text-muted hover:text-ink" aria-label="Close"><X size={16} /></button>}>
          <p className="mb-3 text-sm text-ink-2">The agents build a handoff packet{NEXT_TIER[t.support_tier] === "L2" ? " and root-cause hypotheses" : ", root-cause analysis and an ITIL problem-record draft"},
            and the ticket is assigned to the least-busy {NEXT_TIER[t.support_tier]} engineer.</p>
          <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={2} placeholder="Why are you escalating? What did you already try?"
            className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-accent" />
          <Button className="mt-3" loading={busy === "esc"} onClick={() => act("esc", () => api(`api/v1/tickets/${t.id}/escalate`, { body: { reason: reason || null } }),
            `Escalated to ${NEXT_TIER[t.support_tier]}`).then((ok) => { if (ok) { setShowEscalate(false); setReason(""); } })}>
            Escalate to {NEXT_TIER[t.support_tier]}
          </Button>
        </Card>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          {showResolve && !done && (
            <Card title="Resolve ticket" action={<button onClick={() => setShowResolve(false)} className="text-muted hover:text-ink" aria-label="Close"><X size={16} /></button>}>
              <div className="space-y-3 text-sm">
                <p className="text-xs text-ink-2">Pre-filled from the suggested resolution. Edit to match what actually fixed it; this is what the knowledge base will learn.</p>
                <label className="block"><span className="mb-1 block text-xs font-medium text-ink-2">Root cause</span>
                  <input value={rootCause} onChange={(e) => setRootCause(e.target.value)} className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-ink outline-none focus:border-accent" /></label>
                <div><span className="mb-1 block text-xs font-medium text-ink-2">Steps that fixed it</span>
                  <div className="space-y-2">
                    {steps.map((s, i) => (
                      <div key={i} className="flex gap-2">
                        <span className="mt-2 w-5 text-right text-xs text-muted">{i + 1}.</span>
                        <input value={s} onChange={(e) => setSteps(steps.map((x, j) => (j === i ? e.target.value : x)))}
                          className="flex-1 rounded-lg border border-border bg-surface px-3 py-2 text-ink outline-none focus:border-accent" />
                        <button onClick={() => setSteps(steps.filter((_, j) => j !== i))} className="text-muted hover:text-ink" aria-label="Remove step"><X size={15} /></button>
                      </div>
                    ))}
                    <button onClick={() => setSteps([...steps, ""])} className="inline-flex items-center gap-1 text-xs text-accent hover:underline"><Plus size={13} /> Add step</button>
                  </div>
                </div>
                <label className="block"><span className="mb-1 block text-xs font-medium text-ink-2">Resolution notes</span>
                  <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={3} className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-ink outline-none focus:border-accent" /></label>
                <div className="grid gap-3 sm:grid-cols-2">
                  <Select label="Did the suggested KB fix work?" value={fixWorked} onChange={(v) => setFixWorked(v as typeof fixWorked)} options={["yes", "partly", "no"]} />
                  <label className="block"><span className="mb-1 block text-xs font-medium text-ink-2">Exact error message (optional)</span>
                    <input value={errorMsg} onChange={(e) => setErrorMsg(e.target.value)} className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-ink outline-none focus:border-accent" /></label>
                </div>
                <Toggle checked={propose} onChange={setPropose} label="Propose this fix as a new knowledge-base article" hint="An admin reviews it before it is published and indexed" />
                <Button loading={busy === "resolve"} disabled={rootCause.trim().length < 3 || notes.trim().length < 3 || !steps.some((s) => s.trim())}
                  onClick={() => act("resolve", () => api(`api/v1/tickets/${t.id}/resolve`, {
                    body: { resolution_notes: notes, root_cause: rootCause, steps: steps.filter((s) => s.trim()), fix_worked: fixWorked,
                      propose_to_kb: propose, error_message: errorMsg || null } }), propose ? "Resolved - proposed to the knowledge base" : "Resolved")
                    .then((ok) => { if (ok) setShowResolve(false); })}>
                  Resolve ticket
                </Button>
              </div>
            </Card>
          )}

          {done && t.root_cause && (
            <Card title="Resolution">
              <p className="text-sm text-ink"><b>Root cause:</b> {t.root_cause}</p>
              <p className="mt-2 whitespace-pre-line text-sm text-ink-2">{t.resolution_notes}</p>
              <p className="mt-2 text-xs text-muted">Suggested KB fix worked: {t.fix_worked}</p>
            </Card>
          )}

          <RexTicketPanel ticketId={Number(id)} onChanged={load} />

          <Card title="Suggested resolution (knowledge base)">
            {!r ? <p className="text-sm text-muted">No suggestion attached.</p> : (
              <div className="space-y-3 text-sm leading-6 text-ink">
                <p>{r.summary}</p>
                <ol className="space-y-1.5">
                  {r.steps.map((s, i) => (
                    <li key={i} className="flex gap-2"><span className="text-muted">{i + 1}.</span>
                      <span>{s.action} <span className="ml-1 inline-flex flex-wrap gap-1 align-middle">{s.citations.map((c) => <Chip key={c}>{c}</Chip>)}</span></span></li>
                  ))}
                </ol>
                {r.workaround && <p><b>Workaround:</b> {r.workaround}</p>}
              </div>
            )}
            {t.similar_incidents?.length ? (
              <div className="mt-4 flex flex-wrap items-center gap-1 border-t border-border pt-3 text-xs text-ink-2">Similar incidents: {t.similar_incidents.map((i) => <Chip key={i}>{i}</Chip>)}</div>
            ) : null}
          </Card>

          {t.handoff && (
            <Card title={`Escalation: now at ${t.handoff.final_tier}`}>
              {t.handoff.history && t.handoff.history.length > 0 && (
                <ol className="mb-3 space-y-1 text-sm">{t.handoff.history.map((h, i) => (
                  <li key={i} className="text-ink-2"><b className="text-ink">{String(h.handoff)}</b> by {String(h.requested_by)}: {String(h.reason)}</li>))}</ol>
              )}
              <ol className="space-y-2 text-sm">{t.handoff.timeline.map((s) => <li key={s.stage}><b className="text-ink">{s.stage}:</b> <span className="text-ink-2">{s.summary}</span></li>)}</ol>
              {t.handoff.problem_record && (
                <div className="mt-3 rounded-lg border border-[var(--serious)]/50 bg-[var(--serious)]/10 p-3 text-sm text-ink">
                  <p className="font-semibold">ITIL problem record (draft)</p>
                  <p>{String(t.handoff.problem_record.title ?? "")}</p>
                  <p className="text-ink-2">Permanent fix: {String(t.handoff.problem_record.permanent_fix ?? "")}</p>
                  <p className="text-ink-2">Prevention: {String(t.handoff.problem_record.prevention ?? "")}</p>
                </div>
              )}
              {t.handoff.packet && <div className="mt-3"><p className="mb-2 text-xs font-medium text-ink-2">Latest handoff packet</p><JsonView data={t.handoff.packet} maxHeight={260} /></div>}
            </Card>
          )}

          <Card title="Activity">
            <ol className="relative space-y-4 border-l border-border pl-5">
              {t.events?.map((e) => (
                <li key={e.id} className="relative">
                  <span className={`absolute -left-[26px] top-1.5 h-2.5 w-2.5 rounded-full ring-4 ring-[var(--surface)] ${EVENT_DOT[e.kind] ?? "bg-[var(--muted)]"}`} />
                  <p className="text-sm text-ink">{e.message}</p>
                  <p className="text-xs text-muted">{e.actor} · {new Date(e.ts).toLocaleString()}</p>
                </li>
              ))}
            </ol>
            <div className="mt-4 flex gap-2 border-t border-border pt-4">
              <input value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Add a comment or work note…"
                className="flex-1 rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-accent" />
              <Button variant="secondary" disabled={!comment.trim()} loading={busy === "comment"}
                onClick={() => act("comment", () => api(`api/v1/tickets/${t.id}/comment`, { body: { message: comment } }), "Comment added").then((ok) => { if (ok) setComment(""); })}>
                <MessageSquare size={14} /> Comment
              </Button>
            </div>
          </Card>
        </div>

        <div className="space-y-6">
          <Card title="Details">
            <dl className="space-y-2.5 text-sm">
              {[["Category", t.category], ["Team", t.assignment_group], ["Tier", `${t.support_tier} · ${TIER_ROLE[t.support_tier] ?? ""}`], ["Environment", t.environment],
                ["Assignee", t.assignee], ["Created by", t.created_by], ["Created", new Date(t.created_at).toLocaleString()]].map(([k, v]) => (
                <div key={k} className="flex justify-between gap-3"><dt className="text-ink-2">{k}</dt><dd className="text-right text-ink">{v}</dd></div>
              ))}
            </dl>
          </Card>
          <Card title="SLA">
            <div className="space-y-3 text-sm">
              <div className="flex justify-between"><span className="text-ink-2">Target</span><span className="text-ink">{t.sla_target_hrs} h</span></div>
              <div className="flex items-center justify-between"><span className="text-ink-2">Due</span><SlaTimer due={t.sla_due_at} done={done} /></div>
              <div className="flex justify-between"><span className="text-ink-2">Predicted ETA</span><span className="text-ink">p50 {t.eta_p50} h · p90 {t.eta_p90} h</span></div>
              <Meter value={t.sla_breach_risk ?? 0} label="Predicted breach risk" />
            </div>
          </Card>
        </div>
      </div>
    </>
  );
}
