"use client";

import { Route } from "lucide-react";
import { useState } from "react";
import { Alert, Button, Card, Chip, Meter, Metric, PageHeader, Select, StatusBadge } from "@/components/ui";
import { api, ENVIRONMENTS, REGIONS } from "@/lib/api";
import type { Triage } from "@/lib/types";

export default function TriagePage() {
  const [text, setText] = useState("Live broadcast stream stopped for all viewers, endless buffering on the player right now");
  const [env, setEnv] = useState("Production");
  const [region, setRegion] = useState(REGIONS[0]);
  const [channel, setChannel] = useState("Monitoring Alert");
  const [t, setT] = useState<Triage | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function run() {
    setLoading(true); setErr(null);
    try { setT(await api<Triage>("api/v1/triage", { body: { text, environment: env, region, contact_type: channel } })); }
    catch (e) { setErr((e as Error).message); } finally { setLoading(false); }
  }

  return (
    <>
      <PageHeader title="Triage a new ticket" icon={<Route size={26} />}
        subtitle="Category and assignment group come from a text classifier blended with nearest-neighbour votes. Priority follows the ITIL impact × urgency matrix. SLA-breach risk and resolution time use only information available when the ticket is opened (no leakage)." />
      <Card>
        <label className="mb-1 block text-xs font-medium text-ink-2" htmlFor="t">Ticket text</label>
        <textarea id="t" value={text} onChange={(e) => setText(e.target.value)} rows={3}
          className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-accent" />
        <div className="mt-3 grid gap-3 sm:grid-cols-3">
          <Select label="Environment" value={env} onChange={setEnv} options={ENVIRONMENTS} />
          <Select label="Region" value={region} onChange={setRegion} options={REGIONS} />
          <Select label="Channel" value={channel} onChange={setChannel} options={["Monitoring Alert", "Self-service Portal", "Phone", "Email", "Chat"]} />
        </div>
        <Button className="mt-4" onClick={run} loading={loading} disabled={!text.trim()}>Triage</Button>
      </Card>
      {err && <div className="mt-4"><Alert kind="error">{err}</Alert></div>}
      {t && (
        <div className="mt-6 space-y-4">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Metric label="Category" value={t.category} sub={`${Math.round(t.category_confidence * 100)}% confidence`} />
            <Metric label="Priority" value={t.priority} sub={`impact ${t.impact} · urgency ${t.urgency}`} />
            <Metric label="Route to" value={t.support_tier} sub={t.assignment_group} />
            <Metric label="ETA (p50)" value={`${t.eta_hours.p50} h`} sub={`p90 ${t.eta_hours.p90} h · SLA ${t.sla_target_hrs} h`} />
          </div>
          <Card>
            <div className="space-y-4">
              <Meter value={t.sla_breach_risk} label="SLA-breach risk" />
              <div className="flex flex-wrap items-center gap-2 text-sm text-ink-2">
                {t.escalate ? <StatusBadge level="serious">Escalate</StatusBadge> : <StatusBadge level="good">Standard handling</StatusBadge>}
                {t.escalation_reasons.join(" · ")}
              </div>
              <p className="text-sm text-ink"><b>Category candidates:</b> {t.category_top3.map(([k, v]) => `${k} (${Math.round(v * 100)}%)`).join(", ")}</p>
              <div className="flex flex-wrap items-center gap-1 text-sm text-ink"><b className="mr-1">Nearest historical incidents:</b>{t.similar_incidents.map((i) => <Chip key={i}>{i}</Chip>)}</div>
              <p className="text-xs text-muted">Method: {t.method}</p>
            </div>
          </Card>
        </div>
      )}
    </>
  );
}
