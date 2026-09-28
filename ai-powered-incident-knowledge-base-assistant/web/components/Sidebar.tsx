"use client";

import { BrainCircuit, Command, LogOut, Menu, Moon, Sun, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { NAV } from "@/lib/nav";

function ThemeToggle() {
  const [dark, setDark] = useState(false);
  useEffect(() => {
    let saved: string | null = null;
    try { saved = localStorage.getItem("theme"); } catch {}
    const isDark = saved ? saved === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
    setDark(isDark);
    if (saved) document.documentElement.dataset.theme = saved;
  }, []);
  const flip = () => {
    const next = dark ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("theme", next); } catch {}
    setDark(!dark);
  };
  return (
    <button onClick={flip} aria-label={dark ? "Switch to light mode" : "Switch to dark mode"}
      className="rounded-md p-1.5 text-ink-2 hover:bg-surface-2 hover:text-ink">
      {dark ? <Sun size={16} /> : <Moon size={16} />}
    </button>
  );
}

/** Live counters next to nav items: open tickets (everyone), pending KB approvals (admins). */
function useBadges(isAdmin: boolean) {
  const [b, setB] = useState<Record<string, number>>({});
  useEffect(() => {
    let alive = true;
    const load = async () => {
      const next: Record<string, number> = {};
      try {
        const mine = await api<{ status: string }[]>("api/v1/tickets", { params: { scope: "mine" } });
        next["/tickets"] = mine.filter((t) => ["open", "in_progress", "escalated"].includes(t.status)).length;
        if (isAdmin) next["/admin/knowledge"] = (await api<unknown[]>("api/v1/admin/kb/candidates", { params: { status: "pending" } })).length;
      } catch {}
      if (alive) setB(next);
    };
    load();
    const t = setInterval(load, 30000);
    return () => { alive = false; clearInterval(t); };
  }, [isAdmin]);
  return b;
}

export default function Sidebar() {
  const path = usePathname();
  const { user, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const isAdmin = user?.role === "admin";
  const badges = useBadges(isAdmin);
  useEffect(() => setOpen(false), [path]);
  const items = NAV.filter((n) => !n.admin || isAdmin);

  const nav = (
    <nav className="flex h-full flex-col p-3">
      <Link href="/" className="mb-3 flex items-center gap-2.5 px-3 pt-2">
        <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent text-white"><BrainCircuit size={18} /></span>
        <span className="text-sm font-semibold leading-tight text-ink">Incident KB<br /><span className="font-normal text-ink-2">Assistant</span></span>
      </Link>
      <button onClick={() => window.dispatchEvent(new Event("open-command-palette"))}
        className="mx-1 mb-2 flex items-center justify-between rounded-lg border border-border bg-surface px-3 py-1.5 text-xs text-muted hover:text-ink">
        <span className="flex items-center gap-2"><Command size={13} /> Quick actions</span>
        <kbd className="rounded border border-border px-1.5 font-mono text-[10px]">Ctrl K</kbd>
      </button>
      <div className="flex-1 space-y-0.5 overflow-y-auto">
        {items.map(({ href, label, icon: Icon, group }, i) => {
          const active = href === "/" ? path === "/" : href === "/admin" ? path === "/admin" : path.startsWith(href);
          const heading = group && group !== items[i - 1]?.group;
          return (
            <div key={href}>
              {heading && <p className="mb-1 mt-4 px-3 text-[11px] font-semibold uppercase tracking-wide text-muted">{group}</p>}
              <Link href={href}
                className={`flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition ${active ? "bg-surface font-medium text-ink shadow-sm ring-1 ring-border" : "text-ink-2 hover:bg-surface-2 hover:text-ink"}`}>
                <Icon size={16} className={active ? "text-accent" : ""} />
                <span className="flex-1">{label}</span>
                {badges[href] ? <span className="rounded-full bg-accent px-1.5 text-[11px] font-semibold tabular-nums text-white">{badges[href]}</span> : null}
              </Link>
            </div>
          );
        })}
      </div>
      <div className="mt-3 flex items-center gap-2 border-t border-border px-1 pt-3">
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-accent-soft text-xs font-semibold uppercase text-accent-soft-ink">
          {(user?.full_name ?? user?.username ?? "?").split(/[ .]/).map((w) => w[0]).slice(0, 2).join("")}
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium text-ink">{user?.full_name ?? "…"}</p>
          <p className="truncate text-xs text-muted">{user ? `${user.username} · ${user.role}` : ""}</p>
        </div>
        <ThemeToggle />
        <button onClick={logout} aria-label="Sign out" title="Sign out" className="rounded-md p-1.5 text-ink-2 hover:bg-surface-2 hover:text-ink">
          <LogOut size={16} />
        </button>
      </div>
    </nav>
  );
  return (
    <>
      <div className="sticky top-0 z-30 flex items-center justify-between border-b border-border bg-sidebar px-4 py-3 lg:hidden">
        <span className="text-sm font-semibold text-ink">Incident KB Assistant</span>
        <button onClick={() => setOpen(!open)} aria-label="Toggle navigation" className="rounded-md p-1.5 text-ink hover:bg-surface-2">
          {open ? <X size={20} /> : <Menu size={20} />}
        </button>
      </div>
      {open && <div className="fixed inset-0 z-40 lg:hidden"><div className="absolute inset-0 bg-black/30" onClick={() => setOpen(false)} />
        <aside className="absolute inset-y-0 left-0 w-64 border-r border-border bg-sidebar">{nav}</aside></div>}
      <aside className="sticky top-0 hidden h-screen w-64 shrink-0 border-r border-border bg-sidebar lg:block">{nav}</aside>
    </>
  );
}
