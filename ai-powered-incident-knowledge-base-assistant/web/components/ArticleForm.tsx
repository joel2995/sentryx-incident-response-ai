"use client";

/* One form for knowledge articles. Engineers submit it as a proposal (admin review);
   admins can publish directly (indexed immediately). */
import { Plus, X } from "lucide-react";
import { useState } from "react";
import { Alert, Button, Card, Select } from "@/components/ui";
import { api, CATEGORIES, ENVIRONMENTS, PRIORITIES } from "@/lib/api";

export interface ArticleInput { title?: string; description?: string; root_cause?: string; steps?: string[]; category?: string }

export default function ArticleForm({ mode, initial, onDone }: {
  mode: "propose" | "publish"; initial?: ArticleInput; onDone: (msg: string) => void;
}) {
  const [title, setTitle] = useState(initial?.title ?? "");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [rootCause, setRootCause] = useState(initial?.root_cause ?? "");
  const [steps, setSteps] = useState<string[]>(initial?.steps?.length ? initial.steps : [""]);
  const [category, setCategory] = useState(initial?.category ?? "Application");
  const [priority, setPriority] = useState("P3");
  const [environment, setEnvironment] = useState("Production");
  const [errorMessage, setErrorMessage] = useState("");
  const [workaround, setWorkaround] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const valid = title.trim().length >= 5 && description.trim().length >= 10 && rootCause.trim().length >= 3 && steps.some((s) => s.trim());

  async function submit() {
    setBusy(true); setErr(null);
    const body = { title, description, root_cause: rootCause, steps: steps.filter((s) => s.trim()), category, priority, environment,
      error_message: errorMessage || null, workaround: workaround || null };
    try {
      if (mode === "propose") {
        const r = await api<{ candidate_id: number; curator: { recommendation: string; quality_score: number } }>("api/v1/kb/proposals", { body });
        onDone(`Proposal #${r.candidate_id} sent for admin review · curator agent: ${r.curator.recommendation} (quality ${Math.round(r.curator.quality_score * 100)}%)`);
      } else {
        const r = await api<{ published_incident_id: string }>("api/v1/admin/kb/articles", { body });
        onDone(`Published ${r.published_incident_id} - re-indexing in the background`);
      }
      setTitle(""); setDescription(""); setRootCause(""); setSteps([""]); setErrorMessage(""); setWorkaround("");
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }

  const input = "w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink outline-none focus:border-accent";
  return (
    <Card>
      <div className="space-y-4 text-sm">
        <label className="block"><span className="mb-1 block text-xs font-medium text-ink-2">Title (how engineers would describe it)</span>
          <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Grafana panels empty after Prometheus upgrade" className={input} /></label>
        <label className="block"><span className="mb-1 block text-xs font-medium text-ink-2">Symptoms / description</span>
          <textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={3} className={input}
            placeholder="What users see, error messages, when it started, scope" /></label>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block"><span className="mb-1 block text-xs font-medium text-ink-2">Exact error message (optional)</span>
            <input value={errorMessage} onChange={(e) => setErrorMessage(e.target.value)} className={input} /></label>
          <label className="block"><span className="mb-1 block text-xs font-medium text-ink-2">Root cause</span>
            <input value={rootCause} onChange={(e) => setRootCause(e.target.value)} className={input} /></label>
        </div>
        <div><span className="mb-1 block text-xs font-medium text-ink-2">Resolution steps (in order)</span>
          <div className="space-y-2">
            {steps.map((s, i) => (
              <div key={i} className="flex gap-2">
                <span className="mt-2 w-5 text-right text-xs text-muted">{i + 1}.</span>
                <input value={s} onChange={(e) => setSteps(steps.map((x, j) => (j === i ? e.target.value : x)))} className={`${input} flex-1`} />
                <button onClick={() => setSteps(steps.length > 1 ? steps.filter((_, j) => j !== i) : [""])} className="text-muted hover:text-ink" aria-label="Remove step"><X size={15} /></button>
              </div>
            ))}
            <button onClick={() => setSteps([...steps, ""])} className="inline-flex items-center gap-1 text-xs text-accent hover:underline"><Plus size={13} /> Add step</button>
          </div>
        </div>
        <label className="block"><span className="mb-1 block text-xs font-medium text-ink-2">Workaround (optional)</span>
          <input value={workaround} onChange={(e) => setWorkaround(e.target.value)} className={input} /></label>
        <div className="grid gap-3 sm:grid-cols-3">
          <Select label="Category" value={category} onChange={setCategory} options={CATEGORIES} />
          <Select label="Typical priority" value={priority} onChange={setPriority} options={PRIORITIES} />
          <Select label="Environment" value={environment} onChange={setEnvironment} options={ENVIRONMENTS} />
        </div>
        {err && <Alert kind="error">{err}</Alert>}
        <div className="flex items-center gap-3 border-t border-border pt-4">
          <Button onClick={submit} loading={busy} disabled={!valid}>{mode === "propose" ? "Submit for review" : "Publish to knowledge base"}</Button>
          <span className="text-xs text-muted">{mode === "propose" ? "An admin reviews, edits if needed, and publishes it." : "Published immediately and indexed within seconds."}</span>
        </div>
      </div>
    </Card>
  );
}
