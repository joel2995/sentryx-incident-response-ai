"use client";

import { RefreshCw, Server } from "lucide-react";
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
      h.llm.enabled ? `${h.llm.primary_model} → ${h.llm.fallback_models.join(" → ")}${h.llm.circuit_open ? " (circuit OPEN)" : ""}` : "offline: extractive answers"],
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
