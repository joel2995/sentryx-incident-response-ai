"use client";

import { Plus, Ticket as TicketIcon } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Card, Metric, PageHeader, PriorityBadge, Select, SlaTimer, Spinner, StatusPill } from "@/components/ui";
import { api, ENVIRONMENTS } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Ticket } from "@/lib/types";

const FILTERS: Record<string, string[] | null> = {
  Active: ["open", "in_progress", "escalated"], Resolved: ["resolved", "closed"], All: null,
};

export default function TicketsPage() {
  const router = useRouter();
  const { user } = useAuth();
  const [scope, setScope] = useState<"mine" | "queue" | "all">("mine");
  const [filter, setFilter] = useState("Active");
  const [rows, setRows] = useState<Ticket[] | null>(null);
  const [stats, setStats] = useState<{ open: number; sla_breached_open: number; resolved: number; mttr_hours: number | null; resolved_with_kb_fix: number } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [showNew, setShowNew] = useState(false);
  const [title, setTitle] = useState("");
  const [desc, setDesc] = useState("");
  const [env, setEnv] = useState("Production");
  const [creating, setCreating] = useState(false);

  const load = useCallback(() => {
    api<Ticket[]>("api/v1/tickets", { params: { scope } })
      .then((all) => setRows(FILTERS[filter] ? all.filter((t) => FILTERS[filter]!.includes(t.status)) : all))
      .catch((e) => setErr(e.message));
    api<typeof stats>("api/v1/tickets/stats").then(setStats).catch(() => {});
  }, [scope, filter]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (user?.role === "admin") setScope((sc) => (sc === "mine" ? "all" : sc)); }, [user]);

  async function create() {
    setCreating(true); setErr(null);
    try {
      const t = await api<Ticket>("api/v1/tickets", { body: { title, description: desc, environment: env } });
      router.push(`/tickets/${t.id}`);
    } catch (e) { setErr((e as Error).message); setCreating(false); }
  }

  return (
    <>
      <PageHeader title="Tickets" icon={<TicketIcon size={26} />}
        subtitle={<>Tickets enter at <b>L1</b> (P1 and security go straight to <b>L2</b>), are auto-triaged, duplicate-checked and get a suggested fix.
          If it doesn&apos;t work, <b>escalate one tier</b>: L1 → L2 (handoff packet + root-cause analysis) → L3 (problem record). Signed in as
          {" "}<b>{user?.username}</b>{user?.tier ? ` (${user.tier})` : ""}.</>} />
      {stats && (
        <div className="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Metric label="Open (all teams)" value={stats.open} />
          <Metric label="SLA breached (open)" value={stats.sla_breached_open} />
          <Metric label="Resolved" value={stats.resolved} sub={`${stats.resolved_with_kb_fix} with the KB fix`} />
          <Metric label="Mean time to resolve" value={stats.mttr_hours != null ? `${stats.mttr_hours.toFixed(1)} h` : "–"} />
        </div>
      )}
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="flex overflow-hidden rounded-lg border border-border">
          {(["mine", "queue", "all"] as const).map((s) => (
            <button key={s} onClick={() => setScope(s)} className={`px-3 py-1.5 text-sm ${scope === s ? "bg-accent text-white" : "bg-surface text-ink-2 hover:bg-surface-2"}`}>
              {s === "mine" ? "Assigned to me" : s === "queue" ? `${user?.tier ?? "L1"} queue` : "All tickets"}
            </button>
          ))}
        </div>
        <div className="flex overflow-hidden rounded-lg border border-border">
          {Object.keys(FILTERS).map((f) => (
            <button key={f} onClick={() => setFilter(f)} className={`px-3 py-1.5 text-sm ${filter === f ? "bg-surface-2 font-medium text-ink" : "bg-surface text-ink-2 hover:bg-surface-2"}`}>{f}</button>
          ))}
        </div>
        <div className="flex-1" />
        <Button onClick={() => setShowNew(!showNew)}><Plus size={15} /> New ticket</Button>
      </div>
      {showNew && (
        <Card className="mb-4" title="New ticket">
          <div className="space-y-3">
            <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Short title, e.g. Checkout API returning 502"
              className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-accent" />
            <textarea value={desc} onChange={(e) => setDesc(e.target.value)} rows={3} placeholder="What is happening, since when, who is affected, error messages…"
              className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-accent" />
            <div className="flex flex-wrap items-end gap-3">
              <div className="w-48"><Select label="Environment" value={env} onChange={setEnv} options={ENVIRONMENTS} /></div>
              <Button onClick={create} loading={creating} disabled={title.trim().length < 3}>Create & auto-triage</Button>
            </div>
          </div>
        </Card>
      )}
      {err && <Alert kind="error">{err}</Alert>}
      {!rows ? <Spinner /> : rows.length === 0 ? (
        <Alert>No tickets here yet. Create one above, or use <b>Create ticket</b> on a Resolve answer.</Alert>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-border bg-surface">
          <table className="w-full text-left text-sm">
            <thead className="bg-surface-2 text-xs text-ink-2">
              <tr>{["Ticket", "Title", "Priority", "Status", "Team / tier", "SLA", "Assignee"].map((h) => <th key={h} className="whitespace-nowrap px-3 py-2 font-medium">{h}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((t) => (
                <tr key={t.id} className="cursor-pointer border-t border-border hover:bg-surface-2/60" onClick={() => router.push(`/tickets/${t.id}`)}>
                  <td className="whitespace-nowrap px-3 py-2.5 font-mono text-xs"><Link href={`/tickets/${t.id}`} className="text-accent hover:underline">{t.number}</Link></td>
                  <td className="max-w-[320px] px-3 py-2.5 text-ink"><span className="line-clamp-1">{t.title}</span>
                    {t.duplicate_of && <span className="text-xs text-muted">possible duplicate of {t.duplicate_of}</span>}</td>
                  <td className="px-3 py-2.5"><PriorityBadge p={t.priority} /></td>
                  <td className="px-3 py-2.5"><StatusPill s={t.status} /></td>
                  <td className="px-3 py-2.5 text-xs text-ink-2">{t.assignment_group} · {t.support_tier}</td>
                  <td className="whitespace-nowrap px-3 py-2.5"><SlaTimer due={t.sla_due_at} done={["resolved", "closed"].includes(t.status)} /></td>
                  <td className="px-3 py-2.5 text-xs text-ink-2">{t.assignee}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
