"use client";

import { ArrowRight, BookCheck, BookPlus, FlaskConical, Gauge, LineChart, MessagesSquare, Route, Search, SearchCheck, Ticket, Workflow } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";
import { Alert } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { SAMPLES } from "@/lib/samples";
import type { Ready } from "@/lib/types";

const SUPPORT = [
  { href: "/resolve", icon: Search, title: "Resolve", text: "Search past incidents and get a grounded, cited fix. Rate the answer." },
  { href: "/tickets", icon: Ticket, title: "Tickets", text: "Your queue and your tier's queue: work, escalate one tier (L1 → L2 → L3) or resolve tickets with SLA timers." },
  { href: "/triage", icon: Route, title: "Triage", text: "Classify a new ticket: category, priority, owning team, SLA risk, ETA." },
  { href: "/agents", icon: Workflow, title: "Escalate (L1 → L3) simulation", text: "Watch the L1 → L2 → L3 agents hand an issue over via A2A, with RCA and a handoff packet." },
];
const KNOWLEDGE = [
  { href: "/kb/propose", icon: BookPlus, title: "Propose article", text: "Solved something new? Write it up - an admin reviews it before it is published." },
  { href: "/insights", icon: LineChart, title: "Insights", text: "Knowledge-base analytics and emerging / major-incident detection." },
];
const ADMIN = [
  { href: "/admin", icon: Gauge, title: "Admin overview", text: "KPIs, major-incident alerts, pending approvals and recent activity." },
  { href: "/admin/knowledge", icon: BookCheck, title: "Knowledge base", text: "Approve, edit or reject proposals (pre-checked by the curator agent), write articles, knowledge gaps." },
  { href: "/evaluation", icon: FlaskConical, title: "Evaluation", text: "Retrieval and resolution quality metrics on labelled queries." },
  { href: "/feedback", icon: MessagesSquare, title: "Feedback", text: "Ratings, fix outcomes and usage that drive improvement." },
];

function Tile({ href, icon: Icon, title, text }: (typeof SUPPORT)[number]) {
  return (
    <Link href={href} className="group rounded-xl border border-border bg-surface p-4 transition hover:border-accent/50 hover:shadow-sm">
      <div className="flex items-center gap-3">
        <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent-soft text-accent"><Icon size={16} /></span>
        <h3 className="flex-1 text-sm font-semibold text-ink">{title}</h3>
        <ArrowRight size={15} className="text-muted transition group-hover:translate-x-0.5 group-hover:text-accent" />
      </div>
      <p className="mt-2 text-sm leading-6 text-ink-2">{text}</p>
    </Link>
  );
}

export default function Home() {
  const router = useRouter();
  const { user } = useAuth();
  const second = user?.role === "admin" ? [...KNOWLEDGE, ...ADMIN] : KNOWLEDGE;
  const [q, setQ] = useState("");
  const [ready, setReady] = useState<Ready | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api<Ready>("ready").then(setReady).catch((e) => setErr(e.message)); }, []);

  const ask = (text: string) => { if (text.trim()) router.push(`/resolve?q=${encodeURIComponent(text.trim())}`); };
  const submit = (e: FormEvent) => { e.preventDefault(); ask(q); };

  return (
    <>
      <section className="mx-auto max-w-3xl pb-10 pt-4 text-center sm:pt-10">
        <span className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-[#6366f1] to-[#22d3ee] text-white shadow-lg shadow-indigo-500/20"><SearchCheck size={26} /></span>
        <h1 className="mt-5 text-3xl font-semibold tracking-tight text-ink sm:text-4xl">What&apos;s going wrong?</h1>
        <p className="mt-3 text-base leading-7 text-ink-2">
          Describe the incident in plain English. You&apos;ll get the most similar past incidents and a resolution grounded in how they were fixed.
        </p>
        <form onSubmit={submit} className="mt-7 flex flex-col gap-2 sm:flex-row">
          <label htmlFor="ask" className="sr-only">Describe the incident</label>
          <div className="relative flex-1">
            <Search size={18} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" />
            <input id="ask" value={q} onChange={(e) => setQ(e.target.value)}
              placeholder="e.g. Users get 502 errors on checkout since this morning's release"
              className="w-full rounded-xl border border-border bg-surface py-3.5 pl-11 pr-4 text-base text-ink shadow-sm outline-none focus:border-accent" />
          </div>
          <button type="submit" disabled={!q.trim()}
            className="rounded-xl bg-accent px-6 py-3.5 text-base font-medium text-accent-ink transition hover:brightness-110 disabled:opacity-50">
            Get resolution
          </button>
        </form>
        <div className="mt-4 flex flex-wrap justify-center gap-2">
          <span className="w-full text-xs text-muted sm:w-auto sm:py-1">Try:</span>
          {Object.entries(SAMPLES).map(([label, text]) => (
            <button key={label} onClick={() => ask(text)}
              className="rounded-full border border-border bg-surface px-3 py-1 text-xs text-ink-2 hover:border-accent/50 hover:text-ink">
              {label}
            </button>
          ))}
        </div>
      </section>

      {err && <Alert kind="error">{err}</Alert>}
      {ready && !ready.llm.enabled && (
        <Alert>Running without an LLM key: the <b>ML answer selector</b> serves the best documented historical fix, with citations.
          Add <code className="font-mono">LLM_GATEWAY_API_KEY</code> (or <code className="font-mono">OPENROUTER_API_KEY</code>) to <code className="font-mono">.env</code> and restart the API for LLM answers.</Alert>
      )}
      {ready?.llm.circuit_open && <Alert kind="warning">The LLM provider failed repeatedly; answers use the ML fallback for a minute.</Alert>}

      <div className="mt-8 grid gap-8 lg:grid-cols-2">
        <div>
          <h2 className="mb-3 text-xs font-semibold uppercase tracking-wide text-muted">Support workflow</h2>
          <div className="grid gap-3">{SUPPORT.map((p) => <Tile key={p.href} {...p} />)}</div>
        </div>
        <div>
          <h2 className="mb-3 text-xs font-semibold uppercase tracking-wide text-muted">
            {user?.role === "admin" ? "Knowledge & administration" : "Knowledge"}</h2>
          <div className="grid gap-3">{second.map((p) => <Tile key={p.href} {...p} />)}</div>
        </div>
      </div>

      {ready && (
        <p className="mt-10 flex flex-wrap items-center justify-center gap-x-4 gap-y-1 text-xs text-muted">
          <span className="inline-flex items-center gap-1.5"><span className="h-2 w-2 rounded-full bg-[var(--good)]" /> API online</span>
          <span>{ready.incidents.toLocaleString()} incidents indexed</span>
          <span>{ready.embedding_model.split("/").pop()} · {ready.vector_backend}</span>
          <span>reranker {ready.reranker ? "on" : "off"}</span>
          <span>LLM: {ready.llm.enabled ? ready.llm.primary_model : "offline (ML fallback)"}</span>
          <a className="underline hover:text-ink" href="http://localhost:8000/docs" target="_blank" rel="noreferrer">API docs</a>
        </p>
      )}
    </>
  );
}
