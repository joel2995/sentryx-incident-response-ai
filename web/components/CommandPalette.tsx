"use client";

/* Ctrl/Cmd + K: jump to any page, ask the knowledge base, or open a ticket by number. */
import { ArrowRight, CornerDownLeft, Search, Ticket } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { useAuth } from "@/lib/auth";
import { NAV } from "@/lib/nav";

interface Action { id: string; label: string; hint: string; icon: typeof Search; run: () => void }

export default function CommandPalette() {
  const router = useRouter();
  const { user } = useAuth();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setOpen((o) => !o); }
      if (e.key === "Escape") setOpen(false);
    };
    const ev = () => setOpen(true);
    window.addEventListener("keydown", key);
    window.addEventListener("open-command-palette", ev);
    return () => { window.removeEventListener("keydown", key); window.removeEventListener("open-command-palette", ev); };
  }, []);
  useEffect(() => { if (open) { setQ(""); setSel(0); setTimeout(() => input.current?.focus(), 0); } }, [open]);

  const actions = useMemo<Action[]>(() => {
    const go = (href: string) => () => { setOpen(false); router.push(href); };
    const term = q.trim().toLowerCase();
    const pages = NAV.filter((n) => !n.admin || user?.role === "admin")
      .filter((n) => !term || `${n.label} ${n.keywords ?? ""}`.toLowerCase().includes(term))
      .map((n) => ({ id: n.href, label: n.label, hint: n.group || "Home", icon: n.icon, run: go(n.href) }));
    const out: Action[] = [];
    const tck = term.match(/^(tck-)?0*(\d{1,5})$/);
    if (tck) out.push({ id: "tck", label: `Open ticket TCK-${tck[2].padStart(5, "0")}`, hint: "Ticket", icon: Ticket, run: go(`/tickets/${Number(tck[2])}`) });
    if (term.length > 3) out.push({ id: "ask", label: `Ask the knowledge base: “${q.trim()}”`, hint: "Resolve", icon: Search,
      run: go(`/resolve?q=${encodeURIComponent(q.trim())}`) });
    return [...out, ...pages];
  }, [q, router, user]);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/40 px-4 pt-[12vh]" onMouseDown={() => setOpen(false)}>
      <div role="dialog" aria-label="Quick actions" onMouseDown={(e) => e.stopPropagation()}
        className="w-full max-w-xl overflow-hidden rounded-xl border border-border bg-surface shadow-2xl">
        <div className="flex items-center gap-3 border-b border-border px-4">
          <Search size={17} className="text-muted" />
          <input ref={input} value={q} onChange={(e) => { setQ(e.target.value); setSel(0); }}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(s + 1, actions.length - 1)); }
              if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(s - 1, 0)); }
              if (e.key === "Enter") actions[sel]?.run();
            }}
            placeholder="Search pages, type a ticket number, or ask a question…"
            className="w-full bg-transparent py-3.5 text-sm text-ink outline-none placeholder:text-muted" />
          <kbd className="rounded border border-border px-1.5 font-mono text-[10px] text-muted">Esc</kbd>
        </div>
        <ul className="max-h-80 overflow-y-auto p-1.5">
          {actions.length === 0 && <li className="px-3 py-6 text-center text-sm text-muted">No matches</li>}
          {actions.map((a, i) => (
            <li key={a.id}>
              <button onMouseEnter={() => setSel(i)} onClick={a.run}
                className={`flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm ${i === sel ? "bg-accent-soft text-ink" : "text-ink-2"}`}>
                <a.icon size={16} className={i === sel ? "text-accent" : "text-muted"} />
                <span className="flex-1 truncate">{a.label}</span>
                <span className="text-xs text-muted">{a.hint}</span>
                {i === sel ? <CornerDownLeft size={13} className="text-muted" /> : <ArrowRight size={13} className="text-transparent" />}
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
