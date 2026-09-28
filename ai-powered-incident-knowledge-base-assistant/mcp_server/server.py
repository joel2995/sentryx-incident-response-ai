"""MCP (Model Context Protocol) server for the Incident Knowledge Base.

Lets AI assistants that speak MCP (Claude Desktop, Cursor, VS Code Copilot agents, ...) use the knowledge base
as tools: search past incidents, get a grounded resolution, triage a ticket, open a ticket, run root-cause analysis.

Protocol: JSON-RPC 2.0 over stdio (newline-delimited), per the MCP specification - methods `initialize`,
`tools/list`, `tools/call`, `ping`. Implemented directly (no SDK dependency) and kept as a thin client of the
REST API, so it needs no ML models of its own.

Run:   python -m mcp_server.server          (the API must be running; see RUN_GUIDE.md)
Env:   IKB_API_URL (default http://localhost:8000), IKB_API_KEY (default: SERVICE_API_KEY from .env)
"""
import json
import os
import sys
from pathlib import Path

import httpx

PROTOCOL_VERSION = "2025-06-18"
SERVER_INFO = {"name": "incident-kb", "title": "Incident Knowledge Base", "version": "1.0.0"}


def _default_key() -> str:
    env = Path(__file__).resolve().parents[1] / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("SERVICE_API_KEY="):
                return line.split("=", 1)[1].strip()
    return "dev-key"


API_URL = os.getenv("IKB_API_URL", "http://localhost:8000").rstrip("/")
API_KEY = os.getenv("IKB_API_KEY") or _default_key()

TOOLS = [
    {"name": "search_incidents",
     "description": "Hybrid (keyword + semantic, reranked) search over historical IT incidents. Returns the most similar "
                    "past incidents with root cause and resolution steps.",
     "inputSchema": {"type": "object", "required": ["query"], "properties": {
         "query": {"type": "string", "description": "Symptoms in plain English, e.g. 'app freezes when saving records'"},
         "top_k": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
         "category": {"type": "string", "description": "Optional category filter, e.g. Database, Network"},
         "priority": {"type": "string", "enum": ["P1", "P2", "P3", "P4"]}}}},
    {"name": "resolve_incident",
     "description": "Get a grounded resolution for an incident: numbered steps each citing the historical incident it "
                    "came from, likely root causes, workaround, fix-accuracy score and triage.",
     "inputSchema": {"type": "object", "required": ["query"], "properties": {"query": {"type": "string"}}}},
    {"name": "triage_ticket",
     "description": "Classify a new ticket: category, ITIL priority (impact x urgency), owning team, support tier, "
                    "SLA-breach risk and resolution-time estimate (P50/P90).",
     "inputSchema": {"type": "object", "required": ["text"], "properties": {
         "text": {"type": "string"}, "environment": {"type": "string", "enum": ["Production", "Staging", "DR"]}}}},
    {"name": "root_cause_analysis",
     "description": "Root-cause hypotheses (with 5-Whys chains and diagnostic checks) from similar historical incidents.",
     "inputSchema": {"type": "object", "required": ["text"], "properties": {"text": {"type": "string"}}}},
    {"name": "create_ticket",
     "description": "Open an IT-support ticket. It is auto-triaged, duplicate-checked and gets a suggested fix.",
     "inputSchema": {"type": "object", "required": ["title"], "properties": {
         "title": {"type": "string"}, "description": {"type": "string"},
         "environment": {"type": "string", "enum": ["Production", "Staging", "DR"]}}}},
    {"name": "get_incident",
     "description": "Full record of one historical incident by id (e.g. INC-5774).",
     "inputSchema": {"type": "object", "required": ["incident_id"], "properties": {"incident_id": {"type": "string"}}}},
]


def _api(method: str, path: str, body: dict | None = None) -> dict:
    r = httpx.request(method, f"{API_URL}{path}", json=body, headers={"X-API-Key": API_KEY}, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"API {r.status_code}: {r.text[:300]}")
    return r.json()


def _fmt_search(d: dict) -> str:
    if not d["results"]:
        return "No sufficiently similar incident found. " + " ".join(d.get("warnings", []))
    lines = [f"Confidence {d['confidence']:.2f}. Top matches:"]
    for h in d["results"]:
        lines.append(f"- {h['incident_id']} | {h['title']} | {h['category']} {h['priority']} | root cause: {h['root_cause']}\n"
                     f"  steps: " + "; ".join(h["resolution_steps"]))
    return "\n".join(lines)


def _fmt_resolve(d: dict) -> str:
    r = d.get("resolution") or {}
    out = [r.get("summary", ""), ""]
    out += [f"{i}. {s['action']} [{', '.join(s['citations'])}]" for i, s in enumerate(r.get("steps", []), 1)]
    if r.get("workaround"):
        out.append(f"Workaround: {r['workaround']}")
    if r.get("likely_root_causes"):
        out.append("Likely root causes: " + "; ".join(f"{c['root_cause']} ({c['share_of_similar']:.0%})" for c in r["likely_root_causes"]))
    fa, m = d.get("fix_accuracy") or {}, d.get("llm_meta") or {}
    out.append(f"Fix accuracy: {fa.get('score')} ({fa.get('label')}); answer source: {m.get('mode')} {m.get('model_used') or ''}")
    if d.get("triage"):
        t = d["triage"]
        out.append(f"Triage: {t['category']} · {t['priority']} · {t['assignment_group']} · tier {t['support_tier']}")
    return "\n".join(x for x in out if x is not None)


def call_tool(name: str, args: dict) -> str:
    if name == "search_incidents":
        f = {k: [args[k]] for k in ("category", "priority") if args.get(k)}
        return _fmt_search(_api("POST", "/api/v1/search", {"query": args["query"], "top_k": args.get("top_k", 5), "filters": f}))
    if name == "resolve_incident":
        return _fmt_resolve(_api("POST", "/api/v1/resolve", {"query": args["query"]}))
    if name == "triage_ticket":
        return json.dumps(_api("POST", "/api/v1/triage", {"text": args["text"], "environment": args.get("environment", "Production")}), indent=1)
    if name == "root_cause_analysis":
        d = _api("POST", "/api/v1/rca", {"text": args["text"]})
        return json.dumps({k: d.get(k) for k in ("distribution", "hypotheses", "problem_record", "method")}, indent=1)
    if name == "create_ticket":
        t = _api("POST", "/api/v1/tickets", {"title": args["title"], "description": args.get("description", ""),
                                            "environment": args.get("environment", "Production")})
        return f"Created {t['number']}: {t['priority']} {t['category']}, tier {t['support_tier']}, assigned to {t['assignee']}" + (
            f"; possible duplicate of {t['duplicate_of']}" if t.get("duplicate_of") else "")
    if name == "get_incident":
        return json.dumps(_api("GET", f"/api/v1/incidents/{args['incident_id']}"), indent=1)
    raise KeyError(name)


def handle(msg: dict) -> dict | None:
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None:          # notification (e.g. notifications/initialized): no response
        return None
    try:
        if method == "initialize":
            result = {"protocolVersion": params.get("protocolVersion", PROTOCOL_VERSION),
                      "capabilities": {"tools": {"listChanged": False}}, "serverInfo": SERVER_INFO,
                      "instructions": "Use search_incidents / resolve_incident for IT-support troubleshooting questions."}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            try:
                text = call_tool(params["name"], params.get("arguments") or {})
                result = {"content": [{"type": "text", "text": text}], "isError": False}
            except KeyError:
                return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"Unknown tool {params.get('name')}"}}
            except Exception as e:  # tool errors are returned to the model, not raised
                result = {"content": [{"type": "text", "text": f"Error: {e}"}], "isError": True}
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
        return {"jsonrpc": "2.0", "id": mid, "result": result}
    except Exception as e:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(e)}}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            resp = handle(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
