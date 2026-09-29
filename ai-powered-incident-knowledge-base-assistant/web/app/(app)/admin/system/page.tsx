"use client";

import { RefreshCw, Server, Zap } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { AdminOnly, Alert, Button, Card, DataTable, JsonView, PageHeader, Spinner, StatusBadge, useToast } from "@/components/ui";
import { api } from "@/lib/api";

interface Sys {
  health: { incidents: number; embedding_model: string; vector_backend: string; reranker: boolean; models_loaded: boolean; startup_seconds: number;
    llm: { enabled: boolean; mode: string; primary_model: string; fallback_models: string[]; circuit_open: boolean } };
  index: Record<string, unknown>;
  reindex: { state: string; finished: string | null; error: string | null; trigger: string | null };
  config: Record<string, unknown>;
  model_metrics: Record<string, unknown>;
  guardrails?: { layers: string[]; counters: Record<string, number>; max_query_chars: number };
  observability?: {
    langsmith: { available: boolean; enabled: boolean; project: string | null; error: string | null; feedback_sent: number };
  };
}
interface Streaming {
  bus: { backend: string; connected?: boolean; bootstrap_servers?: string; published: Record<string, number>; errors: number;
    topic_sizes?: Record<string, number>; degraded_from?: string | null; delivered?: number };
  consumer_groups: Record<string, { lag_bytes: number; topics: number }>;
  alerts: { type: string; event_time: string; message?: string; category?: string }[];
  alert_counts: Record<string, number>;
  stream_events: number;
}

interface LlmCheck {
  enabled: boolean; working: number; chain_length: number; verdict: string; hint: string | null;
  models: { role: string; model: string; ok: boolean; latency_ms?: number; answered_by?: string; error?: string }[];
  end_to_end: { mode: string; model_used: string | null; fallback_level: number; latency_ms: number; grounded: boolean | null; summary: string };
}

function LlmCheckCard() {
  const [r, setR] = useState<LlmCheck | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const run = async () => {
    setBusy(true); setErr(null);
    try { setR(await api<LlmCheck>("api/v1/admin/llm/check", { method: "POST" })); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Card title="Is the LLM working?" action={<Button variant="secondary" loading={busy} onClick={run}><Zap size={14} /> Test LLM chain</Button>}>
      {!r && !err && <p className="text-sm text-ink-2">Calls every model of the fallback chain live with a tiny task, then asks one real question through the
        full pipeline and shows which level answered: 1-2 = an OpenRouter model, 3 = the ML fallback, 0 = cache. Takes up to ~40 s.</p>}
      {err && <Alert kind="error">{err}</Alert>}
      {r && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge level={r.working ? "good" : "warning"}>{r.working}/{r.chain_length} models answering</StatusBadge>
            <span className="text-sm text-ink">{r.verdict}</span>
          </div>
          {r.hint && <Alert kind="warning">{r.hint}</Alert>}
          <DataTable rows={r.models.map((m) => ({ role: m.role, model: m.model, result: m.ok ? "OK" : "FAIL", ms: m.latency_ms ?? "",
            detail: m.ok ? `answered by ${m.answered_by}` : (m.error ?? "").slice(0, 90) }))} />
          <div className="rounded-lg bg-surface-2 p-3 text-sm">
            <p className="font-medium text-ink">End-to-end answer: level {r.end_to_end.fallback_level} · {r.end_to_end.mode}
              {r.end_to_end.model_used ? ` · ${r.end_to_end.model_used}` : ""} · {Math.round(r.end_to_end.latency_ms)} ms
              {r.end_to_end.grounded ? " · grounded" : ""}</p>
            <p className="mt-1 text-xs text-ink-2">{r.end_to_end.summary}</p>
          </div>
        </div>
      )}
    </Card>
  );
}

function StreamingCard() {
  const [st, setSt] = useState<Streaming | null>(null);
  useEffect(() => {
    const load = () => api<Streaming>("api/v1/admin/streaming").then(setSt).catch(() => {});
    load();
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  }, []);
  if (!st) return <Card title="Event streaming"><Spinner /></Card>;
  const b = st.bus;
  const kafka = b.backend === "kafka";
  const topics = Object.entries(b.topic_sizes ?? b.published).map(([topic, events]) => ({ topic, events }));
  return (
    <Card title="Event streaming (Kafka producers & consumers)" action={
      <StatusBadge level={kafka ? (b.connected ? "good" : "warning") : "good"}>
        {kafka ? (b.connected ? `Kafka connected · ${b.bootstrap_servers}` : "Kafka not reachable") : b.degraded_from ? "Kafka down - local event log" : "Local event log"}
      </StatusBadge>}>
      <div className="grid gap-6 lg:grid-cols-3">
        <div>
          <p className="mb-2 text-xs font-medium text-ink-2">Topics (events)</p>
          {topics.length ? <DataTable rows={topics} /> : <p className="text-sm text-muted">No events yet.</p>}
        </div>
        <div>
          <p className="mb-2 text-xs font-medium text-ink-2">Consumer groups</p>
          {Object.keys(st.consumer_groups).length
            ? <DataTable rows={Object.entries(st.consumer_groups).map(([group, g]) => ({ group, lag_bytes: g.lag_bytes }))} />
            : <p className="text-sm text-muted">No consumer has run yet: <code>python -m app.streaming.consumers</code></p>}
          <p className="mt-3 text-xs text-muted">{st.stream_events.toLocaleString()} events in the warehouse sink</p>
        </div>
        <div>
          <p className="mb-2 text-xs font-medium text-ink-2">Alerts raised by consumers</p>
          {Object.keys(st.alert_counts).length
            ? <DataTable rows={Object.entries(st.alert_counts).map(([type, count]) => ({ type: type.replace("alert.", ""), count }))} />
            : <p className="text-sm text-muted">No alerts.</p>}
        </div>
      </div>
      {st.alerts.length > 0 && (
        <div className="mt-5">
          <p className="mb-2 text-xs font-medium text-ink-2">Latest alerts</p>
          <ul className="divide-y divide-border text-sm">
            {st.alerts.slice(0, 6).map((a, i) => (
              <li key={i} className="flex flex-wrap items-center gap-2 py-2">
                <StatusBadge level={a.type === "alert.sla_at_risk" ? "warning" : "critical"}>{a.type.replace("alert.", "").replaceAll("_", " ")}</StatusBadge>
                <span className="text-ink">{a.message}</span><span className="text-xs text-muted">{a.event_time?.slice(0, 16)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  );
}

function SystemBody() {
  const [s, setS] = useState<Sys | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { toast, toastNode } = useToast();
  const load = useCallback(() => { api<Sys>("api/v1/admin/system").then(setS).catch((e) => setErr(e.message)); }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (s?.reindex.state !== "running") return;
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [s?.reindex.state, load]);

  if (err) return <Alert kind="error">{err}</Alert>;
  if (!s) return <Spinner />;
  const h = s.health;
  const comp: [string, boolean, string][] = [
    ["Embedding model", true, h.embedding_model], ["Vector store", true, h.vector_backend],
    ["Cross-encoder reranker", h.reranker, h.reranker ? String(s.config.reranker_model) : "unavailable - fused ranking"],
    ["ML models", h.models_loaded, h.models_loaded ? "triage, resolution time, SLA risk" : "not trained"],
    ["LLM gateway (OpenRouter)", h.llm.enabled && !h.llm.circuit_open,
      h.llm.enabled ? `${h.llm.primary_model} → ${h.llm.fallback_models.join(" → ")}${h.llm.circuit_open ? " (circuit OPEN)" : ""}` : "offline: ML fallback answers"],
  ];
  return (
    <div className="space-y-6">
      {toastNode}
      <Card title="Components">
        <ul className="divide-y divide-border text-sm">
          {comp.map(([name, ok, detail]) => (
            <li key={name} className="flex flex-wrap items-center justify-between gap-3 py-2.5">
              <span className="text-ink">{name}</span>
              <span className="flex items-center gap-2 text-xs text-ink-2">{detail}<StatusBadge level={ok ? "good" : "warning"}>{ok ? "OK" : "Degraded"}</StatusBadge></span>
            </li>
          ))}
        </ul>
        <p className="mt-3 text-xs text-muted">{h.incidents.toLocaleString()} incidents indexed · engine start-up {h.startup_seconds}s</p>
      </Card>
      <Card title="Search index" action={
        <Button variant="secondary" loading={busy || s.reindex.state === "running"} onClick={async () => {
          setBusy(true); try { await api("api/v1/admin/reindex", { method: "POST" }); toast("Re-index started"); load(); } finally { setBusy(false); }
        }}><RefreshCw size={14} /> Re-index</Button>}>
        <DataTable rows={[Object.fromEntries(Object.entries(s.index).map(([k, v]) => [k, typeof v === "object" ? JSON.stringify(v) : v]))]} />
        <p className="mt-2 text-xs text-muted">Last job: {s.reindex.state}{s.reindex.finished ? ` at ${new Date(s.reindex.finished).toLocaleString()}` : ""}
          {s.reindex.trigger ? ` (${s.reindex.trigger})` : ""}{s.reindex.error ? ` - ${s.reindex.error}` : ""}</p>
      </Card>
      <LlmCheckCard />
      <StreamingCard />
      {s.observability && (
        <Card title="LangSmith tracing" action={<StatusBadge level={s.observability.langsmith.enabled ? "good" : "warning"}>
          {s.observability.langsmith.enabled ? "on" : "off"}</StatusBadge>}>
          {s.observability.langsmith.enabled
            ? <p className="text-sm text-ink-2">Every question is traced to project <b>{s.observability.langsmith.project}</b>: retrieval, triage, each LLM call
                (model, fallback level, tokens) and the LangGraph agent workflow. Inputs are masked by the guardrails before upload.
                {" "}{s.observability.langsmith.feedback_sent} user ratings sent as trace feedback.</p>
            : <p className="text-sm text-ink-2">Off{s.observability.langsmith.error ? ` (${s.observability.langsmith.error})` : ""}. Set <code>LANGSMITH_TRACING=true</code> and{" "}
                <code>LANGSMITH_API_KEY</code> in <code>.env</code> and restart the API to trace every answer in LangSmith.</p>}
        </Card>
      )}
      {s.guardrails && (
        <Card title="Guardrails">
          <div className="grid gap-6 lg:grid-cols-2">
            <ul className="space-y-1.5 text-sm text-ink-2">
              {s.guardrails.layers.map((l) => <li key={l} className="flex gap-2"><StatusBadge level="good">on</StatusBadge><span>{l}</span></li>)}
            </ul>
            <div>
              <p className="mb-2 text-xs text-muted">Triggers since the API started (max query length {s.guardrails.max_query_chars} characters)</p>
              {Object.keys(s.guardrails.counters).length
                ? <DataTable rows={Object.entries(s.guardrails.counters).sort().map(([event, count]) => ({ event: event.replaceAll("_", " "), count }))} />
                : <p className="text-sm text-muted">No guardrail activity yet.</p>}
            </div>
          </div>
        </Card>
      )}
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Configuration (no secrets)"><JsonView data={s.config} /></Card>
        <Card title="Model metrics (last training run)"><JsonView data={s.model_metrics} /></Card>
      </div>
    </div>
  );
}

export default function SystemPage() {
  return (
    <>
      <PageHeader title="System" icon={<Server size={26} />} subtitle="Component health, index status, configuration and model metrics." />
      <AdminOnly><SystemBody /></AdminOnly>
    </>
  );
}
