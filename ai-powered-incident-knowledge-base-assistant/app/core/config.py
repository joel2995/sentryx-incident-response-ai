"""Central configuration. Values come from environment variables / .env (never hard-coded secrets)."""
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    # ---- LLM gateway (level 1): the course's OpenAI gateway - one learner key, the gateway picks the model (gpt-4o-mini).
    # Not OpenAI-compatible: no `model` field, response_format is "text"|"json", max_tokens <= 500.
    llm_gateway_api_key: SecretStr = SecretStr("")
    llm_gateway_url: str = "https://keygateway1.arshnivlabs.com"
    llm_gateway_model: str = "gpt-4o-mini"           # shown in answers / logs; the gateway enforces it
    llm_gateway_max_tokens: int = 500                # gateway limit per request
    llm_gateway_timeout_s: float = 30.0

    # ---- LLM / OpenRouter (level 2 when a gateway key is set, otherwise level 1)
    openrouter_api_key: SecretStr = SecretStr("")
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    # Free OpenRouter models, chosen by benchmark (grounded JSON answers, see docs/model_selection.md).
    # OpenRouter's free tier is rate-limited, so the chain spans several providers and ends with the
    # `openrouter/free` auto-router; after that the service answers extractively (no LLM).
    llm_primary_model: str = "nvidia/nemotron-3-super-120b-a12b:free"
    llm_fallback_models: str = "qwen/qwen3.8-27b:free,google/gemma-4-31b-it:free,dots-studio/dots-3-note-preview:free,openrouter/free"
    llm_validator_model: str = "google/gemma-4-26b-a4b-it:free"
    llm_timeout_s: float = 45.0            # per call (free models can take 10-20 s)
    llm_total_budget_s: float = 75.0       # whole fallback chain; after this -> extractive answer
    llm_max_retries: int = 2
    llm_temperature: float = 0.1
    llm_max_tokens: int = 1600
    llm_mode: str = Field("auto", description="auto | offline")
    llm_circuit_failures: int = 3
    llm_circuit_cooldown_s: int = 60

    # ---- Agents: "langgraph" (StateGraph orchestration) or "native" (plain-Python orchestrator, same decisions)
    agent_engine: str = "langgraph"

    # ---- Operational database (SQLAlchemy URL). Empty = SQLite file storage/workspace.db
    database_url_override: str = Field("", validation_alias="DATABASE_URL")

    # ---- Event streaming: "file" = local append-only event log (default, no broker needed), "kafka", "off"
    event_bus: str = "file"
    kafka_bootstrap_servers: str = "localhost:9092"
    kafka_topic_prefix: str = "incident-kb"
    stream_logs: bool = False               # also ship WARNING+ structured logs to the <prefix>.logs topic

    # ---- LangSmith tracing (optional; free account at smith.langchain.com). Inputs are masked before upload.
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr = SecretStr("")
    langsmith_project: str = "incident-kb-assistant"
    langsmith_endpoint: str = "https://api.smith.langchain.com"

    # ---- Retrieval
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_fallback_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    use_reranker: bool = True
    vector_backend: str = "chroma"          # chroma | numpy
    rrf_k: int = 60
    candidate_k: int = 50
    rerank_k: int = 20
    feedback_boost_weight: float = 0.10
    ood_threshold: float = 0.40             # min confidence to answer (tuned in reports/eval_report.md)

    # ---- Paths
    kb_path: Path = ROOT_DIR / "data/processed/incident_kb_1000.csv"
    eval_path: Path = ROOT_DIR / "data/processed/eval_queries.csv"
    storage_dir: Path = ROOT_DIR / "storage"

    # ---- Service
    service_api_key: SecretStr = SecretStr("dev-key")   # machine-to-machine access (acts as admin)
    jwt_ttl_minutes: int = 480
    # Demo accounts seeded on first start (local development). Change them in .env; see .env.example.
    demo_admin_username: str = "admin"
    demo_admin_password: SecretStr = SecretStr("Admin@2026!")
    demo_engineer_password: SecretStr = SecretStr("Engineer@2026!")
    rate_limit_per_minute: int = 60
    max_query_chars: int = 2000
    log_level: str = "INFO"
    cors_origins: str = "*"

    @field_validator("kb_path", "eval_path", "storage_dir", mode="before")
    @classmethod
    def _abs(cls, v):
        p = Path(v)
        return p if p.is_absolute() else ROOT_DIR / p

    @property
    def fallback_models(self) -> list[str]:
        return [m.strip() for m in self.llm_fallback_models.split(",") if m.strip()]

    @property
    def gateway_model_id(self) -> str:
        return f"gateway:{self.llm_gateway_model}"

    @property
    def gateway_configured(self) -> bool:
        return bool(self.llm_gateway_api_key.get_secret_value().strip())

    @property
    def openrouter_configured(self) -> bool:
        return bool(self.openrouter_api_key.get_secret_value().strip())

    @property
    def llm_chain(self) -> list[str]:
        """Chat models in fallback order: the gateway first (if configured), then the OpenRouter chain (if configured).
        After the chain the ML answer selector answers (level 3)."""
        chain = [self.gateway_model_id] if self.gateway_configured else []
        if self.openrouter_configured or not chain:
            chain += [self.llm_primary_model, *self.fallback_models]
        return chain

    @property
    def validator_chain(self) -> list[str]:
        """Models for the LLM judge: the gateway, then the independent OpenRouter validator + fallbacks."""
        chain = [self.gateway_model_id] if self.gateway_configured else []
        if self.openrouter_configured or not chain:
            chain += [self.llm_validator_model, *self.fallback_models]
        return chain

    @property
    def llm_enabled(self) -> bool:
        return self.llm_mode != "offline" and (self.gateway_configured or self.openrouter_configured)

    @property
    def index_dir(self) -> Path:
        return self.storage_dir / "index"

    @property
    def models_dir(self) -> Path:
        return self.storage_dir / "models"

    @property
    def database_url(self) -> str:
        """Operational database (users, tickets, knowledge approvals, audit, Rex conversations, feedback).
        Default: SQLite file. Production: e.g. postgresql+psycopg://user:pass@host/resolvex (DATABASE_URL)."""
        return self.database_url_override or f"sqlite:///{(self.storage_dir / 'workspace.db').as_posix()}"

    @property
    def feedback_db(self) -> Path:
        return self.storage_dir / "feedback.db"

    @property
    def workspace_db(self) -> Path:
        return self.storage_dir / "workspace.db"

    @property
    def events_dir(self) -> Path:
        """File event bus: one append-only JSONL log per topic (the local stand-in for Kafka)."""
        return self.storage_dir / "events"

    @property
    def analytics_path(self) -> Path:
        return self.kb_path.parent / "analytics.json"

    @property
    def kb_additions_path(self) -> Path:
        """Incidents learned from resolved tickets (admin-approved), appended to the KB at index time."""
        return self.kb_path.parent / "kb_additions.csv"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    for d in (s.storage_dir, s.index_dir, s.models_dir):
        d.mkdir(parents=True, exist_ok=True)
    return s
