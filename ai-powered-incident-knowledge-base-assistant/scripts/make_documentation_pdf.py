# ruff: noqa: E501  (long lines are prose shown in the PDF)
"""Build the ResolveX PDFs from the project's Markdown documents (so they always match the docs):

  docs/ResolveX_Documentation.pdf   complete documentation (README, design, data, AI, models, streaming, evaluation, API,
                                    SETUP, RUN_GUIDE, TESTING_GUIDE)
  docs/ResolveX_Testing_Guide.pdf   the testing guide on its own (TESTING_GUIDE.md), for testers

Usage: python scripts/make_documentation_pdf.py            (both)
       python scripts/make_documentation_pdf.py testing    (only the testing guide)
"""
import datetime as dt
import html
import re
import sys
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Frame,
    Image,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.platypus.tableofcontents import TableOfContents

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "ResolveX_Documentation.pdf"
TESTING_OUT = ROOT / "docs" / "ResolveX_Testing_Guide.pdf"
DIAGRAM = ROOT / "docs" / "architecture.png"

# ---------------------------------------------------------------- fonts (Segoe UI on Windows, Helvetica elsewhere)
FONTS = Path("C:/Windows/Fonts")
try:
    for name, file in [("Body", "segoeui.ttf"), ("Body-Bold", "segoeuib.ttf"), ("Body-Italic", "segoeuii.ttf"),
                       ("Body-BoldItalic", "segoeuiz.ttf"), ("Sym", "seguisym.ttf"), ("Mono", "consola.ttf")]:
        pdfmetrics.registerFont(TTFont(name, str(FONTS / file)))
    pdfmetrics.registerFontFamily("Body", normal="Body", bold="Body-Bold", italic="Body-Italic", boldItalic="Body-BoldItalic")
    BODY, BOLD, MONO, SYM = "Body", "Body-Bold", "Mono", "Sym"
    BODY_CMAP = pdfmetrics.getFont(BODY).face.charToGlyph
    SYM_CMAP = pdfmetrics.getFont(SYM).face.charToGlyph
except Exception:  # noqa: BLE001 - non-Windows fallback
    BODY, BOLD, MONO, SYM = "Helvetica", "Helvetica-Bold", "Courier", None
    BODY_CMAP, SYM_CMAP = None, {}

INK, INK2, MUTED = colors.HexColor("#0f172a"), colors.HexColor("#475569"), colors.HexColor("#8591a7")
ACCENT, ACCENT_SOFT, LINE = colors.HexColor("#4f46e5"), colors.HexColor("#eef0ff"), colors.HexColor("#e2e6ef")
NAVY, CYAN, CODE_BG = colors.HexColor("#0f172a"), colors.HexColor("#22d3ee"), colors.HexColor("#f4f6fb")

S = {
    "cover_title": ParagraphStyle("ct", fontName=BOLD, fontSize=38, leading=44, textColor=colors.white),
    "cover_sub": ParagraphStyle("cs", fontName=BODY, fontSize=15, leading=21, textColor=colors.HexColor("#c7d2fe")),
    "cover_small": ParagraphStyle("csm", fontName=BODY, fontSize=10, leading=15, textColor=colors.HexColor("#94a3b8")),
    "h1": ParagraphStyle("h1", fontName=BOLD, fontSize=21, leading=26, textColor=ACCENT, spaceAfter=10),
    "h2": ParagraphStyle("h2", fontName=BOLD, fontSize=13.5, leading=18, textColor=INK, spaceBefore=12, spaceAfter=5),
    "fh2": ParagraphStyle("fh2", fontName=BOLD, fontSize=13.5, leading=18, textColor=INK, spaceBefore=12, spaceAfter=5),
    "h3": ParagraphStyle("h3", fontName=BOLD, fontSize=11.2, leading=15, textColor=INK, spaceBefore=9, spaceAfter=3),
    "h4": ParagraphStyle("h4", fontName=BOLD, fontSize=10, leading=14, textColor=INK2, spaceBefore=6, spaceAfter=2),
    "body": ParagraphStyle("body", fontName=BODY, fontSize=9.4, leading=13.6, textColor=INK, spaceAfter=4.5),
    "lead": ParagraphStyle("lead", fontName=BODY, fontSize=10.5, leading=15.5, textColor=INK2, spaceAfter=8),
    "quote": ParagraphStyle("quote", fontName=BODY, fontSize=9, leading=13, textColor=INK2),
    "cell": ParagraphStyle("cell", fontName=BODY, fontSize=7.9, leading=10.6, textColor=INK),
    "cellh": ParagraphStyle("cellh", fontName=BOLD, fontSize=7.9, leading=10.6, textColor=INK),
    "code": ParagraphStyle("code", fontName=MONO, fontSize=7.8, leading=10.4, textColor=INK),
    "toc1": ParagraphStyle("toc1", fontName=BOLD, fontSize=10.5, leading=16, textColor=INK),
    "toc2": ParagraphStyle("toc2", fontName=BODY, fontSize=9, leading=12.5, leftIndent=14, textColor=INK2),
}
W = 170 * mm  # portrait frame width


# ---------------------------------------------------------------- inline markdown -> reportlab markup
EMOJI_TEXT = {"\U0001F9E9": "", "\ufe0f": ""}


def glyphs(text: str) -> str:
    """Wrap characters the body font lacks in the symbol font (✅ ❌ ☐ ⏭ ⬆ …)."""
    if BODY_CMAP is None:
        return text.encode("ascii", "replace").decode()
    out = []
    for ch in text:
        ch = EMOJI_TEXT.get(ch, ch)
        if not ch or ord(ch) < 128 or ord(ch) in BODY_CMAP:
            out.append(ch)
        elif ord(ch) in SYM_CMAP:
            out.append(f'<font name="{SYM}">{ch}</font>')
    return "".join(out)


def inline(md: str) -> str:
    stash: list[str] = []

    def keep(s: str) -> str:
        stash.append(s)
        return f"\x00{len(stash) - 1}\x00"

    md = re.sub(r"\\([|<>*_`\[\]#])", lambda m: keep(html.escape(m.group(1))), md)                       # \| \< …
    md = re.sub(r"`([^`]+)`", lambda m: keep(f'<font name="{MONO}" size="8.3" color="#3730a3">{glyphs(html.escape(m.group(1)))}</font>'), md)
    md = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", md)                                                          # images: placed separately
    md = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", lambda m: keep(f'<a href="{html.escape(m.group(2))}" color="#4f46e5">{glyphs(html.escape(m.group(1)))}</a>'), md)
    md = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", lambda m: keep(f'<font color="#4f46e5">{glyphs(html.escape(m.group(1)))}</font>'), md)
    md = re.sub(r"(https?://[^\s)|]+)", lambda m: keep(f'<a href="{html.escape(m.group(1))}" color="#4f46e5">{html.escape(m.group(1))}</a>'), md)
    md = glyphs(html.escape(md, quote=False))
    md = re.sub(r"\*\*\*(.+?)\*\*\*", r"<b><i>\1</i></b>", md)
    md = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", md)
    md = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", md)
    return re.sub(r"\x00(\d+)\x00", lambda m: stash[int(m.group(1))], md)


def Para(text: str, style, **kw) -> Paragraph:
    """Paragraph that falls back to plain text if the markup is malformed."""
    try:
        return Paragraph(text, style, **kw)
    except ValueError:
        plain = html.escape(html.unescape(re.sub(r"<[^>]+>", "", text)), quote=False)
        print("  (plain-text fallback):", plain[:80].encode("ascii", "replace").decode())
        return Paragraph(plain, style, **kw)


# ---------------------------------------------------------------- block markdown -> flowables
def md_table(lines: list[str]) -> list:
    def cells(line: str) -> list[str]:
        line = line.strip().strip("|")
        return [c.strip() for c in re.split(r"(?<!\\)\|", line)]

    rows = [cells(line) for line in lines if not re.match(r"^\s*\|?[\s:|-]+\|?\s*$", line)]
    n = max(len(r) for r in rows)
    rows = [r + [""] * (n - len(r)) for r in rows]
    raw = [max(min(len(re.sub(r"[*`\\]", "", r[i])), 70) for r in rows) for i in range(n)]
    weights = [max(w, 5) ** 0.8 for w in raw]
    widths = [W * w / sum(weights) for w in weights]
    # never break a word: each column is at least as wide as its longest word (code words use the mono font)
    def word_w(cell: str) -> float:
        best = 0.0
        for code in re.findall(r"`([^`]+)`", cell):
            best = max([best] + [pdfmetrics.stringWidth(w, MONO, 8.3) for w in code.split()])
        plain = re.sub(r"`[^`]+`|[*\\]", " ", cell)
        return max([best] + [pdfmetrics.stringWidth(w, BOLD, 7.9) for w in plain.split()])
    need = [min(max(word_w(r[i]) for r in rows) + 9, W * 0.45) for i in range(n)]
    for _ in range(3):
        widths = [max(x, nd, 9 * mm) for x, nd in zip(widths, need)]
        extra = sum(widths) - W
        if extra <= 0.5:
            break
        slack = [max(x - nd, 0) for x, nd in zip(widths, need)]  # shrink only the columns that have room
        total = sum(slack) or 1
        widths = [x - extra * sl / total for x, sl in zip(widths, slack)]
    widths = [x * W / sum(widths) for x in widths]
    data = [[Para(inline(c), S["cellh" if i == 0 else "cell"]) for c in r] for i, r in enumerate(rows)]
    t = Table(data, colWidths=widths, repeatRows=1)
    style = [("GRID", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("BACKGROUND", (0, 0), (-1, 0), ACCENT_SOFT),
             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
             ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]
    style += [("BACKGROUND", (0, r), (-1, r), colors.HexColor("#fafbfd")) for r in range(2, len(rows), 2)]
    t.setStyle(TableStyle(style))
    return [t, Spacer(1, 7)]


def md_code(lines: list[str]) -> list:
    text = "<br/>".join(glyphs(html.escape(line, quote=False)).replace("  ", "&nbsp;&nbsp;") or "&nbsp;" for line in lines)
    t = Table([[Paragraph(text, S["code"])]], colWidths=[W])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), CODE_BG), ("BOX", (0, 0), (-1, -1), 0.4, LINE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                           ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return [t, Spacer(1, 6)]


def md_quote(lines: list[str]) -> list:
    p = Paragraph("<br/>".join(inline(re.sub(r"^>\s?", "", line)) for line in lines), S["quote"])
    t = Table([[p]], colWidths=[W])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), ACCENT_SOFT), ("LINEBEFORE", (0, 0), (0, -1), 2.2, ACCENT),
                           ("LEFTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return [t, Spacer(1, 6)]


def render(md: str, shift: int = 0, allow_h1: bool = False) -> list:
    """Markdown text -> flowables. `shift` moves heading levels (## -> h2 + shift); `allow_h1` lets them reach h1."""
    out: list = []
    lines = md.splitlines()
    i, para = 0, []

    def flush():
        if para:
            out.append(Para(inline(" ".join(x.strip() for x in para)), S["body"]))
            para.clear()

    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if s.startswith("```"):
            flush()
            j = i + 1
            while j < len(lines) and not lines[j].strip().startswith("```"):
                j += 1
            out += md_code(lines[i + 1:j])
            i = j + 1
            continue
        if s.startswith("|"):
            flush()
            j = i
            while j < len(lines) and lines[j].strip().startswith("|"):
                j += 1
            out += md_table(lines[i:j])
            i = j
            continue
        if s.startswith(">"):
            flush()
            j = i
            while j < len(lines) and lines[j].strip().startswith(">"):
                j += 1
            out += md_quote([x.strip() for x in lines[i:j]])
            i = j
            continue
        m = re.match(r"^(#{1,6})\s+(.*)", s)
        if m:
            flush()
            level = min(len(m.group(1)) + shift, 4)
            text = re.sub(r"\s*\{#.*\}$", "", m.group(2))
            if level <= 1:
                level = 1 if allow_h1 else 2
            out.append(CondPageBreak(70 * mm if level == 1 else 30 * mm))
            out.append(Para(inline(text), S[f"h{level}"]))
            i += 1
            continue
        if re.match(r"^(-{3,}|\*{3,})$", s):
            flush()
            out.append(Spacer(1, 4))
            i += 1
            continue
        m = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)", line)
        if m:
            flush()
            indent = len(m.group(1).replace("\t", "  ")) // 2
            text = m.group(3)
            j = i + 1
            while j < len(lines) and lines[j].strip() and not re.match(r"^\s*([-*]|\d+\.)\s+", lines[j]) \
                    and lines[j].startswith(" ") and not lines[j].strip().startswith(("|", "```")):
                text += " " + lines[j].strip()
                j += 1
            bullet = "•" if m.group(2) in "-*" else m.group(2)
            style = ParagraphStyle("li", parent=S["body"], leftIndent=13 + 13 * indent, bulletIndent=3 + 13 * indent, spaceAfter=1.8)
            out.append(Para(inline(text), style, bulletText=bullet))
            i = j
            continue
        if not s:
            flush()
            i += 1
            continue
        para.append(line)
        i += 1
    flush()
    return out


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def body_of(md: str) -> str:
    """Drop the document's own '# Title' line (the chapter title replaces it)."""
    return re.sub(r"\A\s*#\s[^\n]*\n", "", md, count=1)


def sections(md: str, wanted: list[str], level: str = "##") -> str:
    """Keep only the `##` sections whose heading starts with one of `wanted`."""
    parts = re.split(rf"(?m)^(?={level}\s)", md)
    keep = [p for p in parts if any(p[len(level):].strip().startswith(w) for w in wanted)]
    return "\n".join(keep)


def drop_sections(md: str, unwanted: list[str], level: str = "##") -> str:
    parts = re.split(rf"(?m)^(?={level}\s)", md)
    return "\n".join(p for p in parts if not any(p[len(level):].strip().startswith(w) for w in unwanted))


# ---------------------------------------------------------------- document
class Doc(BaseDocTemplate):
    header = "Complete Project Documentation"

    def afterFlowable(self, f):
        if isinstance(f, Paragraph) and f.style.name in ("h1", "h2"):
            text = re.sub(r"<[^>]+>", "", f.getPlainText())
            key = f"s{id(f)}"
            self.canv.bookmarkPage(key)
            level = 0 if f.style.name == "h1" else 1
            self.canv.addOutlineEntry(text, key, level=level, closed=level > 0)
            self.notify("TOCEntry", (level, text, self.page, key))


def cover_page(story: list, title: str, topics: str) -> None:
    story.append(Spacer(1, 62 * mm))
    story.append(Paragraph('Resolve<font color="#67e8f9">X</font>', S["cover_title"]))
    story.append(Spacer(1, 4))
    story.append(Paragraph("AI-Powered Incident Knowledge Base Assistant", S["cover_sub"]))
    story.append(Spacer(1, 3))
    story.append(Paragraph(title, ParagraphStyle("c3", parent=S["cover_sub"], fontName=BOLD, textColor=colors.white)))
    story.append(Spacer(1, 16 * mm))
    story.append(Paragraph(topics, S["cover_small"]))
    story.append(Spacer(1, 50 * mm))
    story.append(Paragraph(f"Prodapt capstone, Project 1 · Version 1.0 · {dt.date.today():%d %B %Y}<br/>"
                           "Repository: github.com/joel2995/AI-Powered-Incident-Knowledge-Base-Assistant", S["cover_small"]))
    story.append(NextPageTemplate("portrait"))
    story.append(PageBreak())


def contents(story: list) -> None:
    story.append(Paragraph("Contents", S["fh2"]))
    toc = TableOfContents()
    toc.levelStyles = [S["toc1"], S["toc2"]]
    toc.dotsMinLevel = 0
    story.append(toc)


# ---------------------------------------------------------------- page templates
def cover(canvas, doc):
    canvas.saveState()
    w, h = A4
    canvas.setFillColor(NAVY)
    canvas.rect(0, 0, w, h, fill=1, stroke=0)
    canvas.setFillColor(colors.HexColor("#1e293b"))
    canvas.rect(0, 0, w, 58 * mm, fill=1, stroke=0)
    # logo: rounded tile with an indigo -> cyan gradient and a white check
    x, y, s = 20 * mm, h - 48 * mm, 22 * mm
    canvas.saveState()
    clip = canvas.beginPath()
    clip.roundRect(x, y, s, s, 5 * mm)
    canvas.clipPath(clip, stroke=0, fill=0)
    canvas.linearGradient(x, y + s, x + s, y, (colors.HexColor("#6366f1"), colors.HexColor("#22d3ee")), extend=False)
    canvas.restoreState()
    canvas.setStrokeColor(colors.white)
    canvas.setLineWidth(2.6)
    canvas.setLineCap(1)
    canvas.setLineJoin(1)
    p = canvas.beginPath()
    p.moveTo(x + 6 * mm, y + 11 * mm)
    p.lineTo(x + 9.8 * mm, y + 7 * mm)
    p.lineTo(x + 16.5 * mm, y + 15 * mm)
    canvas.drawPath(p, stroke=1, fill=0)
    canvas.setFillColor(CYAN)
    canvas.rect(20 * mm, h - 58 * mm, 30 * mm, 1.2 * mm, fill=1, stroke=0)
    canvas.restoreState()


def page(canvas, doc):
    canvas.saveState()
    w, h = canvas._pagesize
    canvas.setFillColor(NAVY)
    canvas.rect(0, h - 7 * mm, w, 7 * mm, fill=1, stroke=0)
    canvas.setFont(BOLD, 8)
    canvas.setFillColor(colors.white)
    canvas.drawString(18 * mm, h - 4.8 * mm, "ResolveX")
    canvas.setFont(BODY, 8)
    canvas.setFillColor(colors.HexColor("#94a3b8"))
    canvas.drawRightString(w - 18 * mm, h - 4.8 * mm, doc.header)
    canvas.setFillColor(MUTED)
    canvas.drawString(18 * mm, 9 * mm, "ResolveX - AI-Powered Incident Knowledge Base Assistant")
    canvas.drawRightString(w - 18 * mm, 9 * mm, f"Page {doc.page}")
    canvas.setStrokeColor(LINE)
    canvas.line(18 * mm, 12.5 * mm, w - 18 * mm, 12.5 * mm)
    canvas.restoreState()


def write(path: Path, story: list, header: str, title: str, subject: str) -> None:
    pw, ph = A4
    lw, lh = landscape(A4)
    doc = Doc(str(path), pagesize=A4, title=title, author="ResolveX project", subject=subject)
    doc.header = header
    doc.addPageTemplates([
        PageTemplate("cover", [Frame(20 * mm, 20 * mm, pw - 40 * mm, ph - 40 * mm, id="c")], onPage=cover, pagesize=A4),
        PageTemplate("portrait", [Frame(20 * mm, 17 * mm, pw - 40 * mm, ph - 30 * mm, id="p")], onPage=page, pagesize=A4),
        PageTemplate("landscape", [Frame(14 * mm, 15 * mm, lw - 28 * mm, lh - 26 * mm, id="l")], onPage=page, pagesize=landscape(A4)),
    ])
    doc.multiBuild(story)
    print(f"written {path}  ({doc.page} pages)")


# ---------------------------------------------------------------- 1. complete documentation
def build_documentation() -> None:
    story: list = []
    n = [0]

    def chapter(title: str, intro: str | None = None):
        n[0] += 1
        story.append(PageBreak())
        story.append(Paragraph(f"{n[0]}. {title}", S["h1"]))
        if intro:
            story.append(Paragraph(inline(intro), S["lead"]))

    cover_page(story, "Complete Project Documentation",
               "Overview · Architecture and design · Data · AI components · Models · Streaming and analytics · Evaluation · "
               "API · Setup · Operations · Testing")
    story.append(Paragraph("About this document", S["fh2"]))
    story += render("""This PDF is the complete documentation of **ResolveX**, the AI-Powered Incident Knowledge Base Assistant, and its troubleshooting
chatbot **Rex**. It is generated from the project's Markdown documents by `scripts/make_documentation_pdf.py`, so it always matches them.
The testing guide is also available on its own: `docs/ResolveX_Testing_Guide.pdf`.

| Chapter | Source | Audience |
|---|---|---|
| 1 Project overview | README.md | Everyone |
| 2 Architecture and design | docs/architecture.png, docs/design.md | Reviewers, developers |
| 3 Data preparation | docs/data_preparation.md | Data / ML |
| 4 AI components and Rex | docs/ai_components.md | Developers |
| 5 Models | docs/model_selection.md, docs/model_card.md | Data / ML |
| 6 Streaming and analytics | docs/streaming_and_analytics.md | Data engineering |
| 7 Evaluation | docs/evaluation.md | Reviewers |
| 8 API reference | docs/api.md | Integrators |
| 9 Setup guide | SETUP.md | New users |
| 10 Operations guide | RUN_GUIDE.md | Operators, admins |
| 11 Testing guide | TESTING_GUIDE.md | Testers |
| Appendix | README.md (structure, configuration, data) | Developers |
""")
    contents(story)
    readme = read("README.md")

    chapter("Project overview", "ResolveX helps IT-support teams resolve recurring incidents in minutes: cited fixes from past incidents, triage, "
            "L1 → L2 → L3 escalation with complete handoffs, the Rex troubleshooting chatbot, and knowledge that grows from every solved ticket.")
    story += render(sections(readme, ["1.", "2.", "3.", "4.", "5.", "6.", "7."]))

    story.append(NextPageTemplate("landscape"))
    chapter("Architecture and design", "How data flows from the provided dataset to the response to a user's query (lanes A-D). "
            "The design sections that follow explain each decision and the alternatives considered.")
    if DIAGRAM.exists():
        img = Image(str(DIAGRAM))
        lw, lh = landscape(A4)
        scale = min((lw - 28 * mm) / img.imageWidth, (lh - 70 * mm) / img.imageHeight)
        img.drawWidth, img.drawHeight = img.imageWidth * scale, img.imageHeight * scale
        story.append(img)
    story.append(NextPageTemplate("portrait"))
    story.append(PageBreak())
    story += render(body_of(read("docs/design.md")))

    for title, path in [("Data preparation", "docs/data_preparation.md"), ("AI components and Rex", "docs/ai_components.md"),
                        ("Models", "docs/model_selection.md")]:
        chapter(title)
        story += render(body_of(read(path)))
    story.append(Paragraph("Model card", S["h2"]))
    story += render(body_of(read("docs/model_card.md")), shift=1)
    for title, path in [("Streaming and analytics", "docs/streaming_and_analytics.md"), ("Evaluation", "docs/evaluation.md"),
                        ("API reference", "docs/api.md")]:
        chapter(title)
        story += render(body_of(read(path)))

    chapter("Setup guide", "From a fresh machine to a running application, for a new user.")
    story += render(body_of(read("SETUP.md")))
    chapter("Operations guide", "Roles and escalation, configuration, MCP, evaluation, Kafka and LangSmith.")
    story += render(drop_sections(body_of(read("RUN_GUIDE.md")), ["3.", "4.", "5.", "10."]))
    chapter("Testing guide", "Every feature with the exact input and the expected result, including Rex for L1, L2, L3 and admins.")
    story += render(drop_sections(body_of(read("TESTING_GUIDE.md")), ["Contents"]))

    story.append(PageBreak())
    story.append(Paragraph("Appendix: project structure, configuration and data", S["h1"]))
    story += render(sections(readme, ["10.", "11.", "12.", "13.", "14.", "Acknowledgements"]))
    write(OUT, story, "Complete Project Documentation", "ResolveX - Complete Project Documentation",
          "AI-Powered Incident Knowledge Base Assistant: architecture, design, data, AI, evaluation, API, setup, operations, testing")


# ---------------------------------------------------------------- 2. testing guide on its own
def build_testing_guide() -> None:
    story: list = []
    cover_page(story, "Testing Guide - check every feature",
               "30-minute tour · Sign-in and roles · Ask and Resolve · 30 plain-English questions · Tickets and escalation · "
               "Rex chatbot script · Knowledge base · Admin · LLM gateway and fallback · MCP · API · Database · Kafka · LangSmith · LangGraph")
    md = body_of(read("TESTING_GUIDE.md"))
    intro, rest = md.split("\n## ", 1)
    story.append(Paragraph("How to use this guide", S["fh2"]))
    story += render(intro)
    story += render("""- Every check gives the **exact input** (in `code` font - copy it as is) and the **result to expect**. Tick ☐ when it matches.
- Accounts: `l1.engineer`, `l2.engineer`, `l3.engineer` and `admin` (passwords in your `.env`). Commands run in PowerShell from the
  project root with the virtual environment active, unless marked **(Git Bash)**.
- Source: `TESTING_GUIDE.md` in the repository (this PDF is generated from it by `scripts/make_documentation_pdf.py`).""")
    contents(story)
    story.append(PageBreak())
    story += render(drop_sections("## " + rest, ["Contents"]), shift=-1, allow_h1=True)
    write(TESTING_OUT, story, "Testing Guide", "ResolveX - Testing Guide",
          "Step-by-step test plan for every feature of ResolveX, with plain-English inputs and expected results")


if __name__ == "__main__":
    if "testing" not in sys.argv[1:]:
        build_documentation()
    build_testing_guide()
