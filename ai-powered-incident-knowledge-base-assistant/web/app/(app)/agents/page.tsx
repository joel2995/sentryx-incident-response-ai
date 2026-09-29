"use client";

import { Download, Workflow } from "lucide-react";
import { useEffect, useState } from "react";
import { Alert, Button, Card, DataTable, JsonView, PageHeader, Select, Tabs, Toggle } from "@/components/ui";
import { api, ENVIRONMENTS } from "@/lib/api";
import type { Workflow as WF } from "@/lib/types";

interface GraphInfo { engine: string; nodes: string[]; edges: { from: string; to: string; conditional: boolean; label: string | null }[]; mermaid: string }

const NODE_ROLE: Record<string, string> = {
  retrieve_evidence: "LangChain retriever → hybrid search", triage: "triage-agent", resolve: "knowledge-agent",
  validate: "validator-agent (LLM judge)", l1_decide: "l1-agent: resolve or hand off", rca: "rca-agent + L1→L2 handoff packet",
  l2_decide: "l2-agent: resolve or hand off", l3_problem_record: "l3-agent: ITIL problem record",
};

/** How LangGraph ran this workflow: visited nodes, conditional handoff edges, checkpoints, retrieved evidence. */
function GraphTab({ wf, graph }: { wf: WF; graph: GraphInfo | null }) {
  const o = wf.orchestrator;
  if (!graph || !o) return <Alert>Graph information unavailable.</Alert>;
  const visited = new Set(o.path);
  return (
    <div className="space-y-4 text-sm">
      <p className="text-ink-2">Orchestrator: <b className="text-ink">{o.engine}</b> · thread <span className="font-mono">{o.thread_id}</span> ·
        {" "}<b className="text-ink">{o.checkpoints}</b> state checkpoints saved (one per step, via the LangGraph checkpointer).
        LangGraph decides the control flow; each node does its work by messaging an agent over A2A.</p>
      <ol className="space-y-1.5">
        {graph.nodes.map((n) => (
          <li key={n} className={`flex items-center gap-3 rounded-lg border px-3 py-2 ${visited.has(n) ? "border-accent/60 bg-accent-soft" : "border-border opacity-60"}`}>
            <span className={`h-2.5 w-2.5 rounded-full ${visited.has(n) ? "bg-accent" : "bg-[var(--muted)]"}`} />
            <span className="font-mono text-xs text-ink">{n}</span>
            <span className="text-xs text-ink-2">{NODE_ROLE[n] ?? ""}</span>
            <span className="ml-auto text-xs text-muted">{visited.has(n) ? "ran" : "skipped"}</span>
          </li>
        ))}
      </ol>
      <div>
        <p className="mb-1 text-xs font-medium text-ink-2">Conditional edges (the handoff policy)</p>
        <ul className="ml-5 list-disc text-xs text-ink-2">
          {graph.edges.filter((e) => e.conditional).map((e) => <li key={e.from + e.to}><span className="font-mono">{e.from}</span> → <span className="font-mono">{e.to.replace("__end__", "END")}</span></li>)}
        </ul>
      </div>
      {wf.evidence && wf.evidence.length > 0 && (
        <div>
          <p className="mb-1 text-xs font-medium text-ink-2">Evidence retrieved by the LangChain retriever (node retrieve_evidence)</p>
          <DataTable rows={wf.evidence as unknown as Record<string, unknown>[]} />
        </div>
      )}
      <details className="rounded-lg border border-border p-3">
        <summary className="cursor-pointer text-xs font-medium text-ink-2">Mermaid source of the graph (paste into mermaid.live to draw it)</summary>
        <pre className="mt-2 overflow-auto font-mono text-[11px] text-ink">{graph.mermaid}</pre>
      </details>
    </div>
  );
}

const STAGE_TONE: Record<string, string> = { Triage: "bg-accent", L1: "bg-[var(--good)]", L2: "bg-[var(--warning)]", L3: "bg-[var(--serious)]" };

export default function AgentsPage() {
  const [text, setText] = useState("Users are reporting that the application freezes when updating records and then throws an error saying the request didn't complete.");
  const [env, setEnv] = useState("Production");
  const [failed, setFailed] = useState(true);
  const [wf, setWf] = useState<WF | null>(null);
  const [cards, setCards] = useState<unknown>(null);
  const [graph, setGraph] = useState<GraphInfo | null>(null);
  const [pick, setPick] = useState(1);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => { api<GraphInfo>("api/v1/agents/graph").then(setGraph).catch(() => {}); }, []);
  useEffect(() => {
    api("a2a/agents").then(setCards).catch(() => {});
    const q = new URLSearchParams(window.location.search).get("q"); // escalated from the Resolve page
    if (q) setText(q);
  }, []);

  async function run() {
    setLoading(true); setErr(null);
    try { setWf(await api<WF>("api/v1/agents/run", { body: { text, environment: env, l1_attempt_failed: failed } })); setPick(1); }
    catch (e) { setErr((e as Error).message); } finally { setLoading(false); }
  }

  function download() {
    if (!wf?.handoff_packet) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(wf.handoff_packet, null, 2)], { type: "application/json" }));
    const a = Object.assign(document.createElement("a"), { href: url, download: `handoff_${wf.session_id}.json` });
    a.click(); URL.revokeObjectURL(url);
  }

  return (
    <>
      <PageHeader title="Escalate: multi-agent workflow (L1 → L2 → L3)" icon={<Workflow size={26} />}
        subtitle={<>Orchestrated with <b>LangGraph</b> (state graph with conditional handoff edges). An <b>incident-commander</b> orchestrates specialist agents over an <b>A2A</b> (Agent-to-Agent, JSON-RPC <code className="font-mono">tasks/send</code>) bus:
          triage → knowledge (resolve) → validator → L1 decision → RCA → L2 decision → L3 problem record.</>} />
      <Card>
        <label className="mb-1 block text-xs font-medium text-ink-2" htmlFor="i">Incident</label>
        <textarea id="i" value={text} onChange={(e) => setText(e.target.value)} rows={3}
          className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-accent" />
        <div className="mt-3 grid items-end gap-3 sm:grid-cols-2">
          <Select label="Environment" value={env} onChange={setEnv} options={ENVIRONMENTS} />
          <Toggle checked={failed} onChange={setFailed} label="Simulate: L1 fix did not work" hint="Forces the L1 → L2 handoff path" />
        </div>
        <Button className="mt-4" onClick={run} loading={loading} disabled={!text.trim()}>Run workflow</Button>
      </Card>
      {err && <div className="mt-4"><Alert kind="error">{err}</Alert></div>}

      {wf && (
        <div className="mt-6 space-y-6">
          <Card title={<>Outcome: handled at <span className="text-accent">{wf.final_tier}</span></>}>
            <ol className="relative space-y-4 border-l border-border pl-6">
              {wf.timeline.map((s) => (
                <li key={s.stage} className="relative">
                  <span className={`absolute -left-[31px] top-1 h-3 w-3 rounded-full ring-4 ring-[var(--surface)] ${STAGE_TONE[s.stage] ?? "bg-accent"}`} />
                  <p className="text-sm font-semibold text-ink">{s.stage}</p>
                  <p className="text-sm text-ink-2">{s.summary}</p>
                </li>
              ))}
            </ol>
          </Card>

          <Card>
            <Tabs tabs={[
              { id: "packet", label: "Handoff packet", content: wf.handoff_packet ? (
                <div className="space-y-3"><JsonView data={wf.handoff_packet} />
                  <Button variant="secondary" onClick={download}><Download size={14} /> Download handoff packet (JSON)</Button></div>
              ) : <Alert>Resolved at L1 - no handoff needed.</Alert> },
              { id: "rca", label: "Root-cause analysis", content: !wf.rca ? <Alert>RCA runs when L1 hands off to L2.</Alert> : (
                <div className="space-y-4">
                  <p className="text-xs text-muted">Method: {wf.rca.method} · {wf.rca.n_similar} similar incidents</p>
                  {wf.rca.hypotheses?.map((h, i) => (
                    <div key={i} className="rounded-lg border border-border p-4">
                      <p className="text-sm font-semibold text-ink">{h.root_cause} <span className="font-normal text-ink-2">· confidence {Math.round((h.confidence ?? 0) * 100)}%</span></p>
                      <ul className="ml-5 mt-2 list-disc text-sm text-ink-2">{h.why_chain?.map((w) => <li key={w}>{w}</li>)}</ul>
                      {h.diagnostic_checks?.length ? <p className="mt-2 text-sm text-ink"><b>Checks:</b> {h.diagnostic_checks.join("; ")}</p> : null}
                    </div>
                  ))}
                  {wf.rca.problem_record && <><p className="text-sm font-semibold text-ink">Problem record draft</p><JsonView data={wf.rca.problem_record} /></>}
                </div>
              ) },
              { id: "trace", label: "A2A message trace", content: (
                <div className="space-y-3">
                  <DataTable rows={wf.a2a_trace.map(({ seq, from, to, skill, state, latency_ms, task_id }) => ({ seq, from, to, skill, state, latency_ms, task_id }))} />
                  <div className="max-w-xs"><Select label="Inspect message" value={String(pick)} onChange={(v) => setPick(+v)} options={wf.a2a_trace.map((m) => String(m.seq))} /></div>
                  <JsonView data={wf.a2a_trace.find((m) => m.seq === pick)} />
                </div>
              ) },
              { id: "graph", label: "LangGraph", content: <GraphTab wf={wf} graph={graph} /> },
              { id: "cards", label: "Agent cards", content: <JsonView data={cards} /> },
            ]} />
          </Card>
        </div>
      )}
    </>
  );
}
