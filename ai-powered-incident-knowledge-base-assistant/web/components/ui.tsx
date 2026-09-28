"use client";

import { AlertTriangle, Check, ChevronDown, CircleX, Diamond, Loader2 } from "lucide-react";
import { ReactNode, useEffect, useRef, useState } from "react";
import { useAuth } from "@/lib/auth";

export function PageHeader({ title, subtitle, icon }: { title: string; subtitle?: ReactNode; icon?: ReactNode }) {
  return (
    <header className="mb-6">
      <h1 className="flex items-center gap-3 text-2xl font-semibold tracking-tight text-ink sm:text-3xl">
        {icon && <span className="text-accent">{icon}</span>}
        {title}
      </h1>
      {subtitle && <p className="mt-2 max-w-3xl text-sm leading-6 text-ink-2">{subtitle}</p>}
    </header>
  );
}

export function Card({ children, className = "", title, action }: { children: ReactNode; className?: string; title?: ReactNode; action?: ReactNode }) {
  return (
    <section className={`rounded-xl border border-border bg-surface p-5 ${className}`}>
      {(title || action) && (
        <div className="mb-4 flex items-center justify-between gap-3">
          {title && <h2 className="text-sm font-semibold text-ink">{title}</h2>}
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

export function Metric({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) {
  return (
    <div className="min-w-0 rounded-xl border border-border bg-surface px-4 py-3">
      <div className="truncate text-xs font-medium text-ink-2">{label}</div>
      <div className="mt-1 truncate text-2xl font-semibold tabular-nums text-ink">{value}</div>
      {sub && <div className="mt-0.5 truncate text-xs text-muted">{sub}</div>}
    </div>
  );
}

type Level = "good" | "warning" | "serious" | "critical";
const ICON: Record<Level, ReactNode> = {
  good: <Check size={13} strokeWidth={3} />,
  warning: <AlertTriangle size={13} strokeWidth={2.5} />,
  serious: <Diamond size={12} strokeWidth={2.5} />,
  critical: <CircleX size={13} strokeWidth={2.5} />,
};

/** Status is always icon + label, never colour alone. */
export function StatusBadge({ level, children }: { level: Level; children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-xs font-medium text-ink"
      style={{ borderColor: `var(--${level})` }}>
      <span style={{ color: `var(--${level})` }}>{ICON[level]}</span>
      {children}
    </span>
  );
}

export function Chip({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex items-center rounded-full border border-accent/25 bg-accent-soft px-2 py-0.5 font-mono text-[11px] text-accent-soft-ink">
      {children}
    </span>
  );
}

export function Meter({ value, label }: { value: number; label: ReactNode }) {
  const v = Math.max(0, Math.min(1, value));
  return (
    <div className="space-y-1.5">
      <div className="flex items-baseline justify-between gap-2 text-sm">
        <span className="text-ink-2">{label}</span>
        <span className="font-semibold tabular-nums text-ink">{value.toFixed(2)}</span>
      </div>
      <div className="h-2 overflow-hidden rounded-full bg-surface-2" role="meter" aria-valuenow={v} aria-valuemin={0} aria-valuemax={1}>
        <div className="h-full rounded-full bg-accent transition-all" style={{ width: `${v * 100}%` }} />
      </div>
    </div>
  );
}

export function Button({ children, onClick, disabled, loading, variant = "primary", type = "button", className = "" }: {
  children: ReactNode; onClick?: () => void; disabled?: boolean; loading?: boolean;
  variant?: "primary" | "secondary" | "ghost"; type?: "button" | "submit"; className?: string;
}) {
  const styles = {
    primary: "bg-accent text-accent-ink hover:brightness-110 border-transparent",
    secondary: "bg-surface text-ink border-border hover:bg-surface-2",
    ghost: "bg-transparent text-ink-2 border-transparent hover:bg-surface-2 hover:text-ink",
  }[variant];
  return (
    <button type={type} onClick={onClick} disabled={disabled || loading}
      className={`inline-flex items-center justify-center gap-2 rounded-lg border px-3.5 py-2 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-50 ${styles} ${className}`}>
      {loading && <Loader2 size={15} className="animate-spin" />}
      {children}
    </button>
  );
}

export function Spinner({ label = "Loading..." }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 py-8 text-sm text-ink-2">
      <Loader2 size={16} className="animate-spin" /> {label}
    </div>
  );
}

export function Alert({ kind = "info", children }: { kind?: "info" | "warning" | "error"; children: ReactNode }) {
  const style = {
    info: "border-accent/30 bg-accent-soft text-accent-soft-ink",
    warning: "border-[var(--warning)]/50 bg-[var(--warning)]/10 text-ink",
    error: "border-[var(--critical)]/50 bg-[var(--critical)]/10 text-ink",
  }[kind];
  return <div className={`rounded-lg border px-4 py-3 text-sm leading-6 ${style}`}>{children}</div>;
}

export function Toggle({ checked, onChange, label, hint }: { checked: boolean; onChange: (v: boolean) => void; label: string; hint?: string }) {
  return (
    <label className="flex cursor-pointer items-start gap-3 py-1" title={hint}>
      <button type="button" role="switch" aria-checked={checked} onClick={() => onChange(!checked)}
        className={`relative mt-0.5 h-5 w-9 shrink-0 rounded-full transition ${checked ? "bg-accent" : "bg-border"}`}>
        <span className={`absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition ${checked ? "left-[18px]" : "left-0.5"}`} />
      </button>
      <span className="text-sm text-ink">{label}{hint && <span className="block text-xs text-muted">{hint}</span>}</span>
    </label>
  );
}

export function Select({ label, value, onChange, options }: { label: string; value: string; onChange: (v: string) => void; options: string[] }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block text-xs font-medium text-ink-2">{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)}
        className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-accent">
        {options.map((o) => <option key={o}>{o}</option>)}
      </select>
    </label>
  );
}

export function MultiSelect({ label, options, value, onChange }: { label: string; options: string[]; value: string[]; onChange: (v: string[]) => void }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const close = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);
  const toggle = (o: string) => onChange(value.includes(o) ? value.filter((x) => x !== o) : [...value, o]);
  return (
    <div className="relative text-sm" ref={ref}>
      <span className="mb-1 block text-xs font-medium text-ink-2">{label}</span>
      <button type="button" onClick={() => setOpen(!open)}
        className="flex w-full items-center justify-between gap-2 rounded-lg border border-border bg-surface px-3 py-2 text-left text-ink focus:border-accent">
        <span className={`truncate ${value.length ? "" : "text-muted"}`}>{value.length ? value.join(", ") : "Any"}</span>
        <ChevronDown size={15} className="shrink-0 text-muted" />
      </button>
      {open && (
        <div className="absolute z-20 mt-1 max-h-64 w-full overflow-auto rounded-lg border border-border bg-surface p-1 shadow-lg">
          {options.map((o) => (
            <button type="button" key={o} onClick={() => toggle(o)}
              className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left hover:bg-surface-2">
              <span className={`flex h-4 w-4 items-center justify-center rounded border ${value.includes(o) ? "border-accent bg-accent text-white" : "border-border"}`}>
                {value.includes(o) && <Check size={11} strokeWidth={3} />}
              </span>
              {o}
            </button>
          ))}
          {value.length > 0 && (
            <button type="button" onClick={() => onChange([])} className="w-full rounded-md px-2 py-1.5 text-left text-xs text-muted hover:bg-surface-2">
              Clear
            </button>
          )}
        </div>
      )}
    </div>
  );
}

export function Expander({ title, children, defaultOpen = false }: { title: ReactNode; children: ReactNode; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="rounded-xl border border-border bg-surface">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}
        className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left text-sm font-medium text-ink hover:bg-surface-2/60">
        <span className="min-w-0">{title}</span>
        <ChevronDown size={16} className={`shrink-0 text-muted transition ${open ? "rotate-180" : ""}`} />
      </button>
      {open && <div className="border-t border-border px-4 py-4">{children}</div>}
    </div>
  );
}

export function Tabs({ tabs }: { tabs: { id: string; label: string; content: ReactNode }[] }) {
  const [active, setActive] = useState(tabs[0]?.id);
  return (
    <div>
      <div className="mb-4 flex gap-1 overflow-x-auto border-b border-border" role="tablist">
        {tabs.map((t) => (
          <button key={t.id} role="tab" aria-selected={active === t.id} onClick={() => setActive(t.id)}
            className={`-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium transition ${active === t.id ? "border-accent text-ink" : "border-transparent text-ink-2 hover:text-ink"}`}>
            {t.label}
          </button>
        ))}
      </div>
      {tabs.find((t) => t.id === active)?.content}
    </div>
  );
}

export function JsonView({ data, maxHeight = 420 }: { data: unknown; maxHeight?: number }) {
  return (
    <pre className="overflow-auto rounded-lg border border-border bg-surface-2 p-3 font-mono text-xs leading-5 text-ink" style={{ maxHeight }}>
      {JSON.stringify(data, null, 2)}
    </pre>
  );
}

export function DataTable({ rows, columns }: { rows: Record<string, unknown>[]; columns?: string[] }) {
  if (!rows.length) return <p className="text-sm text-muted">No rows.</p>;
  const cols = columns ?? Object.keys(rows[0]);
  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <table className="w-full text-left text-sm">
        <thead className="bg-surface-2 text-xs text-ink-2">
          <tr>{cols.map((c) => <th key={c} className="whitespace-nowrap px-3 py-2 font-medium">{c.replaceAll("_", " ")}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className="border-t border-border hover:bg-surface-2/60">
              {cols.map((c) => <td key={c} className="px-3 py-2 align-top tabular-nums text-ink">{fmt(r[c])}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function fmt(v: unknown): string {
  if (v === null || v === undefined) return "–";
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : Math.abs(v) >= 100 ? v.toFixed(0) : Math.abs(v) >= 10 ? v.toFixed(1) : v.toFixed(3);
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

export function useToast() {
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => {
    if (!msg) return;
    const t = setTimeout(() => setMsg(null), 2800);
    return () => clearTimeout(t);
  }, [msg]);
  const node = msg ? (
    <div role="status" className="fixed bottom-5 right-5 z-50 rounded-lg border border-border bg-surface px-4 py-3 text-sm text-ink shadow-lg">
      {msg}
    </div>
  ) : null;
  return { toast: setMsg, toastNode: node };
}

/** Client-side role gate for admin pages (the API enforces the same rule server-side). */
export function AdminOnly({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  if (loading) return <Spinner />;
  if (user?.role !== "admin") {
    return <Alert kind="warning">This page is for knowledge-base admins. Sign in with an admin account to continue.</Alert>;
  }
  return <>{children}</>;
}

export function PriorityBadge({ p }: { p: string }) {
  const tone: Record<string, string> = {
    P1: "border-[var(--critical)] text-ink", P2: "border-[var(--serious)] text-ink", P3: "border-[var(--warning)] text-ink", P4: "border-border text-ink-2",
  };
  return <span className={`inline-flex rounded-md border px-1.5 py-0.5 font-mono text-[11px] font-semibold ${tone[p] ?? tone.P4}`}>{p}</span>;
}

const STATUS_STYLE: Record<string, string> = {
  open: "bg-accent-soft text-accent-soft-ink", in_progress: "bg-[var(--warning)]/15 text-ink", escalated: "bg-[var(--serious)]/15 text-ink",
  resolved: "bg-[var(--good)]/15 text-ink", closed: "bg-surface-2 text-ink-2", pending: "bg-[var(--warning)]/15 text-ink",
  approved: "bg-[var(--good)]/15 text-ink", rejected: "bg-[var(--critical)]/15 text-ink",
};

export function StatusPill({ s }: { s: string }) {
  return <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium capitalize ${STATUS_STYLE[s] ?? "bg-surface-2 text-ink-2"}`}>{s.replace("_", " ")}</span>;
}

/** SLA countdown: remaining time (or overdue) against the due timestamp; re-renders every 30 s. */
export function SlaTimer({ due, done }: { due: string | null; done?: boolean }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 30000); return () => clearInterval(t); }, []);
  if (!due) return <span className="text-muted">–</span>;
  if (done) return <span className="text-xs text-muted">met / closed</span>;
  const ms = new Date(due).getTime() - now;
  const abs = Math.abs(ms) / 60000;
  const txt = abs >= 60 * 24 ? `${Math.floor(abs / 1440)}d ${Math.floor((abs % 1440) / 60)}h` : abs >= 60 ? `${Math.floor(abs / 60)}h ${Math.round(abs % 60)}m` : `${Math.round(abs)}m`;
  if (ms < 0) return <StatusBadge level="critical">Breached {txt} ago</StatusBadge>;
  if (ms < 3600000) return <StatusBadge level="warning">{txt} left</StatusBadge>;
  return <span className="text-xs tabular-nums text-ink-2">{txt} left</span>;
}
