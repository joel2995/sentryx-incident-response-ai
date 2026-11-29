"""FastAPI application factory.  Run: uvicorn app.main:app --port 8000"""
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from app.api import a2a, rex, v1, workspace
from app.core.config import get_settings
from app.core.logging import get_logger, log_event, request_id_var, setup_logging
from app.core.metrics import CONTENT_TYPE_LATEST, LATENCY, REQUESTS, generate_latest
from app.db.schema import init_database
from app.engine import get_engine
from app.events import get_bus
from app.events.log_handler import install as install_log_shipping
from app.observability import tracing
from app.workspace.deps import get_workspace

settings = get_settings()
setup_logging(settings.log_level)
tracing.configure(settings)                # LangSmith (no-op unless LANGSMITH_TRACING=true + key)
if settings.stream_logs:
    install_log_shipping()                 # WARNING+ logs -> <prefix>.logs topic
log = get_logger("app")


@asynccontextmanager
async def lifespan(_: FastAPI):
    await run_in_threadpool(init_database, settings)  # ORM schema + legacy import + Alembic stamp (DATABASE_URL)
    await run_in_threadpool(get_engine)  # load indexes + models once at startup
    get_workspace()                       # create operational DB + seed demo accounts
    get_bus()                             # connect the event producer (Kafka, or the local event log)
    yield
    get_bus().flush()                     # deliver buffered events before shutdown


app = FastAPI(
    title="ResolveX - AI-Powered Incident Knowledge Base Assistant",
    version="1.0.0",
    description="Hybrid retrieval, grounded answers with an ML fallback, triage, L1-L3 escalation with A2A agents, and Rex.",
    lifespan=lifespan,
)
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
                   allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def observe(request: Request, call_next):
    rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    token = request_id_var.set(rid)
    t = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("unhandled error")
        response = JSONResponse({"detail": "Internal server error", "request_id": rid}, status_code=500)
    dur = time.perf_counter() - t
    route = request.scope.get("route")
    path = getattr(route, "path", request.url.path)
    REQUESTS.labels(path, request.method, str(response.status_code)).inc()
    LATENCY.labels(path).observe(dur)
    response.headers["X-Request-ID"] = rid
    if path not in ("/metrics", "/health"):
        log_event(log, "request", method=request.method, path=path, status=response.status_code, ms=round(dur * 1000, 1))
    request_id_var.reset(token)
    return response


@app.get("/health", tags=["ops"])
async def health():
    return {"status": "ok"}


@app.get("/ready", tags=["ops"])
async def ready():
    return get_engine().health()


@app.get("/metrics", tags=["ops"])
async def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


app.include_router(v1.router)
app.include_router(rex.router)
app.include_router(a2a.public)
app.include_router(a2a.router)
app.include_router(workspace.auth)
app.include_router(workspace.tickets)
app.include_router(workspace.kb)
app.include_router(workspace.admin)
