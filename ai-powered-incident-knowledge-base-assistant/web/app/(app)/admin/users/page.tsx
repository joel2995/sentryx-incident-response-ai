"use client";

import { UserPlus, Users } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { AdminOnly, Alert, Button, Card, PageHeader, Select, Spinner, StatusBadge, useToast } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";

interface U { id: number; username: string; full_name: string; role: string; team: string; tier: string | null; active: number; last_login: string | null }

function UsersBody() {
  const { user: me } = useAuth();
  const [rows, setRows] = useState<U[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [f, setF] = useState({ username: "", full_name: "", team: "", role: "engineer", tier: "L1", password: "" });
  const [busy, setBusy] = useState(false);
  const { toast, toastNode } = useToast();
  const load = useCallback(() => { api<U[]>("api/v1/admin/users").then(setRows).catch((e) => setErr(e.message)); }, []);
  useEffect(() => { load(); }, [load]);

  async function create() {
    setBusy(true); setErr(null);
    try {
      await api("api/v1/admin/users", { body: { ...f, tier: f.role === "engineer" ? f.tier : null } });
      toast(`Created ${f.username}`); setF({ ...f, username: "", full_name: "", password: "" }); load();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  async function patch(u: U, body: Record<string, unknown>, msg: string) {
    try { await api(`api/v1/admin/users/${u.username}`, { method: "PATCH", body }); toast(msg); load(); } catch (e) { setErr((e as Error).message); }
  }

  const input = "w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-accent";
  return (
    <div className="space-y-6">
      {toastNode}
      <Card title="How roles work">
        <ul className="ml-5 list-disc space-y-1 text-sm text-ink-2">
          <li><b className="text-ink">Engineer</b>: IT-support staff, each in a support tier. <b className="text-ink">L1</b> = service desk (first response, KB fixes);
            <b className="text-ink"> L2</b> = technical specialists (diagnostics, RCA); <b className="text-ink">L3</b> = engineering experts (code/architecture fixes, problem records).
            Engineers search, triage, work tickets, escalate one tier up and <i>propose</i> knowledge articles.</li>
          <li><b className="text-ink">Admin</b>: knowledge-base owner. Approves, edits, rejects or writes articles, manages users, sees evaluation, feedback, audit and system health.</li>
        </ul>
      </Card>
      <Card title={<span className="flex items-center gap-2"><UserPlus size={16} /> Add user</span>}>
        <div className="grid gap-3 md:grid-cols-3">
          <input className={input} placeholder="username (e.g. l2.priya)" value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} />
          <input className={input} placeholder="Full name" value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} />
          <input className={input} placeholder="Team (e.g. DBA)" value={f.team} onChange={(e) => setF({ ...f, team: e.target.value })} />
          <Select label="Role" value={f.role} onChange={(v) => setF({ ...f, role: v })} options={["engineer", "admin"]} />
          {f.role === "engineer" ? <Select label="Support tier" value={f.tier} onChange={(v) => setF({ ...f, tier: v })} options={["L1", "L2", "L3"]} /> : <div />}
          <label className="block text-sm"><span className="mb-1 block text-xs font-medium text-ink-2">Initial password (min 8)</span>
            <input type="password" className={input} value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} autoComplete="new-password" /></label>
        </div>
        <Button className="mt-4" onClick={create} loading={busy} disabled={f.username.length < 3 || f.password.length < 8}>Create user</Button>
      </Card>
      {err && <Alert kind="error">{err}</Alert>}
      {!rows ? <Spinner /> : (
        <div className="overflow-x-auto rounded-xl border border-border bg-surface">
          <table className="w-full text-left text-sm">
            <thead className="bg-surface-2 text-xs text-ink-2">
              <tr>{["User", "Role", "Tier", "Team", "Status", "Last sign-in", ""].map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((u) => (
                <tr key={u.id} className="border-t border-border">
                  <td className="px-3 py-2.5"><p className="font-medium text-ink">{u.full_name || u.username}</p><p className="font-mono text-xs text-muted">{u.username}</p></td>
                  <td className="px-3 py-2.5 capitalize text-ink">{u.role}</td>
                  <td className="px-3 py-2.5">
                    {u.role === "engineer" ? (
                      <select value={u.tier ?? "L1"} onChange={(e) => patch(u, { tier: e.target.value }, `${u.username} moved to ${e.target.value}`)}
                        className="rounded-md border border-border bg-surface px-2 py-1 text-xs text-ink">{["L1", "L2", "L3"].map((t) => <option key={t}>{t}</option>)}</select>
                    ) : <span className="text-muted">–</span>}
                  </td>
                  <td className="px-3 py-2.5 text-xs text-ink-2">{u.team}</td>
                  <td className="px-3 py-2.5">{u.active ? <StatusBadge level="good">Active</StatusBadge> : <StatusBadge level="warning">Disabled</StatusBadge>}</td>
                  <td className="px-3 py-2.5 text-xs text-ink-2">{u.last_login ? new Date(u.last_login).toLocaleString() : "never"}</td>
                  <td className="px-3 py-2.5 text-right">
                    {u.username !== me?.username && (
                      <Button variant="ghost" onClick={() => patch(u, { active: !u.active }, `${u.username} ${u.active ? "disabled" : "enabled"}`)}>
                        {u.active ? "Disable" : "Enable"}
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export default function UsersPage() {
  return (
    <>
      <PageHeader title="Users & roles" icon={<Users size={26} />} subtitle="Role-based access: engineers (L1 / L2 / L3) and knowledge-base admins." />
      <AdminOnly><UsersBody /></AdminOnly>
    </>
  );
}
