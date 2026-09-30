# ruff: noqa: E501  (long lines are diagram text)
"""Render the ResolveX architecture diagram: docs/architecture.{svg,png,jpeg,pdf}.

Usage: python scripts/make_architecture_diagram.py

Cloud-architecture style (like AWS/Azure reference diagrams): solid icon tiles, a platform boundary with external
actors and services outside it, dashed regions for the four lanes, dotted sub-groups, thin labelled connectors.
  A  Offline   - data engineering, knowledge-base build, indexing, model training
  B  Online    - the query service: question -> hybrid search -> grounded, cited answer
  C  Workflow  - agents (LangGraph + A2A), tickets and escalation, knowledge governance, operational data
  D  Streaming - Kafka events, consumers, warehouse analytics, the Rex chatbot
Component numbers (1-29) match the component tables in Architecture_and_Design.pdf.

Written as SVG (icons: lucide, ISC licence - cached in scripts/diagram_icons.json), rasterised to PNG/JPEG with sharp
(web/node_modules, installed by `npm install`) and wrapped into a PDF with reportlab.
"""
import html
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs"
ICON_CACHE = Path(__file__).with_name("diagram_icons.json")
LUCIDE = ROOT / "web" / "node_modules" / "lucide-react" / "dist" / "esm" / "icons"

W, H = 2400, 1600
FONT = "Segoe UI, Inter, Arial, Helvetica, sans-serif"
INK, INK2, MUTED, LINE = "#0f172a", "#475569", "#8591a7", "#cbd5e1"
KIND = {  # tile colour (AWS-style category colours)
    "user": "#2563eb", "offline": "#7c3aed", "store": "#d97706", "online": "#059669", "guard": "#dc2626",
    "ai": "#0891b2", "agent": "#4f46e5", "stream": "#db2777", "ext": "#475569",
}
LEGEND = [("user", "Users & interfaces"), ("offline", "Offline processing"), ("store", "Data stores"), ("online", "Online services"),
          ("guard", "Guardrails"), ("ai", "AI / LLM"), ("agent", "Workflow & agents"), ("stream", "Streaming"), ("ext", "External service")]


# ---------------------------------------------------------------- icons (lucide, ISC)
def load_icons(names: set[str]) -> dict:
    cache = json.loads(ICON_CACHE.read_text()) if ICON_CACHE.exists() else {}
    missing = [n for n in names if n not in cache]
    if missing and LUCIDE.exists():
        js = ("const [dir,...names]=process.argv.slice(1);const {pathToFileURL}=require('url');const path=require('path');"
              "(async()=>{const o={};for(const n of names){try{const m=await import(pathToFileURL(path.join(dir,n+'.mjs')).href);"
              "o[n]=m.__iconData.node.map(([t,a])=>{const {key,...r}=a;return [t,r]})}catch(e){}}process.stdout.write(JSON.stringify(o))})()")
        out = subprocess.run(["node", "-e", js, str(LUCIDE), *missing], capture_output=True, text=True, check=True).stdout
        cache.update(json.loads(out))
    if missing:
        ICON_CACHE.write_text(json.dumps(dict(sorted(cache.items())), indent=0), encoding="utf-8")
    return cache


svg: list[str] = []
ICONS_USED: set[str] = set()
ICON_CALLS: list[tuple] = []


def esc(t: str) -> str:
    return html.escape(t, quote=True)


def text(x, y, s, size=13, weight=400, color=INK2, anchor="middle"):
    svg.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}" text-anchor="{anchor}">{esc(s)}</text>')


def icon(name, x, y, size, color, width=2.0):
    ICONS_USED.add(name)
    ICON_CALLS.append((len(svg), name, x, y, size, color, width))
    svg.append("")  # filled in once the icons are loaded


TILE = 66


def tile(cx, ty, num, title, subs, ico, kind, title2=None):
    """AWS-style component: solid colour tile with a white icon, bold name and grey technology line(s) below."""
    c = KIND[kind]
    x = cx - TILE / 2
    svg.append(f'<rect x="{x}" y="{ty}" width="{TILE}" height="{TILE}" rx="10" fill="{c}"/>')
    svg.append(f'<rect x="{x}" y="{ty}" width="{TILE}" height="{TILE}" rx="10" fill="url(#sheen)"/>')
    icon(ico, x + 15, ty + 15, 36, "#ffffff", 1.9)
    if num:
        w = 12 + 7.2 * len(num)
        svg.append(f'<rect x="{x + TILE - w / 2 - 4}" y="{ty - 9}" width="{w}" height="19" rx="9.5" fill="#ffffff" stroke="{c}" stroke-width="1.4"/>')
        text(x + TILE - 4, ty + 5, num, size=11, weight=700, color=c)
    y = ty + TILE + 22
    text(cx, y, title, size=14.5, weight=700, color=INK)
    if title2:
        y += 17
        text(cx, y, title2, size=14.5, weight=700, color=INK)
    for s in subs:
        y += 17
        text(cx, y, s, size=12.2, color=INK2)


def actor(cx, ty, title, subs, ico="users"):
    icon(ico, cx - 34, ty, 68, INK, 1.6)
    y = ty + 92
    text(cx, y, title, size=15, weight=700, color=INK)
    for s in subs:
        y += 17
        text(cx, y, s, size=12.2, color=INK2)


def region(x, y, w, h, letter, title, color):
    """Dashed container (like an AWS 'Region'), with a flag tag."""
    svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="4" fill="#ffffff" fill-opacity="0.6" stroke="{color}" stroke-width="1.6" stroke-dasharray="8 6"/>')
    svg.append(f'<rect x="{x}" y="{y}" width="30" height="28" fill="{color}"/>')
    text(x + 15, y + 19.5, letter, size=14, weight=700, color="#ffffff")
    text(x + 40, y + 19.5, title, size=14, weight=700, color=color, anchor="start")


def group(x, y, w, h, label, color="#f59e0b"):
    """Dotted sub-group (like DAX / RDS Proxy boxes in AWS diagrams)."""
    svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{color}" fill-opacity="0.04" stroke="{color}" stroke-width="1.5" stroke-dasharray="3 4"/>')
    text(x + 10, y + 17, label, size=11.5, weight=600, color=INK2, anchor="start")


def box(x, y, w, h, title, ico="cloud"):
    """Solid box for systems outside the platform (like 'Systems of Record')."""
    svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="2" fill="#ffffff" stroke="{INK}" stroke-width="1.8"/>')
    svg.append(f'<rect x="{x}" y="{y}" width="34" height="30" fill="{INK}"/>')
    icon(ico, x + 7, y + 5, 20, "#ffffff", 2)
    text(x + 44, y + 20, title, size=13.5, weight=700, color=INK, anchor="start")


def line(pts, label=None, dashed=False, color="#475569", at=None, dx=0, dy=-7, anchor="middle", head=True):
    d = "M" + " L".join(f"{px},{py}" for px, py in pts)
    dash = ' stroke-dasharray="6 5"' if dashed else ""
    mk = ' marker-end="url(#arrow)"' if head else ""
    svg.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="1.6"{dash}{mk} stroke-linejoin="round"/>')
    if label:
        i = at if at is not None else (len(pts) - 2) // 2
        (x1, y1), (x2, y2) = pts[i], pts[i + 1]
        tx, ty = (x1 + x2) / 2 + dx, (y1 + y2) / 2 + dy
        tw = 6.6 * len(label) + 10
        bx = tx - tw / 2 if anchor == "middle" else tx - 5
        svg.append(f'<rect x="{bx}" y="{ty - 12}" width="{tw}" height="17" fill="#ffffff"/>')
        text(tx, ty + 1, label, size=11.8, color=INK2, anchor=anchor)


# ================================================================ title
text(40, 44, "ResolveX", size=26, weight=700, color=INK, anchor="start")
text(162, 44, "System Architecture", size=26, weight=400, color=INK2, anchor="start")
text(40, 70, "AI-Powered Incident Knowledge Base Assistant  ·  from the provided dataset to a grounded, cited answer  ·  numbers 1-29 match Architecture_and_Design.pdf", size=14.5, color=MUTED, anchor="start")

# ================================================================ platform boundary
BX, BY, BW, BH = 330, 96, 1790, 1418
svg.append(f'<rect x="{BX}" y="{BY}" width="{BW}" height="{BH}" fill="#ffffff" stroke="#64748b" stroke-width="1.6"/>')
svg.append(f'<rect x="{BX}" y="{BY}" width="46" height="46" fill="#0f172a"/>')
svg.append(f'<rect x="{BX + 8}" y="{BY + 8}" width="30" height="30" rx="7" fill="url(#logo)"/>')
svg.append(f'<path d="M{BX + 15} {BY + 23} L{BX + 21} {BY + 29} L{BX + 31} {BY + 17}" fill="none" stroke="#ffffff" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>')
text(BX + 56, BY + 21, "ResolveX platform", size=14.5, weight=700, color=INK, anchor="start")
text(BX + 56, BY + 38, "FastAPI microservice · Next.js 16 web app · SQLite (SQLAlchemy ORM) · ChromaDB", size=12, color=MUTED, anchor="start")

# ================================================================ outside: systems of record, users, AI assistants
box(36, 150, 262, 318, "Systems of record", "cloud")
tile(167, 206, "1", "Seed incident file", ["150 rows · 7 unique"], "file-spreadsheet", "ext")
tile(167, 336, "1", "ServiceNow ITSM", ["46,606 real tickets"], "database", "ext")
actor(167, 640, "Users", ["L1 · L2 · L3 engineers", "Knowledge-base admins"])
actor(167, 1010, "AI assistants", ["Claude Desktop · Cursor", "(MCP clients)"], ico="bot")

# ================================================================ outside right: LLM providers, observability
box(2152, 468, 216, 434, "LLM providers", "cloud")
tile(2260, 540, "", "OpenAI gateway", ["gpt-4o-mini", "LLM level 1"], "cloud", "ai")
tile(2260, 712, "", "OpenRouter", ["free models", "LLM level 2"], "cloud", "ext")
box(2152, 1232, 216, 250, "Observability", "cloud")
tile(2260, 1300, "29", "LangSmith", ["traces · feedback", "experiments"], "activity", "ext")

# ================================================================ A - offline
region(360, 158, 1730, 298, "A", "Offline  ·  data engineering, knowledge-base build, indexing and model training", "#7c3aed")
ty = 236
tile(470, ty, "2", "Data engineering", ["pandas ETL · 8 quality gates", "SQLite warehouse"], "workflow", "offline")
tile(690, ty, "3", "Dataset builder", ["50 patterns · 101 causes", "1,000-incident KB"], "layers", "offline")
tile(910, ty, "4", "Ingestion", ["Pydantic validation", "PII + secret masking"], "shield-check", "offline")
group(1030, 200, 610, 236, "Indexing & training")
tile(1130, ty, "5a", "Embeddings", ["bge-small-en-v1.5"], "binary", "offline")
tile(1335, ty, "5b", "BM25 index", ["error-code aware"], "text-search", "offline")
tile(1540, ty, "5c", "ML training", ["triage · ETA · SLA", "answer selector"], "brain-circuit", "offline")
group(1690, 200, 380, 236, "Knowledge stores")
tile(1790, ty, "6", "Vector store", ["ChromaDB"], "database", "store")
tile(1970, ty, "6", "Index & models", ["BM25 · joblib models"], "hard-drive", "store")
my = ty + TILE / 2
line([(298, 250), (390, 250), (390, my), (470 - 37, my)], "raw data", at=0)
line([(470 + 37, my), (690 - 37, my)])
line([(690 + 37, my), (910 - 37, my)], "1,000 rows", dy=-9)
line([(910 + 37, my), (1030, my)])
line([(1640, my), (1690, my)])

# ================================================================ B - online query service
region(360, 486, 1730, 452, "B", "Online  ·  query service: question → hybrid search → grounded, cited answer", "#059669")
r1 = 552
tile(470, r1, "8", "Next.js web app", ["role-aware pages", "Rex chat panel"], "monitor", "user")
tile(650, r1, "9", "FastAPI", ["JWT roles · rate limit", "audit · /metrics"], "server", "online")
tile(830, r1, "10", "Input guardrails", ["injection refusal", "PII masking"], "shield-alert", "guard")
group(930, 520, 820, 186, "Hybrid search")
tile(1025, r1, "11", "Query understanding", ["self-query filters", "query expansion"], "sparkles", "online")
tile(1225, r1, "12", "Hybrid retrieval", ["BM25 ∥ dense vectors"], "search", "online")
tile(1435, r1, "13", "Fusion & rerank", ["RRF · cross-encoder"], "list-ordered", "online")
tile(1650, r1, "14", "Confidence gate", ["< 0.40 → refuse"], "gauge", "guard")
m1 = r1 + TILE / 2
line([(250, 680), (400, 680), (400, m1), (470 - 37, m1)], "HTTPS · sign-in", at=0, dy=-8)
line([(470 + 37, m1), (650 - 37, m1)])
line([(650 + 37, m1), (830 - 37, m1)])
line([(830 + 37, m1), (930, m1)])
r2 = 778
group(1350, 746, 720, 178, "Grounded answer")
tile(1990, r2, "15", "Grounded resolver", ["every step cites INC-ids"], "file-check", "ai")
tile(1740, r2, "16", "LLM gateway", ["cache → gateway → OpenRouter", "→ ML answer selector"], "waypoints", "ai")
tile(1480, r2, "17", "Validation", ["citations · risky steps", "fix accuracy"], "badge-check", "guard")
tile(1170, r2, "18", "Triage & prediction", ["category · P1-P4 · team", "SLA risk · ETA"], "tags", "online")
tile(870, r2, "19", "Response", ["ranked incidents + cited fix", "triage · validation badges"], "message-square-text", "user")
m2 = r2 + TILE / 2
line([(1750, m1), (1990, m1), (1990, r2 - 12)], "top evidence", at=0, dy=-8)
line([(1990 - 37, m2), (1740 + 37, m2)])
line([(1740 - 37, m2), (1480 + 37, m2)])
line([(1350, m2), (1170 + 37, m2)])
line([(1170 - 37, m2), (870 + 37, m2)])
line([(870 - 37, m2), (400, m2), (400, 760), (250, 760)], "cited answer", at=0, dy=-8)
# stores feed the search; the LLM gateway calls the external providers
line([(1880, 436), (1880, 470), (1225, 470), (1225, r1 - 12)], "indexes + models (hot re-index)", at=1, dy=-7)
line([(1740, r2 - 10), (1740, 730), (2110, 730), (2110, 706), (2152, 706)], "L1 / L2 LLM calls", at=1, dy=-7)

# ================================================================ C - workflow & enterprise
region(360, 968, 1730, 236, "C", "Workflow & enterprise  ·  agents, tickets, knowledge governance, operational data", "#4f46e5")
r3 = 1030
tile(610, r3, "20", "Agent workflow", ["LangGraph + A2A · 9 agents"], "git-fork", "agent")
tile(870, r3, "21", "Tickets & escalation", ["L1 → L2 → L3 · SLA timers"], "ticket", "agent")
tile(1090, r3, "22", "Knowledge governance", ["curator agent · admin approval"], "book-check", "agent")
tile(1300, r3, "23", "Continuous improvement", ["feedback · knowledge gaps"], "refresh-cw", "agent")
group(1430, 1000, 640, 186, "Operational data & integrations")
tile(1540, r3, "24", "Operational DB", ["SQLAlchemy ORM · Alembic"], "database", "store")
tile(1760, r3, "24", "MCP server", ["6 tools (JSON-RPC)"], "plug", "store")
tile(1970, r3, "24", "LangChain", ["retriever + tools"], "boxes", "store")
m3 = r3 + TILE / 2
line([(870 - 37, m3), (610 + 37, m3)], "escalate", dy=-9)
line([(870 + 37, m3), (1090 - 37, m3)], "resolved", dy=-9)
line([(1090 + 37, m3), (1300 - 37, m3)])
line([(870, r2 + TILE + 60), (870, r3 - 12)], "create ticket", dx=10, dy=-36, anchor="start")
line([(250, 1045), (345, 1045), (345, 953), (1760, 953), (1760, r3 - 12)], "tools over MCP (JSON-RPC)", at=2, dx=260, dy=-4, dashed=True)

# ================================================================ D - streaming, analytics, Rex
region(360, 1234, 1730, 262, "D", "Streaming  ·  Kafka events, consumers, warehouse analytics and the Rex chatbot", "#db2777")
r4 = 1296
tile(470, r4, "25", "Kafka event bus", ["topics keyed by ticket", "or local event log"], "radio-tower", "stream")
tile(720, r4, "26", "Consumer groups", ["major-incident · SLA alerts", "warehouse sink"], "cog", "stream")
tile(975, r4, "27", "Warehouse analytics", ["46,606 tickets · SQL ×13", "Insights page"], "chart-column", "offline")
group(1330, 1266, 520, 214, "Rex - the troubleshooting chatbot")
tile(1450, r4, "28", "Rex", ["Bayesian causes · questions", "cited steps · handoff"], "bot", "agent")
tile(1700, r4, "", "Conversations", ["stored with the ticket", "L1 → L2 → L3 → admin"], "message-square-text", "store")
m4 = r4 + TILE / 2
line([(470 + 37, m4), (720 - 37, m4)], "consume", dy=-9)
line([(720 + 37, m4), (975 - 37, m4)], "sink", dy=-9)
line([(1450 + 37, m4), (1700 - 37, m4)])
line([(870, r3 + TILE + 44), (870, 1219), (470, 1219), (470, r4 - 12)], "domain events", at=1, dy=-5, dashed=True, color="#db2777")
line([(2090, 1380), (2152, 1380)], "traces", dy=-9, dashed=True)

# ================================================================ legend
ly = 1548
text(330, ly + 4, "Legend", size=13.5, weight=700, color=INK, anchor="start")
x = 400
for k, lbl in LEGEND:
    svg.append(f'<rect x="{x}" y="{ly - 11}" width="18" height="18" rx="4" fill="{KIND[k]}"/>')
    text(x + 26, ly + 4, lbl, size=12.5, anchor="start")
    x += 26 + 7.1 * len(lbl) + 26
svg.append(f'<path d="M{x} {ly - 2} H{x + 34}" stroke="#475569" stroke-width="1.6" marker-end="url(#arrow)"/>')
text(x + 42, ly + 4, "request / data flow", size=12.5, anchor="start")
x += 42 + 7.1 * 19 + 26
svg.append(f'<path d="M{x} {ly - 2} H{x + 34}" stroke="#475569" stroke-width="1.6" stroke-dasharray="6 5" marker-end="url(#arrow)"/>')
text(x + 42, ly + 4, "events · traces · integrations", size=12.5, anchor="start")

# ================================================================ assemble
icons = load_icons(ICONS_USED)
for idx, name, x, y, size, color, sw in ICON_CALLS:
    s = size / 24
    parts = []
    for tag, attrs in icons.get(name, []):
        parts.append(f"<{tag} " + " ".join(f'{k.replace("_", "-")}="{esc(v)}"' for k, v in attrs.items()) + "/>")
    svg[idx] = (f'<g transform="translate({x:.1f},{y:.1f}) scale({s:.4f})" fill="none" stroke="{color}" stroke-width="{sw / s * s:.2f}" '
                f'stroke-linecap="round" stroke-linejoin="round">{"".join(parts)}</g>')

doc = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}">
<defs>
  <linearGradient id="logo" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#6366f1"/><stop offset="1" stop-color="#22d3ee"/></linearGradient>
  <linearGradient id="sheen" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ffffff" stop-opacity="0.18"/><stop offset="1" stop-color="#000000" stop-opacity="0.10"/></linearGradient>
  <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#475569"/></marker>
</defs>
<rect width="{W}" height="{H}" fill="#ffffff"/>
{chr(10).join(svg)}
</svg>'''

OUT.mkdir(exist_ok=True)
svg_path = OUT / "architecture.svg"
svg_path.write_text(doc, encoding="utf-8")

# ---------------------------------------------------------------- rasterise (sharp) + PDF (reportlab)
png, jpeg = OUT / "architecture.png", OUT / "architecture.jpeg"
js = ("const s=require('sharp');const [src,png,jpg]=process.argv.slice(1);"
      "(async()=>{await s(src,{density:144}).png({compressionLevel:9}).toFile(png);"
      "await s(src,{density:144}).flatten({background:'#ffffff'}).jpeg({quality:92,mozjpeg:true}).toFile(jpg);})()"
      ".catch(e=>{console.error(e);process.exit(1)});")
subprocess.run(["node", "-e", js, str(svg_path), str(png), str(jpeg)], cwd=ROOT / "web", check=True)

from reportlab.lib.units import mm  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402

pdf_w = 420 * mm                                  # A3 landscape width, height follows the diagram's aspect ratio
pdf_h = pdf_w * H / W
c = canvas.Canvas(str(OUT / "architecture.pdf"), pagesize=(pdf_w, pdf_h))
c.setTitle("ResolveX - System Architecture")
c.drawImage(str(png), 0, 0, width=pdf_w, height=pdf_h)
c.save()
print("written:", [str(p) for p in (svg_path, png, jpeg, OUT / "architecture.pdf")])
