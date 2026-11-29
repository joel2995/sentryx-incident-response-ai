"use client";

import { MessagesSquare } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { AdminOnly, Alert, Button, Card, DataTable, Expander, JsonView, Metric, PageHeader, Select, Spinner } from "@/components/ui";
import { api } from "@/lib/api";

interface Summary {
  stats: {
    queries: { n: number; conf: number | null };
    feedback: { n: number; up: number | null; down: number | null; fy: number | null; fp: number | null; fn: number | null };
    llm_usage: Record<string, unknown>[];
  };
  recent: Record<string, unknown>[];
  knowledge_gaps: { query: string; conf: number; n: number; last_seen: string; negative: number }[];
  drafts: { id: number; status: string; draft: Record<string, unknown> }[];
}

function FeedbackBody() {
  const [d, setD] = useState<Summary | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [pick, setPick] = useState("");
  const [draft, setDraft] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(() => api<Summary>("api/v1/feedback/summary").then((x) => {
    setD(x); setPick((p) => p || x.knowledge_gaps[0]?.query || "");
  }).catch((e) => setErr(e.message)), []);
  useEffect(() => { load(); }, [load]);

  async function makeDraft() {
    setLoading(true);
    try { setDraft(await api("api/v1/knowledge-gaps/draft", { method: "POST", params: { query: pick } })); await load(); }
    catch (e) { setErr((e as Error).message); } finally { setLoading(false); }
  }

  if (err) return <Alert kind="error">{err}</Alert>;
  if (!d) return <Spinner />;
  const { queries: q, feedback: f } = d.stats;

  return (
    <>
      <PageHeader title="Feedback & continuous improvement" icon={<MessagesSquare size={26} />}
        subtitle="Up/down and correct-incident votes boost or demote incidents in ranking. 'Did the fix work?' outcomes adjust the fix-accuracy score of that root cause. Low-confidence and down-voted queries surface as knowledge gaps that can be drafted into new KB articles." />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Metric label="Queries logged" value={q.n ?? 0} />
        <Metric label="Avg confidence" value={(q.conf ?? 0).toFixed(2)} />
        <Metric label="Feedback events" value={f.n ?? 0} sub={`${f.up ?? 0} up · ${f.down ?? 0} down`} />
        <Metric label="Fix worked" value={`${f.fy ?? 0} yes`} sub={`${f.fp ?? 0} partly · ${f.fn ?? 0} no`} />
      </div>

      {d.stats.llm_usage.length > 0 && <Card className="mt-6" title="Answer sources (resolve)"><DataTable rows={d.stats.llm_usage} /></Card>}

      <Card className="mt-6" title="Knowledge gaps">
        {!d.knowledge_gaps.length ? <Alert>No gaps yet: queries with confidence below 0.5 or negative feedback appear here.</Alert> : (
          <div className="space-y-4">
            <DataTable rows={d.knowledge_gaps as unknown as Record<string, unknown>[]} />
            <div className="flex flex-wrap items-end gap-3">
              <div className="min-w-[260px] flex-1"><Select label="Draft a KB article for" value={pick} onChange={setPick} options={d.knowledge_gaps.map((g) => g.query)} /></div>
              <Button onClick={makeDraft} loading={loading} disabled={!pick}>Draft article (human review required)</Button>
            </div>
            {draft !== null && <JsonView data={draft} />}
          </div>
        )}
      </Card>

      {d.drafts.length > 0 && (
        <div className="mt-6 space-y-2">
          <h2 className="text-sm font-semibold text-ink">Drafted articles (pending review)</h2>
          {d.drafts.map((x) => <Expander key={x.id} title={`#${x.id} ${String(x.draft.title ?? "")} · ${x.status}`}><JsonView data={x.draft} /></Expander>)}
        </div>
      )}

      <Card className="mt-6" title="Recent feedback"><DataTable rows={d.recent} /></Card>
    </>
  );
}

export default function FeedbackPage() {
  return <AdminOnly><FeedbackBody /></AdminOnly>;
}
