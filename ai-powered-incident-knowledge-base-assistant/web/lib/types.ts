export interface Scores {
  bm25_rank: number | null;
  dense_rank: number | null;
  dense_similarity: number | null;
  rrf: number;
  rerank: number | null;
  feedback_boost: number;
  final: number;
  matched_terms: string[];
}

export interface IncidentHit {
  rank: number;
  incident_id: string;
  title: string;
  category: string;
  priority: string;
  environment: string;
  ci_name: string;
  description: string;
  root_cause: string;
  resolution_summary: string;
  resolution_steps: string[];
  pattern_id: string;
  root_cause_id: string;
  made_sla: boolean;
  reopened: boolean;
  resolution_time_hrs: number;
  scores: Scores;
}

export interface Triage {
  category: string;
  category_confidence: number;
  category_top3: [string, number][];
  assignment_group: string;
  group_confidence: number;
  impact: number;
  urgency: number;
  priority: string;
  support_tier: string;
  sla_target_hrs: number;
  sla_breach_risk: number;
  eta_hours: { p50: number; p90: number };
  escalate: boolean;
  escalation_reasons: string[];
  method: string;
  similar_incidents: string[];
}

export interface Resolution {
  summary: string;
  likely_root_causes: { root_cause: string; share_of_similar: number; evidence: string[] }[];
  steps: { action: string; citations: string[] }[];
  workaround: string | null;
  escalate: boolean;
  escalation_reason: string | null;
  confidence: number;
}

export interface Validation {
  grounded: boolean;
  citation_coverage: number;
  invalid_citations: string[];
  unsupported_claims: string[];
  safety_flags: string[];
  llm_verdict: string | null;
  method: string;
}

export interface LLMMeta {
  model_used: string | null;
  fallback_level: number;
  mode: "llm" | "cache" | "extractive" | "skipped";
  latency_ms: number;
  prompt_tokens: number;
  completion_tokens: number;
  attempts: Record<string, unknown>[];
  prompt_version: string | null;
}

export interface ResolveResponse {
  query: string;
  in_scope: boolean;
  triage: Triage | null;
  results: IncidentHit[];
  resolution: Resolution | null;
  validation: Validation | null;
  fix_accuracy: { score: number; label: string; components: Record<string, number> } | null;
  llm_meta: LLMMeta;
  latency_ms: Record<string, number>;
  warnings: string[];
  query_log_id: number | null;
  guardrails?: {
    input: { blocked: boolean; reason: string | null; masked: string[]; checks: string[] };
    output?: { unsafe_steps: { step: number; flags: string[] }[]; masked: string[] } | null;
  } | null;
}

export interface Ready {
  status: string;
  incidents: number;
  embedding_model: string;
  vector_backend: string;
  reranker: boolean;
  llm: { enabled: boolean; mode: string; primary_model: string; fallback_models: string[]; circuit_open: boolean };
  models_loaded: boolean;
  startup_seconds: number;
}

export interface Hypothesis {
  root_cause?: string;
  confidence?: number;
  why_chain?: string[];
  evidence?: string[];
  diagnostic_checks?: string[];
}

export interface TraceMsg {
  seq: number;
  from: string;
  to: string;
  skill: string;
  task_id: string;
  state: string;
  latency_ms: number;
  request: unknown;
  response: unknown;
  envelope: unknown;
}

export interface Workflow {
  session_id: string;
  final_tier: string;
  timeline: { stage: string; summary: string }[];
  triage: Triage;
  resolution: ResolveResponse;
  rca: { method?: string; n_similar?: number; hypotheses?: Hypothesis[]; problem_record?: Record<string, unknown> } | null;
  handoff_packet: Record<string, unknown> | null;
  a2a_trace: TraceMsg[];
  evidence?: { incident_id: string; category: string; root_cause: string; score: number }[];
  orchestrator?: { engine: string; path: string[]; checkpoints: number; thread_id: string };
}

export interface TicketEvent { id: number; ts: string; actor: string; kind: string; message: string; data: Record<string, unknown> }

export interface Ticket {
  id: number;
  number: string;
  title: string;
  description: string;
  status: "open" | "in_progress" | "escalated" | "resolved" | "closed";
  priority: string;
  category: string;
  assignment_group: string;
  support_tier: string;
  environment: string;
  sla_target_hrs: number;
  sla_due_at: string;
  sla_breach_risk: number;
  eta_p50: number;
  eta_p90: number;
  created_by: string;
  assignee: string;
  created_at: string;
  updated_at: string;
  resolved_at: string | null;
  suggested_resolution: Resolution | null;
  similar_incidents: string[] | null;
  handoff: { final_tier: string; timeline: { stage: string; summary: string }[]; packet: Record<string, unknown> | null;
    history?: Record<string, unknown>[]; problem_record?: Record<string, unknown> | null;
    rca: Workflow["rca"]; summary: string } | null;
  resolution_notes: string | null;
  root_cause: string | null;
  fix_worked: string | null;
  duplicate_of: string | null;
  events?: TicketEvent[];
  duplicates?: { number: string; id: number; title: string; similarity: number }[];
}
