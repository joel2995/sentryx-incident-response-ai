"use client";

import { AlertOctagon, ArrowRight, Gauge } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { AdminOnly, Alert, Card, Metric, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { api } from "@/lib/api";

interface Overview {
  kb: { incidents: number; learned: number; patterns: number; built_at: string };
  usage: { queries: number; avg_confidence: number; in_scope_rate: number | null; avg_latency_ms: number };
  quality: { fix_success_rate: number | null; outcomes: number; thumbs_up: number; thumbs_down: number; llm_fallback_rate: number | null };
  tickets: { open: number; sla_breached_open: number; resolved: number; mttr_hours: number | null; resolved_with_kb_fix: number; by_status: Record<string, number> };
  pending_kb_candidates: number;
  knowledge_gaps: number;
  major_incident_alerts: { pattern_id: string; title: string; count: number; spike_ratio: number; regions: string[] }[];
  llm: { enabled: boolean; primary_model: string; circuit_open: boolean };
  reindex: { state: string; finished: string | null };
  recent_activity: { id: number; ts: string; actor: string; action: string; target: string }[];
}

const pct = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v * 100)}%`);

function OverviewBody() {
  const [o, setO] = useState<Overview | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api<Overview>("api/v1/admin/overview").then(setO).catch((e) => setErr(e.message)); }, []);
  if (err) return <Alert kind="error">{err}</Alert>;
  if (!o) return <Spinner />;
  return (
    <div className="space-y-6">
      {o.major_incident_alerts.map((a) => (
        <div key={a.pattern_id} className="flex items-start gap-3 rounded-xl border border-[var(--critical)]/60 bg-[var(--critical)]/10 p-4 text-sm text-ink">
          <AlertOctagon size={18} className="mt-0.5 shrink-0 text-[var(--critical)]" />
          <div><b>Possible major incident:</b> {a.count} similar &quot;{a.title}&quot; incidents in the last 7 days ({a.spike_ratio}× baseline) across {a.regions.join(", ")}.
            <Link href="/insights" className="ml-1 underline">Investigate</Link></div>
        </div>
      ))}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Metric label="Knowledge base" value={o.kb.incidents.toLocaleString()} sub={`${o.kb.learned} learned · ${o.kb.patterns} patterns`} />
        <Metric label="Questions answered" value={o.usage.queries} sub={`in-scope ${pct(o.usage.in_scope_rate)} · avg conf ${o.usage.avg_confidence.toFixed(2)}`} />
        <Metric label="Fix success rate" value={pct(o.quality.fix_success_rate)} sub={`${o.quality.outcomes} reported outcomes`} />
        <Metric label="LLM fallback rate" value={pct(o.quality.llm_fallback_rate)} sub={o.llm.enabled ? o.llm.primary_model : "LLM offline (ML fallback)"} />
        <Metric label="Open tickets" value={o.tickets.open} sub={`${o.tickets.sla_breached_open} past SLA`} />
        <Metric label="Resolved tickets" value={o.tickets.resolved} sub={`${o.tickets.resolved_with_kb_fix} fixed by the KB answer`} />
        <Metric label="Mean time to resolve" value={o.tickets.mttr_hours != null ? `${o.tickets.mttr_hours.toFixed(1)} h` : "–"} />
        <Metric label="Feedback" value={`${o.quality.thumbs_up} / ${o.quality.thumbs_down}`} sub="helpful / not relevant" />
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Needs your attention">
          <ul className="divide-y divide-border text-sm">
            {[{ href: "/admin/knowledge", n: o.pending_kb_candidates, label: "Knowledge articles awaiting approval" },
              { href: "/admin/knowledge", n: o.knowledge_gaps, label: "Knowledge gaps (weak or down-voted answers)" },
              { href: "/tickets", n: o.tickets.sla_breached_open, label: "Open tickets past their SLA" }].map((x) => (
              <li key={x.label}>
                <Link href={x.href} className="flex items-center justify-between gap-3 py-3 hover:text-accent">
                  <span className="flex items-center gap-3"><span className="w-8 text-right text-lg font-semibold tabular-nums text-ink">{x.n}</span>
                    <span className="text-ink-2">{x.label}</span></span>
                  <ArrowRight size={15} className="text-muted" />
                </Link>
              </li>
            ))}
          </ul>
          <div className="mt-3 flex flex-wrap gap-2 border-t border-border pt-3 text-xs">
            {o.llm.circuit_open ? <StatusBadge level="critical">LLM circuit open</StatusBadge> : <StatusBadge level="good">LLM gateway healthy</StatusBadge>}
            <StatusBadge level={o.reindex.state === "failed" ? "critical" : "good"}>Index {o.reindex.state === "idle" ? "up to date" : o.reindex.state}</StatusBadge>
          </div>
        </Card>
        <Card title="Recent activity" action={<Link href="/admin/audit" className="text-xs text-accent hover:underline">Full audit log</Link>}>
          <ul className="space-y-2.5 text-sm">
            {o.recent_activity.map((a) => (
              <li key={a.id} className="flex justify-between gap-3">
                <span className="min-w-0 truncate text-ink"><b>{a.actor}</b> <span className="text-ink-2">{a.action.replaceAll("_", " ")}</span> {a.target}</span>
                <span className="shrink-0 text-xs text-muted">{new Date(a.ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
              </li>
            ))}
            {!o.recent_activity.length && <li className="text-muted">No activity yet.</li>}
          </ul>
        </Card>
      </div>
    </div>
  );
}

export default function AdminPage() {
  return (
    <>
      <PageHeader title="Admin overview" icon={<Gauge size={26} />}
        subtitle="Knowledge-base health, answer quality, the support queue and pending review work." />
      <AdminOnly><OverviewBody /></AdminOnly>
    </>
  );
}
