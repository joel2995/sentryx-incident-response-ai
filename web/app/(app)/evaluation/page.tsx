"use client";

import { FlaskConical } from "lucide-react";
import { useEffect, useState } from "react";
import { HBarChart } from "@/components/charts";
import { AdminOnly, Alert, Card, DataTable, Expander, JsonView, Metric, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { api } from "@/lib/api";

type Row = Record<string, number>;
interface Eval {
  generated_at: string; n_in_scope: number; n_out_of_scope: number; embedding_model: string; reranker: string | null; llm_mode: string;
  retrieval_ablation: Record<string, Row>;
  per_query: Record<string, unknown>[];
  ood: { threshold_in_use: number; ood_refusal_rate: number; false_refusal_rate: number; sweep: Row[] };
  triage_unseen_queries: { category_accuracy: number; assignment_group_accuracy: number; n: number };
  model_holdout_metrics: unknown;
  generation?: Record<string, unknown>;
  fallback?: { selector: string; training?: Record<string, number>; training_heuristic?: number;
    ml?: { pattern_accuracy: number; n: number }; heuristic?: { pattern_accuracy: number; n: number } };
  rex_nlu?: { accuracy: number; n_test: number; n_train: number; intents: number; per_intent: Record<string, number>;
    errors: { text: string; gold: string; pred: string }[] };
  rex_conversations?: { n: number; resolution_rate: number; first_cause_accuracy: number; mean_steps_to_resolution: number | null;
    mean_questions: number; asked_any_question_rate: number; outcomes: Record<string, number> };
  scorecard?: { passed: number; total: number; all_passed: boolean;
    gates: { gate: string; value: number | null; target: string; passed: boolean | null }[] };
}

function EvaluationBody() {
  const [r, setR] = useState<Eval | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api<Eval>("api/v1/evaluation").then(setR).catch((e) => setErr(e.message)); }, []);
  if (err) return <><PageHeader title="Evaluation" icon={<FlaskConical size={26} />} /><Alert kind="warning">{err}</Alert></>;
  if (!r) return <Spinner />;

  const configs = Object.entries(r.retrieval_ablation);
  const [best, bm] = configs.reduce((a, b) => (b[1]["ndcg@10"] > a[1]["ndcg@10"] ? b : a));
  const cols = ["hit@1", "hit@3", "hit@5", "mrr@10", "ndcg@10", "precision@5", "category@1", "latency_p50_ms", "latency_p95_ms"];

  return (
    <>
      <PageHeader title="Evaluation" icon={<FlaskConical size={26} />}
        subtitle={`Generated ${r.generated_at} · ${r.n_in_scope} in-scope + ${r.n_out_of_scope} out-of-scope hand-written queries · ${r.embedding_model} · reranker ${r.reranker ?? "off"} · LLM mode ${r.llm_mode}`} />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Metric label={`Hit@1 (${best})`} value={bm["hit@1"].toFixed(3)} />
        <Metric label="MRR@10" value={bm["mrr@10"].toFixed(3)} />
        <Metric label="nDCG@10" value={bm["ndcg@10"].toFixed(3)} />
        <Metric label="Out-of-scope refused" value={`${Math.round(r.ood.ood_refusal_rate * 100)}%`} sub={`false refusals ${Math.round(r.ood.false_refusal_rate * 100)}%`} />
      </div>

      {r.scorecard && (
        <Card className="mt-6" title={`Scorecard: ${r.scorecard.passed}/${r.scorecard.total} quality gates passed`}
          action={<StatusBadge level={r.scorecard.all_passed ? "good" : "critical"}>{r.scorecard.all_passed ? "All gates pass" : "Gate failing"}</StatusBadge>}>
          <DataTable rows={r.scorecard.gates.map((g) => ({ gate: g.gate, value: g.value ?? "n/a", target: g.target,
            result: g.passed === null ? "n/a" : g.passed ? "PASS" : "FAIL" }))} />
          <p className="mt-2 text-xs text-muted">CI runs <code>python -m app.evaluation.run_eval --gate</code> and fails the build if any gate fails.</p>
        </Card>
      )}

      <h2 className="mb-3 mt-8 text-lg font-semibold text-ink">Retrieval ablation</h2>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="nDCG@10 by configuration"><HBarChart data={configs.map(([k, v]) => ({ label: k, value: v["ndcg@10"] }))} format={(v) => v.toFixed(3)} /></Card>
        <Card title="p95 latency by configuration"><HBarChart data={configs.map(([k, v]) => ({ label: k, value: v.latency_p95_ms }))} format={(v) => `${Math.round(v)} ms`} /></Card>
      </div>
      <div className="mt-4"><DataTable rows={configs.map(([config, v]) => ({ config, ...Object.fromEntries(cols.map((c) => [c, v[c]])) }))} /></div>

      <h2 className="mb-3 mt-8 text-lg font-semibold text-ink">Out-of-scope refusal: threshold sweep</h2>
      <p className="mb-3 text-sm text-ink-2">Threshold in use: <b>{r.ood.threshold_in_use}</b></p>
      <DataTable rows={r.ood.sweep} />

      <h2 className="mb-3 mt-8 text-lg font-semibold text-ink">Triage</h2>
      <p className="mb-3 text-sm text-ink">Unseen hand-written queries: category accuracy <b>{(r.triage_unseen_queries.category_accuracy * 100).toFixed(1)}%</b>,
        assignment-group accuracy <b>{(r.triage_unseen_queries.assignment_group_accuracy * 100).toFixed(1)}%</b> (n={r.triage_unseen_queries.n}).</p>
      <Expander title="Hold-out model metrics"><JsonView data={r.model_holdout_metrics} /></Expander>

      {r.generation && (
        <>
          <h2 className="mb-3 mt-8 text-lg font-semibold text-ink">Resolution quality</h2>
          <DataTable rows={Object.entries(r.generation).map(([metric, value]) => ({ metric: metric.replaceAll("_", " "), value: typeof value === "object" ? JSON.stringify(value) : value }))} />
        </>
      )}

      {(r.fallback || r.rex_nlu) && (
        <div className="mt-8 grid gap-6 lg:grid-cols-2">
          {r.fallback && (
            <Card title="ML fallback (no LLM available)">
              <p className="mb-3 text-sm text-ink-2">When every LLM is down, a trained answer selector ({r.fallback.selector}) picks which documented
                fix to serve. Share of unseen questions answered with a fix from the correct failure pattern:</p>
              <HBarChart data={[{ label: "ML answer selector", value: r.fallback.ml?.pattern_accuracy ?? 0 },
                { label: "Hand-written rule", value: r.fallback.heuristic?.pattern_accuracy ?? 0 }]} format={(v) => `${(v * 100).toFixed(1)}%`} />
              {r.fallback.training && <p className="mt-3 text-xs text-muted">Exact root cause, grouped 5-fold CV on the KB:
                {" "}{Object.entries(r.fallback.training).map(([k, v]) => `${k.replace("_", " ")} ${v}`).join(" · ")} vs rule {r.fallback.training_heuristic}</p>}
            </Card>
          )}
          {r.rex_nlu && (
            <Card title="Rex - the troubleshooting chat">
              {r.rex_conversations && (
                <div className="mb-4 grid grid-cols-2 gap-3">
                  <Metric label="Conversations resolved" value={`${Math.round(r.rex_conversations.resolution_rate * 100)}%`} sub={`${r.rex_conversations.n} simulated conversations`} />
                  <Metric label="First cause right" value={`${Math.round(r.rex_conversations.first_cause_accuracy * 100)}%`} sub={`${r.rex_conversations.mean_steps_to_resolution ?? "-"} steps to the fix on average`} />
                </div>
              )}
              <p className="mb-3 text-sm text-ink">Understanding: <b>{(r.rex_nlu.accuracy * 100).toFixed(1)}%</b> intent accuracy on {r.rex_nlu.n_test} held-out
                phrasings ({r.rex_nlu.intents} intents). Clarifying questions asked in {Math.round((r.rex_conversations?.asked_any_question_rate ?? 0) * 100)}% of conversations.</p>
              <HBarChart data={Object.entries(r.rex_nlu.per_intent).map(([label, value]) => ({ label: label.replace("_", " "), value }))}
                format={(v) => `${Math.round(v * 100)}%`} />
              {r.rex_nlu.errors.length > 0 && <div className="mt-3"><DataTable rows={r.rex_nlu.errors} /></div>}
            </Card>
          )}
        </div>
      )}

      <h2 className="mb-3 mt-8 text-lg font-semibold text-ink">Per-query results (Hybrid + rerank)</h2>
      <DataTable rows={r.per_query} />
    </>
  );
}

export default function EvaluationPage() {
  return <AdminOnly><EvaluationBody /></AdminOnly>;
}
