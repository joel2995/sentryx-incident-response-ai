"use client";

/* Rex conversation view: live cause probabilities, the current step, what has been tried, the chat and the actions.
   Used by the floating Rex panel and embedded on the ticket page (the conversation travels with the ticket). */
import { Bot, Loader2, Send } from "lucide-react";
import Link from "next/link";
import { Fragment, ReactNode, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";

export interface RexMeta { quick?: { label: string; action: string; value?: string }[]; actions?: { label: string; action?: string; href?: string }[] }
export interface RexMessage { id: number; sender: "user" | "rex"; author: string | null; tier: string | null; text: string; ts: string; meta: RexMeta }
export interface RexView {
  id: number; ticket_id: number | null; ticket_number: string | null; status: string; title: string | null; problem: string | null;
  facts: Record<string, string>; triage: { category: string; priority: string; team: string } | null;
  candidates: { cause: string; prob: number; title: string; eliminated: boolean; steps: number }[];
  current: { cause: string; step: number; total: number; text: string; cites: string[] } | null;
  tried: { text: string; result: string; who: string; tier: string }[];
  messages: RexMessage[];
}

const STATUS: Record<string, string> = { diagnosing: "Diagnosing", guiding: "Guiding the fix", resolved: "Resolved", escalated: "Escalated", stuck: "Needs escalation" };

/* small, safe markdown: **bold**, *italic*, `code`, "- " / "1. " lists, "---" rules */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)/g).map((p, i) =>
    p.startsWith("**") && p.endsWith("**") ? <b key={i}>{p.slice(2, -2)}</b>
      : p.startsWith("*") && p.endsWith("*") && p.length > 2 ? <i key={i}>{p.slice(1, -1)}</i>
        : p.startsWith("`") && p.endsWith("`") ? <code key={i} className="rounded bg-surface px-1 text-xs">{p.slice(1, -1)}</code>
          : <Fragment key={i}>{p}</Fragment>);
}
export function Markdown({ text }: { text: string }) {
  return (
    <div className="space-y-1.5">
      {text.split("\n\n").map((block, bi) => {
        if (block.trim() === "---") return <hr key={bi} className="border-border" />;
        const lines = block.split("\n");
        if (lines.length > 1 && lines.slice(1).every((l) => /^(- |\d+\. )/.test(l)) && !/^(- |\d+\. )/.test(lines[0])) {
          return <div key={bi}><p>{inline(lines[0])}</p><ul className="mt-1 space-y-0.5">{lines.slice(1).map((l, li) =>
            <li key={li} className="flex gap-1.5"><span className="text-muted">{/^\d/.test(l) ? l.split(".")[0] + "." : "•"}</span><span>{inline(l.replace(/^(- |\d+\. )/, ""))}</span></li>)}</ul></div>;
        }
        if (lines.every((l) => /^(- |\d+\. )/.test(l))) {
          return <ul key={bi} className="space-y-0.5">{lines.map((l, li) =>
            <li key={li} className="flex gap-1.5"><span className="text-muted">{/^\d/.test(l) ? l.split(".")[0] + "." : "•"}</span><span>{inline(l.replace(/^(- |\d+\. )/, ""))}</span></li>)}</ul>;
        }
        return <p key={bi}>{lines.map((l, li) => <Fragment key={li}>{li > 0 && <br />}{inline(l)}</Fragment>)}</p>;
      })}
    </div>
  );
}

export default function RexChat({ conv, onUpdate, compact = false, onNavigate }: {
  conv: RexView; onUpdate: (v: RexView) => void; compact?: boolean; onNavigate?: () => void;
}) {
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }); }, [conv.messages.length, busy]);

  const send = async (body: { text?: string; action?: string; value?: string }) => {
    if (busy) return;
    setBusy(true); setErr(null);
    try { onUpdate(await api<RexView>(`api/v1/rex/conversations/${conv.id}/turn`, { body })); setInput(""); }
    catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  };
  const last = [...conv.messages].reverse().find((m) => m.sender === "rex");
  const live = conv.candidates.filter((c) => !c.eliminated);

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* live state: status, causes, current step */}
      <div className="space-y-2 border-b border-border px-4 py-3 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className={`rounded-full px-2 py-0.5 font-medium ${conv.status === "resolved" ? "bg-emerald-500/15 text-emerald-600"
            : conv.status === "escalated" || conv.status === "stuck" ? "bg-amber-500/15 text-amber-600" : "bg-accent-soft text-accent-soft-ink"}`}>
            {STATUS[conv.status] ?? conv.status}</span>
          {conv.ticket_number && conv.ticket_id && <Link href={`/tickets/${conv.ticket_id}`} onClick={onNavigate} className="text-accent-soft-ink hover:underline">{conv.ticket_number}</Link>}
          {conv.triage && <span className="text-muted">{conv.triage.category} · {conv.triage.priority}</span>}
          {conv.tried.length > 0 && <span className="text-muted">· {conv.tried.length} step{conv.tried.length > 1 ? "s" : ""} tried</span>}
        </div>
        {live.length > 0 && (
          <div className="space-y-1">
            {live.slice(0, compact ? 2 : 3).map((c) => (
              <div key={c.cause} className="flex items-center gap-2" title={c.cause}>
                <div className="h-1.5 w-20 shrink-0 overflow-hidden rounded-full bg-surface-2"><div className="h-full rounded-full bg-accent" style={{ width: `${Math.round(c.prob * 100)}%` }} /></div>
                <span className="w-9 shrink-0 tabular-nums text-ink">{Math.round(c.prob * 100)}%</span>
                <span className="truncate text-ink-2">{c.cause}</span>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 py-4 text-sm">
        {conv.messages.map((m) => (
          <div key={m.id} className={m.sender === "user" ? "flex justify-end" : "flex justify-start gap-2"}>
            {m.sender === "rex" && <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-accent-soft text-accent-soft-ink"><Bot size={13} /></span>}
            <div className={`max-w-[88%] rounded-2xl px-3.5 py-2.5 ${m.sender === "user" ? "bg-accent text-accent-ink" : "bg-surface-2 text-ink"}`}>
              {m.sender === "user" && m.author && <p className="mb-0.5 text-[10px] opacity-80">{m.author}{m.tier ? ` · ${m.tier}` : ""}</p>}
              {m.sender === "rex" ? <Markdown text={m.text} /> : m.text}
              {m.sender === "rex" && (m.meta.actions ?? []).some((a) => a.href) && (
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {m.meta.actions!.filter((a) => a.href).map((a) => (
                    <Link key={a.href} href={a.href!} onClick={onNavigate} className="rounded-full border border-border bg-surface px-2.5 py-1 text-xs text-accent-soft-ink hover:bg-accent-soft">{a.label} →</Link>
                  ))}
                </div>
              )}
            </div>
          </div>
        ))}
        {busy && <div className="flex items-center gap-2 text-xs text-muted"><Loader2 size={14} className="animate-spin" /> Rex is thinking…</div>}
        {err && <p className="text-xs text-red-500">{err}</p>}
        <div ref={end} />
      </div>

      {/* quick replies (answers / step results) + actions for the latest Rex message */}
      {last && ((last.meta.quick ?? []).length > 0 || (last.meta.actions ?? []).some((a) => a.action)) && (
        <div className="flex flex-wrap gap-1.5 border-t border-border px-3 py-2">
          {(last.meta.quick ?? []).map((q) => (
            <button key={q.label + (q.value ?? "")} disabled={busy} onClick={() => send({ action: q.action, value: q.value })}
              className="rounded-full border border-border bg-surface px-2.5 py-1 text-xs text-ink hover:bg-surface-2 disabled:opacity-50">{q.label}</button>
          ))}
          {(last.meta.actions ?? []).filter((a) => a.action).map((a) => (
            <button key={a.label} disabled={busy} onClick={() => send({ action: a.action })}
              className="rounded-full bg-accent-soft px-2.5 py-1 text-xs font-medium text-accent-soft-ink hover:brightness-95 disabled:opacity-50">{a.label}</button>
          ))}
        </div>
      )}
      <form onSubmit={(e) => { e.preventDefault(); if (input.trim()) send({ text: input.trim() }); }} className="flex items-center gap-2 border-t border-border px-3 py-3">
        <input value={input} onChange={(e) => setInput(e.target.value)} maxLength={2000}
          placeholder={conv.problem ? "Reply to Rex (e.g. \"didn't work\", \"escalate\")…" : "Describe the incident in your own words…"}
          className="min-w-0 flex-1 rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-accent" />
        <button type="submit" disabled={busy || !input.trim()} aria-label="Send"
          className="rounded-lg bg-accent p-2 text-accent-ink transition hover:brightness-110 disabled:opacity-50"><Send size={16} /></button>
      </form>
    </div>
  );
}
