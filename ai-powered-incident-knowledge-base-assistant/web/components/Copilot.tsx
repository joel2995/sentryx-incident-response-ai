"use client";

/* Incident Copilot: floating chat panel available on every page, for engineers and admins (answers are role-scoped
   by the API). Messages keep a per-tab thread id so the assistant remembers the last ticket discussed. */
import { Bot, Loader2, Send, X } from "lucide-react";
import Link from "next/link";
import { Fragment, ReactNode, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";

interface Action { label: string; href: string }
interface Reply { reply: string; intent: string; confidence: number | null; actions: Action[]; suggestions: string[] }
interface Msg { role: "user" | "bot"; text: string; actions?: Action[]; intent?: string; confidence?: number | null }

/* tiny, safe markdown: **bold**, *italic*, `code`, "- " bullets, "1. " numbered lines */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)/g).map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**")) return <b key={i}>{part.slice(2, -2)}</b>;
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) return <i key={i}>{part.slice(1, -1)}</i>;
    if (part.startsWith("`") && part.endsWith("`")) return <code key={i} className="rounded bg-surface-2 px-1 text-xs">{part.slice(1, -1)}</code>;
    return <Fragment key={i}>{part}</Fragment>;
  });
}

function Markdown({ text }: { text: string }) {
  return (
    <div className="space-y-1.5">
      {text.split("\n\n").map((block, bi) => {
        const lines = block.split("\n");
        if (lines.every((l) => /^(- |\d+\. )/.test(l))) {
          return <ul key={bi} className="space-y-1">{lines.map((l, li) => (
            <li key={li} className="flex gap-1.5"><span className="text-muted">{/^\d/.test(l) ? l.split(".")[0] + "." : "•"}</span>
              <span>{inline(l.replace(/^(- |\d+\. )/, ""))}</span></li>))}</ul>;
        }
        return <p key={bi}>{lines.map((l, li) => <Fragment key={li}>{li > 0 && <br />}{inline(l)}</Fragment>)}</p>;
      })}
    </div>
  );
}

function threadId(): string {
  try {
    let t = sessionStorage.getItem("copilot-thread");
    if (!t) { t = Math.random().toString(36).slice(2, 12); sessionStorage.setItem("copilot-thread", t); }
    return t;
  } catch { return "default"; }
}

export default function Copilot() {
  const [open, setOpen] = useState(false);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (open && !suggestions.length) api<{ suggestions: string[] }>("api/v1/assistant/suggestions").then((r) => setSuggestions(r.suggestions)).catch(() => {});
  }, [open, suggestions.length]);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs, busy]);

  const send = async (text: string) => {
    const t = text.trim();
    if (!t || busy) return;
    setInput("");
    setMsgs((m) => [...m, { role: "user", text: t }]);
    setBusy(true);
    try {
      const r = await api<Reply>("api/v1/assistant/chat", { body: { message: t, thread_id: threadId() } });
      setMsgs((m) => [...m, { role: "bot", text: r.reply, actions: r.actions, intent: r.intent, confidence: r.confidence }]);
      if (r.suggestions?.length) setSuggestions(r.suggestions);
    } catch (e) {
      setMsgs((m) => [...m, { role: "bot", text: `Sorry - ${(e as Error).message}` }]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {!open && (
        <button onClick={() => setOpen(true)} aria-label="Open Copilot"
          className="fixed bottom-5 right-5 z-40 flex items-center gap-2 rounded-full bg-accent px-4 py-3 text-sm font-medium text-accent-ink shadow-lg transition hover:brightness-110">
          <Bot size={18} /> Copilot
        </button>
      )}
      {open && (
        <section aria-label="Incident Copilot"
          className="fixed bottom-5 right-5 z-40 flex h-[min(600px,calc(100vh-2.5rem))] w-[min(400px,calc(100vw-2.5rem))] flex-col overflow-hidden rounded-2xl border border-border bg-surface shadow-2xl">
          <header className="flex items-center justify-between border-b border-border px-4 py-3">
            <div className="flex items-center gap-2">
              <span className="flex h-8 w-8 items-center justify-center rounded-full bg-accent-soft text-accent-soft-ink"><Bot size={17} /></span>
              <div><p className="text-sm font-semibold text-ink">Incident Copilot</p>
                <p className="text-xs text-muted">Tickets · SLAs · fixes · how-to</p></div>
            </div>
            <button onClick={() => setOpen(false)} aria-label="Close" className="rounded-md p-1 text-ink-2 hover:bg-surface-2"><X size={17} /></button>
          </header>

          <div className="flex-1 space-y-3 overflow-y-auto px-4 py-4 text-sm">
            {!msgs.length && (
              <div className="rounded-xl bg-surface-2 p-3 text-ink-2">
                Hi! Describe a problem and I&apos;ll find the documented fix, or ask about a ticket (<i>status of TCK-00005</i>), your queue,
                SLA risks, proposals or how to use any page.
              </div>
            )}
            {msgs.map((m, i) => (
              <div key={i} className={m.role === "user" ? "flex justify-end" : "flex justify-start"}>
                <div className={`max-w-[88%] rounded-2xl px-3.5 py-2.5 ${m.role === "user" ? "bg-accent text-accent-ink" : "bg-surface-2 text-ink"}`}>
                  {m.role === "bot" ? <Markdown text={m.text} /> : m.text}
                  {m.actions && m.actions.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {m.actions.map((a) => (
                        <Link key={a.href + a.label} href={a.href} onClick={() => setOpen(false)}
                          className="rounded-full border border-border bg-surface px-2.5 py-1 text-xs text-accent-soft-ink hover:bg-accent-soft">{a.label} →</Link>
                      ))}
                    </div>
                  )}
                  {m.intent && <p className="mt-1.5 text-[10px] uppercase tracking-wide text-muted">{m.intent.replace("_", " ")}
                    {m.confidence != null ? ` · ${Math.round(m.confidence * 100)}%` : ""}</p>}
                </div>
              </div>
            ))}
            {busy && <div className="flex items-center gap-2 text-xs text-muted"><Loader2 size={14} className="animate-spin" /> thinking…</div>}
            <div ref={end} />
          </div>

          {suggestions.length > 0 && (
            <div className="flex gap-1.5 overflow-x-auto border-t border-border px-3 py-2">
              {suggestions.map((s) => (
                <button key={s} onClick={() => send(s)} disabled={busy}
                  className="shrink-0 rounded-full border border-border px-2.5 py-1 text-xs text-ink-2 hover:bg-surface-2 hover:text-ink">{s}</button>
              ))}
            </div>
          )}
          <form onSubmit={(e) => { e.preventDefault(); send(input); }} className="flex items-center gap-2 border-t border-border px-3 py-3">
            <input value={input} onChange={(e) => setInput(e.target.value)} placeholder="Ask the Copilot…" maxLength={2000}
              className="min-w-0 flex-1 rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-accent" />
            <button type="submit" disabled={busy || !input.trim()} aria-label="Send"
              className="rounded-lg bg-accent p-2 text-accent-ink transition hover:brightness-110 disabled:opacity-50"><Send size={16} /></button>
          </form>
        </section>
      )}
    </>
  );
}
