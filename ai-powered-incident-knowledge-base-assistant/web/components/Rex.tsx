"use client";

/* Floating Rex launcher on every page. Starts a troubleshooting conversation for a new problem; other pages can open it
   pre-filled with `window.dispatchEvent(new CustomEvent("rex:open", { detail: { message } }))`. */
import { Loader2, Plus, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { RexAvatar } from "@/components/Brand";
import RexChat, { RexView } from "@/components/RexChat";
import { api } from "@/lib/api";

const KEY = "rex-conversation";

export function openRex(message?: string) {
  window.dispatchEvent(new CustomEvent("rex:open", { detail: { message } }));
}

export default function Rex() {
  const [open, setOpen] = useState(false);
  const [conv, setConv] = useState<RexView | null>(null);
  const [starting, setStarting] = useState(false);
  const [first, setFirst] = useState("");

  const start = useCallback(async (message?: string) => {
    setStarting(true);
    try {
      const v = await api<RexView>("api/v1/rex/conversations", { body: { message: message || null } });
      setConv(v);
      try { sessionStorage.setItem(KEY, String(v.id)); } catch { /* storage unavailable */ }
    } finally { setStarting(false); }
  }, []);

  // resume the conversation of this browser tab
  useEffect(() => {
    if (!open || conv) return;
    let id: string | null = null;
    try { id = sessionStorage.getItem(KEY); } catch { /* ignore */ }
    if (id) api<RexView>(`api/v1/rex/conversations/${id}`).then(setConv).catch(() => { try { sessionStorage.removeItem(KEY); } catch { /* */ } });
  }, [open, conv]);

  useEffect(() => {
    const h = (e: Event) => {
      const msg = (e as CustomEvent<{ message?: string }>).detail?.message;
      setOpen(true);
      if (msg) start(msg);
    };
    window.addEventListener("rex:open", h);
    return () => window.removeEventListener("rex:open", h);
  }, [start]);

  return (
    <>
      {!open && (
        <button onClick={() => setOpen(true)} aria-label="Ask Rex, the troubleshooter" title="Ask Rex"
          className="group rex-pulse fixed bottom-5 right-5 z-40 rounded-full shadow-lg shadow-indigo-500/30 ring-2 ring-white/80 transition hover:scale-105 dark:ring-white/10">
          <RexAvatar size={52} />
          <span className="pointer-events-none absolute right-full top-1/2 mr-3 -translate-y-1/2 whitespace-nowrap rounded-md bg-ink px-2 py-1 text-xs font-medium text-bg opacity-0 shadow transition group-hover:opacity-100">
            Ask Rex</span>
        </button>
      )}
      {open && (
        <section aria-label="Rex troubleshooter"
          className="fixed bottom-5 right-5 z-40 flex h-[min(640px,calc(100vh-2.5rem))] w-[min(420px,calc(100vw-2.5rem))] flex-col overflow-hidden rounded-2xl border border-border bg-surface shadow-2xl">
          <header className="flex items-center justify-between border-b border-border px-4 py-3">
            <div className="flex items-center gap-2">
              <RexAvatar size={32} />
              <div><p className="text-sm font-semibold text-ink">Rex</p><p className="text-xs text-muted">ResolveX incident troubleshooter</p></div>
            </div>
            <div className="flex items-center gap-1">
              {conv && <button onClick={() => { setConv(null); setFirst(""); try { sessionStorage.removeItem(KEY); } catch { /* */ } }}
                className="flex items-center gap-1 rounded-md px-2 py-1 text-xs text-ink-2 hover:bg-surface-2" title="New conversation"><Plus size={14} /> New</button>}
              <button onClick={() => setOpen(false)} aria-label="Close" className="rounded-md p-1 text-ink-2 hover:bg-surface-2"><X size={17} /></button>
            </div>
          </header>
          {conv ? (
            <div className="min-h-0 flex-1"><RexChat conv={conv} onUpdate={setConv} compact onNavigate={() => setOpen(false)} /></div>
          ) : (
            <div className="flex flex-1 flex-col justify-between p-4 text-sm">
              <div className="space-y-3 text-ink-2">
                <p className="text-ink">Describe the incident in your own words. I&apos;ll:</p>
                <ul className="list-disc space-y-1 pl-5">
                  <li>narrow down the cause with 1-2 quick questions,</li>
                  <li>guide the documented fix <b>one step at a time</b> (every step cited),</li>
                  <li>and if it isn&apos;t solved, <b>escalate with a handoff</b> of everything we tried.</li>
                </ul>
                <p className="text-xs text-muted">Working a ticket? Open it - Rex continues that ticket&apos;s conversation across L1, L2 and L3.</p>
              </div>
              <form onSubmit={(e) => { e.preventDefault(); if (first.trim()) start(first.trim()); }} className="mt-4 space-y-2">
                <textarea value={first} onChange={(e) => setFirst(e.target.value)} rows={3} maxLength={2000} autoFocus
                  placeholder="e.g. Users say the app freezes when they save records"
                  className="w-full resize-none rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-accent" />
                <button type="submit" disabled={starting || !first.trim()}
                  className="flex w-full items-center justify-center gap-2 rounded-lg bg-accent px-3 py-2 text-sm font-medium text-accent-ink hover:brightness-110 disabled:opacity-50">
                  {starting && <Loader2 size={15} className="animate-spin" />} Start troubleshooting
                </button>
              </form>
            </div>
          )}
        </section>
      )}
    </>
  );
}
