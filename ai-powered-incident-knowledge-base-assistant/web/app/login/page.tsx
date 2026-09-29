"use client";

import { BookCheck, Bot, BrainCircuit, Loader2, ShieldCheck, Sparkles, Workflow } from "lucide-react";
import { FormEvent, useState } from "react";

const POINTS = [
  { icon: Sparkles, title: "Grounded answers", text: "Hybrid search over past incidents, with every fix step cited to a real ticket." },
  { icon: Workflow, title: "L1 → L2 → L3 agents", text: "Auto-triage, SLA prediction, root-cause analysis and a ready handoff packet." },
  { icon: BookCheck, title: "Self-learning knowledge base", text: "Resolved tickets become new KB articles after admin review." },
  { icon: Bot, title: "Rex, your troubleshooter", text: "Asks the right question, guides the fix step by step and hands over to the next tier with everything tried." },
  { icon: ShieldCheck, title: "Enterprise controls", text: "Role-based access, audit trail, PII redaction, LLM fallback chain." },
];

export default function LoginPage() {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setLoading(true); setErr(null);
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username, password }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Sign-in failed");
      const next = new URLSearchParams(window.location.search).get("next");
      window.location.href = next && next.startsWith("/") ? next : data.user?.role === "admin" ? "/admin" : "/";
    } catch (e) {
      setErr((e as Error).message);
      setLoading(false);
    }
  }

  return (
    <div className="grid min-h-screen lg:grid-cols-2">
      <section className="hidden flex-col justify-between bg-sidebar p-12 lg:flex">
        <div className="flex items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent text-white"><BrainCircuit size={22} /></span>
          <span className="text-lg font-semibold text-ink">ResolveX</span>
        </div>
        <div>
          <h1 className="max-w-md text-3xl font-semibold leading-tight tracking-tight text-ink">
            Resolve recurring IT incidents in minutes, not hours.
          </h1>
          <ul className="mt-8 space-y-5">
            {POINTS.map(({ icon: Icon, title, text }) => (
              <li key={title} className="flex gap-3">
                <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent-soft text-accent"><Icon size={16} /></span>
                <span><span className="block text-sm font-semibold text-ink">{title}</span><span className="text-sm text-ink-2">{text}</span></span>
              </li>
            ))}
          </ul>
        </div>
        <p className="text-xs text-muted">ResolveX · AI-Powered Incident Knowledge Base Assistant · Prodapt capstone</p>
      </section>

      <section className="flex items-center justify-center px-6 py-12">
        <form onSubmit={submit} className="w-full max-w-sm">
          <div className="mb-8 flex items-center gap-3 lg:hidden">
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-accent text-white"><BrainCircuit size={20} /></span>
            <span className="font-semibold text-ink">ResolveX</span>
          </div>
          <h2 className="text-2xl font-semibold tracking-tight text-ink">Sign in</h2>
          <p className="mt-1 text-sm text-ink-2">IT support engineers and knowledge-base admins.</p>
          <label className="mt-8 block text-sm">
            <span className="mb-1 block text-xs font-medium text-ink-2">Username</span>
            <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" required
              className="w-full rounded-lg border border-border bg-surface px-3 py-2.5 text-sm text-ink outline-none focus:border-accent" />
          </label>
          <label className="mt-4 block text-sm">
            <span className="mb-1 block text-xs font-medium text-ink-2">Password</span>
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required
              className="w-full rounded-lg border border-border bg-surface px-3 py-2.5 text-sm text-ink outline-none focus:border-accent" />
          </label>
          {err && <p role="alert" className="mt-4 rounded-lg border border-[var(--critical)]/50 bg-[var(--critical)]/10 px-3 py-2 text-sm text-ink">{err}</p>}
          <button type="submit" disabled={loading}
            className="mt-6 flex w-full items-center justify-center gap-2 rounded-lg bg-accent py-2.5 text-sm font-medium text-accent-ink hover:brightness-110 disabled:opacity-60">
            {loading && <Loader2 size={15} className="animate-spin" />} Sign in
          </button>
          <div className="mt-8 rounded-lg border border-border bg-surface-2 p-3 text-xs leading-5 text-ink-2">
            <p className="font-medium text-ink">Demo accounts</p>
            <p><span className="font-mono">admin</span>: knowledge-base admin</p>
            <p><span className="font-mono">l1.engineer</span> · <span className="font-mono">l2.engineer</span> · <span className="font-mono">l3.engineer</span>: IT support engineers (one per tier)</p>
            <p className="mt-1 text-muted">Passwords are set in the API&apos;s <span className="font-mono">.env</span> (defaults in <span className="font-mono">.env.example</span>).</p>
          </div>
        </form>
      </section>
    </div>
  );
}
