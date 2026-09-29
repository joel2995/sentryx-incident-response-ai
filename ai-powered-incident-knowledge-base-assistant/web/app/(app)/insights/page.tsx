"use client";

import { LineChart as LineIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { HBarChart, LineChart, VBarChart } from "@/components/charts";
import { Alert, Card, DataTable, Metric, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { api } from "@/lib/api";

interface Stats {
  incidents: number; patterns: number; root_causes: number;
  by_category: Record<string, number>; by_priority: Record<string, number>;
  sla_met_by_priority: Record<string, number>; median_resolution_hrs_by_priority: Record<string, number>;
  top_root_causes: Record<string, number>; by_month: Record<string, number>;
}
interface Cluster {
  pattern_id: string; title: string; count: number; expected_in_window: number; spike_ratio: number;
  cis: string[]; regions: string[]; major_incident_suspected: boolean;
}
interface Emerging { window_start: string; window_end: string; incidents_in_window: number; clusters: Cluster[] }
type Row = Record<string, string | number | boolean | null>;
interface WarehouseAnalytics {
  generated_at: string; sqlite_version: string; tickets: number; fact_indexes: number; seconds: number;
  optimisation: { base_table_ms: number; tuned_ms: number; speedup: number };
  cross_check: { max_abs_diff_hrs: number };
  ml: { selected: string; roc_auc: number; pr_auc: number; accuracy: number; baseline_accuracy: number; split: string; test_rows: number; task: string };
  tables: Record<string, Row[]>;
}

function WarehouseSection() {
  const [a, setA] = useState<WarehouseAnalytics | null>(null);
  const [missing, setMissing] = useState<string | null>(null);
  useEffect(() => { api<WarehouseAnalytics>("api/v1/insights/analytics").then(setA).catch((x) => setMissing(x.message)); }, []);
  if (missing) return <Alert>{missing}</Alert>;
  if (!a) return <Spinner label="Loading warehouse analytics..." />;
  const t = a.tables;
  const reassign = (t.reassignment_impact ?? []).map((r) => ({ label: String(r.reassignments), value: Number(r.median_resolution_hrs) }));
  const monthly = (t.monthly_trend ?? []).filter((r) => Number(r.tickets) > 50).map((r) => ({ label: String(r.month), value: Number(r.tickets) }));
  return (
    <>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Metric label="Real tickets analysed" value={a.tickets.toLocaleString()} sub={`SQLite ${a.sqlite_version} · ${a.seconds}s end to end`} />
        <Metric label="Query speed-up" value={`×${a.optimisation.speedup}`} sub={`covering indexes: ${a.optimisation.base_table_ms} → ${a.optimisation.tuned_ms} ms`} />
        <Metric label="Long-running ticket model" value={`AUC ${a.ml.roc_auc.toFixed(3)}`} sub={`scikit-learn ${a.ml.selected.replace("_", " ")}`} />
        <Metric label="SQL vs pandas check" value={`${a.cross_check.max_abs_diff_hrs} h`} sub="max difference in medians" />
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card title="Ticket volume per month (real ServiceNow data)"><LineChart data={monthly} /></Card>
        <Card title="Median resolution hours by number of reassignments">
          <VBarChart data={reassign} format={(v) => `${v.toFixed(0)} h`} height={200} />
          <p className="mt-3 text-xs text-ink-2">Every hand-off between teams adds waiting time - the case for routing tickets right the first time (triage).</p>
        </Card>
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card title="SLA and resolution by priority (window-function medians)"><DataTable rows={t.priority_sla ?? []} /></Card>
        <Card title="Hot-spot configuration items (RANK() over category)">
          <DataTable rows={(t.ci_hotspots ?? []).slice(0, 8)} columns={["ci_cat", "ci_subcat", "tickets", "mean_resolution_hrs", "rank_in_category"]} />
        </Card>
      </div>
      {t.stream_event_types && (
        <Card className="mt-6" title="Live event stream (Kafka warehouse sink)">
          <div className="grid gap-6 lg:grid-cols-2">
            <DataTable rows={t.stream_event_types} />
            {t.stream_alerts_by_category?.length ? <DataTable rows={t.stream_alerts_by_category.slice(0, 8)} /> : <p className="text-sm text-muted">No alerts yet.</p>}
          </div>
        </Card>
      )}
      <p className="mt-3 text-xs text-muted">{a.ml.task} · {a.ml.split} · {a.ml.test_rows.toLocaleString()} test rows · accuracy {a.ml.accuracy} (always-negative
        baseline {a.ml.baseline_accuracy}) · generated {new Date(a.generated_at).toLocaleString()}</p>
    </>
  );
}

export default function InsightsPage() {
  const [s, setS] = useState<Stats | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [win, setWin] = useState(24 * 14);
  const [size, setSize] = useState(3);
  const [sim, setSim] = useState(0.8);
  const [e, setE] = useState<Emerging | null>(null);

  useEffect(() => { api<Stats>("api/v1/stats").then(setS).catch((x) => setErr(x.message)); }, []);
  useEffect(() => {
    const t = setTimeout(() => {
      api<Emerging>("api/v1/insights/emerging", { params: { window_hours: win, min_size: size, similarity: sim } }).then(setE).catch(() => {});
    }, 250);
    return () => clearTimeout(t);
  }, [win, size, sim]);

  if (err) return <Alert kind="error">{err}</Alert>;
  if (!s) return <Spinner />;
  const total = Object.values(s.by_priority).reduce((a, b) => a + b, 0);
  const slaOverall = Object.entries(s.by_priority).reduce((a, [p, n]) => a + s.sla_met_by_priority[p] * n, 0) / total;
  const cat = Object.entries(s.by_category).sort((a, b) => b[1] - a[1]).map(([label, value]) => ({ label, value }));
  const pri = Object.keys(s.sla_met_by_priority).sort();

  return (
    <>
      <PageHeader title="Knowledge-base insights" icon={<LineIcon size={26} />} />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Metric label="Incidents" value={s.incidents.toLocaleString()} />
        <Metric label="Failure patterns" value={s.patterns} />
        <Metric label="Distinct root causes" value={s.root_causes} />
        <Metric label="SLA met overall" value={`${Math.round(slaOverall * 100)}%`} />
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card title="Incidents by category"><HBarChart data={cat} unit=" incidents" /></Card>
        <Card title="SLA met by priority">
          <VBarChart data={pri.map((p) => ({ label: p, value: Math.round(s.sla_met_by_priority[p] * 100) }))} format={(v) => `${Math.round(v)}%`} yMax={100} />
          <p className="mt-3 text-xs text-ink-2">P1/P2 miss SLA most often, the same pattern seen in the real ServiceNow event log used for calibration.</p>
        </Card>
      </div>
      <Card className="mt-6" title="Monthly incident volume">
        <LineChart data={Object.entries(s.by_month).map(([label, value]) => ({ label, value }))} />
      </Card>
      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card title="Median resolution time (hours) by priority">
          <VBarChart data={pri.map((p) => ({ label: p, value: s.median_resolution_hrs_by_priority[p] }))} format={(v) => `${v.toFixed(0)} h`} height={180} />
        </Card>
        <Card title="Most frequent root causes">
          <DataTable rows={Object.entries(s.top_root_causes).slice(0, 8).map(([root_cause, incidents]) => ({ root_cause, incidents }))} />
        </Card>
      </div>

      <h2 className="mb-1 mt-10 text-lg font-semibold text-ink">Emerging / major-incident detection</h2>
      <p className="mb-4 text-sm text-ink-2">Clusters of near-identical incidents in a recent window, compared with the pattern&apos;s baseline rate. The window is anchored to the knowledge base&apos;s latest incident.</p>
      <Card>
        <div className="grid gap-4 sm:grid-cols-3">
          {[["Window (hours)", win, setWin, 24, 720, 24], ["Min cluster size", size, setSize, 2, 8, 1], ["Similarity", sim, setSim, 0.7, 0.95, 0.01]].map(([label, val, set, min, max, step]) => (
            <label key={label as string} className="block text-sm">
              <span className="mb-1 flex justify-between text-xs font-medium text-ink-2"><span>{label as string}</span><span className="tabular-nums text-ink">{String(val)}</span></span>
              <input type="range" min={min as number} max={max as number} step={step as number} value={val as number}
                onChange={(ev) => (set as (v: number) => void)(+ev.target.value)} className="w-full accent-[var(--accent)]" />
            </label>
          ))}
        </div>
        {e && (
          <div className="mt-4 space-y-3">
            <p className="text-xs text-muted">{e.incidents_in_window} incidents between {e.window_start.slice(0, 16)} and {e.window_end.slice(0, 16)}</p>
            {!e.clusters.length && <Alert>No clusters in this window.</Alert>}
            {e.clusters.map((c) => (
              <div key={c.pattern_id + c.count} className="flex flex-wrap items-center gap-2 rounded-lg border border-border p-3 text-sm text-ink">
                <StatusBadge level={c.major_incident_suspected ? "critical" : "warning"}>{c.major_incident_suspected ? "Possible major incident" : "Cluster"}</StatusBadge>
                <b>{c.title}</b><span className="text-ink-2">({c.pattern_id}) · {c.count} tickets vs {c.expected_in_window} expected (×{c.spike_ratio}) · CIs {c.cis.join(", ")} · regions {c.regions.join(", ")}</span>
              </div>
            ))}
          </div>
        )}
      </Card>

      <h2 className="mb-1 mt-10 text-lg font-semibold text-ink">Real-ticket analytics (SQL warehouse)</h2>
      <p className="mb-4 text-sm text-ink-2">Optimised SQL (CTEs, window functions, covering indexes) and a scikit-learn model over all 46,606 real ServiceNow tickets, plus metrics from the live event stream. Produced by <code>pipelines/analytics.py</code>.</p>
      <WarehouseSection />
    </>
  );
}
