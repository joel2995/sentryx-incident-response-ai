"use client";

import { ScrollText } from "lucide-react";
import { useEffect, useState } from "react";
import { AdminOnly, Alert, PageHeader, Spinner } from "@/components/ui";
import { api } from "@/lib/api";

interface Row { id: number; ts: string; actor: string; role: string; action: string; target: string; detail: Record<string, unknown> }

function AuditBody() {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [q, setQ] = useState("");
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api<Row[]>("api/v1/admin/audit", { params: { limit: 500 } }).then(setRows).catch((e) => setErr(e.message)); }, []);
  if (err) return <Alert kind="error">{err}</Alert>;
  if (!rows) return <Spinner />;
  const term = q.toLowerCase();
  const shown = rows.filter((r) => !term || `${r.actor} ${r.action} ${r.target} ${JSON.stringify(r.detail)}`.toLowerCase().includes(term));
  return (
    <div className="space-y-4">
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter by user, action or target (e.g. kb_approved, l1.engineer, TCK-00001)"
        className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-accent" />
      <div className="overflow-x-auto rounded-xl border border-border bg-surface">
        <table className="w-full text-left text-sm">
          <thead className="bg-surface-2 text-xs text-ink-2">
            <tr>{["Time", "User", "Role", "Action", "Target", "Details"].map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}</tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <tr key={r.id} className="border-t border-border align-top">
                <td className="whitespace-nowrap px-3 py-2 text-xs text-ink-2">{new Date(r.ts).toLocaleString()}</td>
                <td className="px-3 py-2 font-mono text-xs text-ink">{r.actor}</td>
                <td className="px-3 py-2 text-xs text-ink-2">{r.role}</td>
                <td className="px-3 py-2 text-ink">{r.action.replaceAll("_", " ")}</td>
                <td className="px-3 py-2 font-mono text-xs text-ink">{r.target}</td>
                <td className="max-w-[360px] px-3 py-2 font-mono text-[11px] text-muted">{Object.keys(r.detail).length ? JSON.stringify(r.detail) : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-muted">{shown.length} of {rows.length} events. Sign-ins, failed sign-ins, ticket actions, KB approvals, re-index runs and user changes are recorded.</p>
    </div>
  );
}

export default function AuditPage() {
  return (
    <>
      <PageHeader title="Audit log" icon={<ScrollText size={26} />} subtitle="Who did what, when: accountability for every change to tickets, knowledge and users." />
      <AdminOnly><AuditBody /></AdminOnly>
    </>
  );
}
