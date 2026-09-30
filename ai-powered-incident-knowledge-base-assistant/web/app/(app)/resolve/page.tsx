"use client";

import { ArrowUpRight, BookPlus, Bot, Check, Copy, Search, SlidersHorizontal, ThumbsDown, ThumbsUp, TicketPlus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Alert, Button, Card, Chip, Expander, Meter, MultiSelect, PageHeader, Select, StatusBadge, Toggle, useToast } from "@/components/ui";
import { openRex } from "@/components/Rex";
import { api, CATEGORIES, ENVIRONMENTS, PRIORITIES, REGIONS } from "@/lib/api";
import { SAMPLES } from "@/lib/samples";
import type { IncidentHit, ResolveResponse } from "@/lib/types";

const MODE_LABEL = (m: ResolveResponse["llm_meta"]) => ({
  llm: `LLM · ${m.model_used} · fallback level ${m.fallback_level}`,
  cache: `Cache · ${m.model_used}`,
  extractive: "ML fallback · level 3 (no LLM available)",
  skipped: "Not generated (out of scope)",
}[m.mode]);

export default function ResolvePage() {
  const [query, setQuery] = useState("");
  const [cat, setCat] = useState<string[]>([]);
  const [pri, setPri] = useState<string[]>([]);
  const [env, setEnv] = useState<string[]>([]);
  const [reg, setReg] = useState<string[]>([]);
  const [sla, setSla] = useState("Any");
  const [topK, setTopK] = useState(5);
  const [rerank, setRerank] = useState(true);
  const [autoFilters, setAutoFilters] = useState(true);
  const [useFeedback, setUseFeedback] = useState(true);
  const [judge, setJudge] = useState(false);
  const [showFilters, setShowFilters] = useState(false);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [r, setR] = useState<ResolveResponse | null>(null);
  const [sent, setSent] = useState<Set<string>>(new Set());
  const [outcome, setOutcome] = useState<"yes" | "partly" | "no">("yes");
  const [comment, setComment] = useState("");
  const { toast, toastNode } = useToast();
  const router = useRouter();
  const [creating, setCreating] = useState(false);

  async function createTicket() {
    if (!r) return;
    setCreating(true);
    try {
      const t = await api<{ id: number; number: string }>("api/v1/tickets", {
        body: { title: r.query.length > 120 ? r.query.slice(0, 117) + "..." : r.query, description: r.query,
          resolution: r.resolution, similar_incidents: r.results.map((h) => h.incident_id) } });
      router.push(`/tickets/${t.id}`);
    } catch (e) { toast((e as Error).message); setCreating(false); }
  }

  function copyMarkdown() {
    if (!r?.resolution) return;
    const res = r.resolution;
    const md = [`## Resolution: ${r.query}`, "", res.summary, "", ...res.steps.map((s, i) => `${i + 1}. ${s.action} (${s.citations.join(", ")})`),
      res.workaround ? `\n**Workaround:** ${res.workaround}` : "",
      res.likely_root_causes.length
        ? `\n**Likely root causes:** ${res.likely_root_causes.map((c) => `${c.root_cause} (${Math.round(c.share_of_similar * 100)}%)`).join("; ")}` : "",
      `\n_Similar incidents: ${r.results.map((h) => h.incident_id).join(", ")} · fix accuracy ${r.fix_accuracy?.score ?? "-"}_`].join("\n");
    navigator.clipboard.writeText(md).then(() => toast("Copied - paste it into the ticket or chat"), () => toast("Copy failed"));
  }

  // Home page search submits here as /resolve?q=...
  useEffect(() => {
    const q = new URLSearchParams(window.location.search).get("q");
    if (q) { setQuery(q); run(q); }
  }, []);

  async function run(q: string = query) {
    if (!q.trim()) return;
    const filters: Record<string, unknown> = {};
    if (cat.length) filters.category = cat;
    if (pri.length) filters.priority = pri;
    if (env.length) filters.environment = env;
    if (reg.length) filters.region = reg;
    if (sla !== "Any") filters.made_sla = sla === "Met";
    setLoading(true); setErr(null);
    try {
      setR(await api<ResolveResponse>("api/v1/resolve", {
        body: { query: q, filters, top_k: topK, validate_with_llm: judge,
          options: { use_rerank: rerank, auto_filters: autoFilters, use_feedback: useFeedback } },
      }));
      setSent(new Set());
    } catch (e) { setErr((e as Error).message); } finally { setLoading(false); }
  }

  async function feedback(h: IncidentHit, kind: "up" | "down" | "correct") {
    if (!r) return;
    const body = kind === "correct" ? { correct_incident_id: h.incident_id } : { rating: kind };
    try {
      await api("api/v1/feedback", { body: { query: r.query, query_log_id: r.query_log_id, incident_id: h.incident_id, ...body } });
      setSent(new Set(sent).add(`${h.incident_id}-${kind}`));
      toast("Feedback recorded - it will influence future rankings.");
    } catch (e) { toast((e as Error).message); }
  }

  async function submitOutcome() {
    if (!r?.results.length) return;
    await api("api/v1/feedback", { body: { query: r.query, query_log_id: r.query_log_id, incident_id: r.results[0].incident_id,
      fix_worked: outcome, comment: comment || null } });
    toast("Thanks - fix outcomes update the fix-accuracy score for this root cause.");
    setComment("");
  }

  const nFilters = cat.length + pri.length + env.length + reg.length + (sla !== "Any" ? 1 : 0);

  return (
    <>
      {toastNode}
      <PageHeader title="Resolve an incident" icon={<Search size={26} />}
        subtitle="Hybrid search (BM25 + dense vectors → RRF → cross-encoder rerank) over 1,000 historical incidents, then a grounded, cited resolution." />

      <Card>
        <p className="mb-2 text-xs font-medium text-ink-2">Try a sample question from the project brief</p>
        <div className="mb-4 grid grid-cols-2 gap-2 lg:grid-cols-4">
          {Object.entries(SAMPLES).map(([label, text]) => (
            <Button key={label} variant="secondary" onClick={() => setQuery(text)}>{label}</Button>
          ))}
        </div>
        <label className="mb-1 block text-xs font-medium text-ink-2" htmlFor="q">Describe the incident</label>
        <textarea id="q" value={query} onChange={(e) => setQuery(e.target.value)} rows={3}
          onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) run(); }}
          placeholder="e.g. Checkout API returns 502 errors intermittently since the release"
          className="w-full resize-y rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-accent" />
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button onClick={() => run()} loading={loading} disabled={!query.trim()}>Find resolution</Button>
          <Button variant="ghost" onClick={() => setShowFilters(!showFilters)}>
            <SlidersHorizontal size={15} /> Filters & options{nFilters ? ` (${nFilters})` : ""}
          </Button>
          <span className="text-xs text-muted">Ctrl + Enter to search</span>
        </div>
        {showFilters && (
          <div className="mt-4 grid gap-4 border-t border-border pt-4 md:grid-cols-2">
            <div className="grid grid-cols-2 gap-3">
              <MultiSelect label="Category" options={CATEGORIES} value={cat} onChange={setCat} />
              <MultiSelect label="Priority" options={PRIORITIES} value={pri} onChange={setPri} />
              <MultiSelect label="Environment" options={ENVIRONMENTS} value={env} onChange={setEnv} />
              <MultiSelect label="Region" options={REGIONS} value={reg} onChange={setReg} />
              <Select label="SLA outcome" value={sla} onChange={setSla} options={["Any", "Met", "Missed"]} />
              <label className="block text-sm">
                <span className="mb-1 block text-xs font-medium text-ink-2">Results: {topK}</span>
                <input type="range" min={3} max={10} value={topK} onChange={(e) => setTopK(+e.target.value)} className="w-full accent-[var(--accent)]" />
              </label>
            </div>
            <div>
              <Toggle checked={rerank} onChange={setRerank} label="Cross-encoder rerank" />
              <Toggle checked={autoFilters} onChange={setAutoFilters} label="Extract filters from query text" hint="e.g. 'P1 database issues in production last month'" />
              <Toggle checked={useFeedback} onChange={setUseFeedback} label="Feedback-boosted ranking" />
              <Toggle checked={judge} onChange={setJudge} label="LLM validation (judge)" hint="Needs an LLM key (gateway or OpenRouter); adds one LLM call" />
            </div>
          </div>
        )}
      </Card>

      {err && <div className="mt-4"><Alert kind="error">{err}</Alert></div>}

      {r && (
        <div className="mt-6 space-y-6">
          {r.warnings.map((w) => <Alert key={w} kind="warning">{w}</Alert>)}
          <div className="grid gap-6 lg:grid-cols-5">
            <Card className="lg:col-span-3" title="Suggested resolution">
              {r.resolution && (
                <div className="space-y-4 text-sm leading-6 text-ink">
                  <p>{r.resolution.summary}</p>
                  {r.resolution.steps.length > 0 && (
                    <ol className="space-y-2">
                      {r.resolution.steps.map((s, i) => (
                        <li key={i} className="flex gap-3">
                          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-accent-soft text-xs font-semibold text-accent-soft-ink">{i + 1}</span>
                          <span className="min-w-0">{s.action} <span className="ml-1 inline-flex flex-wrap gap-1 align-middle">{s.citations.map((c) => <Chip key={c}>{c}</Chip>)}</span></span>
                        </li>
                      ))}
                    </ol>
                  )}
                  {r.resolution.workaround && <p><b>Workaround:</b> {r.resolution.workaround}</p>}
                  {r.resolution.likely_root_causes.length > 0 && (
                    <div className="space-y-2">
                      <p className="font-semibold">Likely root causes <span className="font-normal text-ink-2">(share of similar incidents)</span></p>
                      {r.resolution.likely_root_causes.map((h) => (
                        <div key={h.root_cause}>
                          <div className="flex justify-between gap-3 text-sm"><span className="text-ink">{h.root_cause}</span><span className="tabular-nums text-ink-2">{Math.round(h.share_of_similar * 100)}%</span></div>
                          <div className="mt-1 h-1.5 rounded-full bg-surface-2"><div className="h-full rounded-full bg-accent" style={{ width: `${h.share_of_similar * 100}%` }} /></div>
                        </div>
                      ))}
                    </div>
                  )}
                  {r.resolution.escalate && <StatusBadge level="serious">Escalation recommended: {r.resolution.escalation_reason ?? "low confidence"}</StatusBadge>}
                  <div className="flex flex-wrap gap-2 border-t border-border pt-4">
                    {r.in_scope ? (
                      <>
                        <Button onClick={createTicket} loading={creating}><TicketPlus size={15} /> Create ticket with this fix</Button>
                        <Button variant="secondary" onClick={() => openRex(r.query)}><Bot size={15} /> Troubleshoot with Rex</Button>
                        <Button variant="secondary" onClick={copyMarkdown}><Copy size={15} /> Copy as Markdown</Button>
                        <Link href={`/agents?q=${encodeURIComponent(r.query)}`}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-2 text-sm font-medium text-ink hover:bg-surface-2">
                          Simulate L1 → L3 escalation <ArrowUpRight size={15} />
                        </Link>
                      </>
                    ) : (
                      <>
                        <Link href={`/kb/propose?q=${encodeURIComponent(r.query)}`}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-accent px-3 py-2 text-sm font-medium text-accent-ink hover:brightness-110">
                          <BookPlus size={15} /> Propose a knowledge article for this
                        </Link>
                        <Button variant="secondary" onClick={createTicket} loading={creating}><TicketPlus size={15} /> Open a ticket anyway</Button>
                      </>
                    )}
                  </div>
                </div>
              )}
            </Card>

            <div className="space-y-6 lg:col-span-2">
              <Card title="Assessment">
                <div className="space-y-4">
                  {r.fix_accuracy && <Meter value={r.fix_accuracy.score} label={`Fix accuracy (${r.fix_accuracy.label})`} />}
                  {r.resolution && <Meter value={r.resolution.confidence} label="Answer confidence" />}
                  {r.validation && (
                    <div className="flex flex-wrap gap-2">
                      <StatusBadge level={r.validation.grounded ? "good" : "critical"}>{r.validation.grounded ? "Grounded" : "Not grounded"}</StatusBadge>
                      <StatusBadge level={r.validation.citation_coverage >= 0.8 ? "good" : "warning"}>Citations {Math.round(r.validation.citation_coverage * 100)}%</StatusBadge>
                      {r.validation.safety_flags.map((f) => <StatusBadge key={f} level="critical">{f}</StatusBadge>)}
                      {r.validation.llm_verdict && <StatusBadge level={r.validation.llm_verdict === "pass" ? "good" : "critical"}>LLM judge: {r.validation.llm_verdict}</StatusBadge>}
                    </div>
                  )}
                  {r.guardrails && (
                    <div className="flex flex-wrap gap-2" title={`Checks: ${r.guardrails.input.checks.join(", ")}`}>
                      <StatusBadge level="good">Guardrails passed</StatusBadge>
                      {r.guardrails.input.masked.length > 0 && <StatusBadge level="warning">Masked: {r.guardrails.input.masked.join(", ")}</StatusBadge>}
                      {(r.guardrails.output?.unsafe_steps.length ?? 0) > 0 && (
                        <StatusBadge level="critical">{r.guardrails.output!.unsafe_steps.length} step(s) need review</StatusBadge>
                      )}
                    </div>
                  )}
                  {r.fix_accuracy && Object.keys(r.fix_accuracy.components).length > 0 && (
                    <dl className="grid grid-cols-2 gap-x-4 gap-y-1 rounded-lg bg-surface-2 p-3 text-xs">
                      {Object.entries(r.fix_accuracy.components).map(([k, v]) => (
                        <div key={k} className="flex justify-between gap-2"><dt className="text-ink-2">{k.replaceAll("_", " ")}</dt><dd className="tabular-nums text-ink">{v.toFixed(2)}</dd></div>
                      ))}
                    </dl>
                  )}
                  <p className="text-xs leading-5 text-muted">Answer source: {MODE_LABEL(r.llm_meta)}<br />Latency {Math.round(r.latency_ms.total)} ms · prompt {r.llm_meta.prompt_version ?? "–"}</p>
                </div>
              </Card>
              {r.triage && (
                <Card title="Triage">
                  <div className="text-sm leading-6 text-ink">
                    <p>{r.triage.category} · <b>{r.triage.priority}</b> · {r.triage.assignment_group} · tier {r.triage.support_tier}</p>
                    <p className="text-ink-2">SLA {r.triage.sla_target_hrs} h · breach risk {Math.round(r.triage.sla_breach_risk * 100)}% · ETA p50 {r.triage.eta_hours.p50} h / p90 {r.triage.eta_hours.p90} h</p>
                  </div>
                </Card>
              )}
            </div>
          </div>

          <div>
            <h2 className="mb-3 text-sm font-semibold text-ink">Similar historical incidents ({r.results.length})</h2>
            <div className="space-y-2">
              {r.results.map((h) => (
                <Expander key={h.incident_id} defaultOpen={h.rank === 1}
                  title={<span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <span className="font-mono text-xs text-muted">#{h.rank}</span>
                    <span className="font-mono text-xs">{h.incident_id}</span>
                    <span>{h.title}</span>
                    <span className="text-xs font-normal text-ink-2">{h.category} · {h.priority} · score {h.scores.final.toFixed(2)}</span>
                  </span>}>
                  <div className="grid gap-6 md:grid-cols-5">
                    <div className="space-y-2 text-sm leading-6 text-ink md:col-span-3">
                      <p><b>Symptoms:</b> {h.description}</p>
                      <p><b>Root cause:</b> {h.root_cause}</p>
                      <div><b>Resolution steps:</b>
                        <ol className="ml-5 list-decimal">{h.resolution_steps.map((s) => <li key={s}>{s}</li>)}</ol>
                      </div>
                      <div className="flex flex-wrap items-center gap-2 pt-1">
                        <StatusBadge level={h.made_sla ? "good" : "warning"}>{h.made_sla ? "SLA met" : "SLA missed"}</StatusBadge>
                        {h.reopened && <StatusBadge level="serious">Reopened</StatusBadge>}
                        <span className="text-xs text-ink-2">resolved in {h.resolution_time_hrs.toFixed(1)} h · CI {h.ci_name} · {h.environment}</span>
                      </div>
                    </div>
                    <div className="space-y-3 md:col-span-2">
                      <p className="text-sm font-semibold text-ink">Why it matched</p>
                      <dl className="grid grid-cols-2 gap-x-4 gap-y-1 rounded-lg bg-surface-2 p-3 text-xs">
                        {[["BM25 rank", h.scores.bm25_rank ?? "–"], ["Dense rank", h.scores.dense_rank ?? "–"],
                          ["Cosine", h.scores.dense_similarity?.toFixed(2) ?? "–"], ["RRF", h.scores.rrf.toFixed(4)],
                          ["Rerank logit", h.scores.rerank?.toFixed(2) ?? "–"], ["Feedback boost", h.scores.feedback_boost.toFixed(2)]].map(([k, v]) => (
                          <div key={k as string} className="flex justify-between gap-2"><dt className="text-ink-2">{k}</dt><dd className="tabular-nums text-ink">{v}</dd></div>
                        ))}
                      </dl>
                      {h.scores.matched_terms.length > 0 && <div className="flex flex-wrap gap-1">{h.scores.matched_terms.map((t) => <Chip key={t}>{t}</Chip>)}</div>}
                      <div className="flex flex-wrap gap-2">
                        <Button variant="secondary" onClick={() => feedback(h, "up")} disabled={sent.has(`${h.incident_id}-up`)}><ThumbsUp size={14} /> Helpful</Button>
                        <Button variant="secondary" onClick={() => feedback(h, "down")} disabled={sent.has(`${h.incident_id}-down`)}><ThumbsDown size={14} /> Not relevant</Button>
                        <Button variant="secondary" onClick={() => feedback(h, "correct")} disabled={sent.has(`${h.incident_id}-correct`)}><Check size={14} /> Correct one</Button>
                      </div>
                    </div>
                  </div>
                </Expander>
              ))}
            </div>
          </div>

          {r.results.length > 0 && (
            <Card title="Did the suggested fix work?">
              <div className="flex flex-wrap items-end gap-3">
                <div className="flex overflow-hidden rounded-lg border border-border" role="radiogroup">
                  {(["yes", "partly", "no"] as const).map((o) => (
                    <button key={o} role="radio" aria-checked={outcome === o} onClick={() => setOutcome(o)}
                      className={`px-4 py-2 text-sm capitalize ${outcome === o ? "bg-accent text-white" : "bg-surface text-ink hover:bg-surface-2"}`}>{o}</button>
                  ))}
                </div>
                <input value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Comment (optional)"
                  className="min-w-[200px] flex-1 rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-accent" />
                <Button onClick={submitOutcome}>Submit outcome</Button>
              </div>
            </Card>
          )}
        </div>
      )}
    </>
  );
}
