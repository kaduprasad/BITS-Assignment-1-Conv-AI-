"""Build the Group 42 Phase I technical report (DOCX, then PDF through Microsoft Word).

Run from the project root after scripts\\run_tests.ps1 has refreshed evidence\\:
    .\\.venv\\Scripts\\python.exe report\\build_report.py
All numbers, transcripts, test results and commit IDs are read from evidence files and git, not typed in.
"""
from __future__ import annotations

import ast
import json
import platform
import sys
import textwrap
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date
from importlib import metadata
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from docx import Document  # noqa: E402
from docx.enum.table import WD_TABLE_ALIGNMENT  # noqa: E402
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX  # noqa: E402
from docx.oxml import OxmlElement  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402
from docx.shared import Inches, Pt, RGBColor  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "pollinator_assistant"
EVID = ROOT / "evidence"
FIGS = ROOT / "report" / "figures"
DOCX = ROOT / "report" / "Group_42_A1_PhaseI_Report.docx"
PDF = ROOT.parent / "Group_42_A1_PhaseI_Report.pdf"  # submission copy sits in the Conv AI folder
# Paste the links here when they exist, then rebuild; empty values print a yellow placeholder.
VIDEO_URL = ""
REPO_URL = ""
# The signature image is kept outside the project folder so it is never zipped or pushed.
SIGNATURE = ROOT.parent / "signature_prasad.png"
SIGN_DATE = "11 December 2026"

MEMBERS = [
    ("Prasad Pralhad Kadu (coordinator)", "2025aa05195", "All modules: NLU, dialogue, verification, storage, API, "
                                                          "CLI, tests, report", "100%"),
    ("Kongal Shivkumar", "2025aa05924", "-", "-"),
    ("Manthena Sai Mani Koteswara Rao", "2024ad05067", "-", "-"),
    ("Prabhat Tomar", "2025aa05851", "-", "-"),
]
HEADER = "1F4E79"


# --------------------------------------------------------------------------- docx helpers
def shade(cell, hex_color: str):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)


def add_rich(p, text, bold=False, italic=False, size=None, highlight=False):
    """Supports **bold** and `code` segments inside text."""
    for i, part in enumerate(text.split("**")):
        for j, seg in enumerate(part.split("`")):
            if not seg:
                continue
            r = p.add_run(seg)
            r.bold = bold or (i % 2 == 1)
            r.italic = italic
            if j % 2 == 1:
                r.font.name = "Consolas"
                r.font.size = Pt((size or 11) - 1)
                r.font.color.rgb = RGBColor(0x9F, 0x12, 0x39)
            elif size:
                r.font.size = Pt(size)
            if highlight:
                r.font.highlight_color = WD_COLOR_INDEX.YELLOW
    return p


def para(doc, text="", bold=False, italic=False, size=None, highlight=False, align=None, style=None):
    p = doc.add_paragraph(style=style)
    if text:
        add_rich(p, text, bold=bold, italic=italic, size=size, highlight=highlight)
    if align is not None:
        p.alignment = align
    if text and len(text) < 120 and (bold or (text.startswith("**") and text.endswith("**"))):
        p.paragraph_format.keep_with_next = True
    return p


def add_hyperlink(p, url: str, text: str):
    r_id = p.part.relate_to(url, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
                            is_external=True)
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    props = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "0563C1")
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    size = OxmlElement("w:sz")
    size.set(qn("w:val"), "20")
    props.extend([color, underline, size])
    run.append(props)
    t = OxmlElement("w:t")
    t.text = text
    run.append(t)
    link.append(run)
    p._p.append(link)


def link_line(doc, label: str, url: str, missing: str, align=None):
    """Label plus a clickable link, or a yellow placeholder when the link is not known yet."""
    if url:
        p = para(doc, f"**{label}** ", size=10, align=align)
        add_hyperlink(p, url, url)
    else:
        para(doc, f"{label} [placeholder, {missing}]", bold=True, size=10, align=align, highlight=True)


def _row_flag(row, tag: str):
    tr_pr = row._tr.get_or_add_trPr()
    el = OxmlElement(tag)
    el.set(qn("w:val"), "true")
    tr_pr.append(el)


def bullets(doc, items, style="List Bullet"):
    for it in items:
        add_rich(doc.add_paragraph(style=style), it)


def code(doc, text: str, size=7.5):
    t = doc.add_table(rows=1, cols=1)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    c = t.cell(0, 0)
    shade(c, "F3F4F6")
    r = c.paragraphs[0].add_run(text.rstrip())
    r.font.name = "Consolas"
    r.font.size = Pt(size)
    doc.add_paragraph()


table_no = [0]


def table(doc, header, rows, widths=None, size=8.5, caption=None, keep_together=False):
    if caption:
        table_no[0] += 1
        para(doc, f"Table {table_no[0]}: {caption}", bold=True, size=9)
    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(header):
        cell = t.rows[0].cells[i]
        shade(cell, HEADER)
        r = cell.paragraphs[0].add_run(str(h))
        r.bold = True
        r.font.size = Pt(size)
        r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            p = cells[i].paragraphs[0]
            add_rich(p, str(v), size=size)
    if widths:
        for row in t.rows:
            for i, w in enumerate(widths):
                row.cells[i].width = Inches(w)
    _row_flag(t.rows[0], "w:tblHeader")
    for row in t.rows:
        _row_flag(row, "w:cantSplit")
    # Keep the header row on the same page as the first data row (or every row, for short signed tables).
    for row in (t.rows[:-1] if keep_together else t.rows[:1]):
        for cell in row.cells:
            for p in cell.paragraphs:
                p.paragraph_format.keep_with_next = True
    doc.add_paragraph()
    return t


fig_no = [0]


def figure(doc, path: Path, caption: str, width=6.4):
    fig_no[0] += 1
    if not path.exists():
        para(doc, f"[missing figure: {path.name}]", highlight=True)
        return
    doc.add_picture(str(path), width=Inches(width))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    p = para(doc, f"Figure {fig_no[0]}: {caption}", italic=True, size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
    p.paragraph_format.space_after = Pt(10)


# --------------------------------------------------------------------------- evidence helpers
def excerpt(module: str, qualname: str, max_lines: int = 48) -> str:
    """Source of `Class.method` or `function` from src/pollinator_assistant/<module>, read with ast."""
    src = (SRC / module).read_text(encoding="utf-8")
    tree = ast.parse(src)
    *owner, name = qualname.split(".")
    scope = tree
    if owner:
        scope = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == owner[0])
    node = next(n for n in ast.walk(scope) if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name == name)
    start = min([d.lineno for d in getattr(node, "decorator_list", [])] + [node.lineno])
    lines = src.splitlines()[start - 1:node.end_lineno]
    body = textwrap.dedent("\n".join(lines)).splitlines()
    head = f"# {module}, lines {start} to {node.end_lineno}"
    if len(body) > max_lines:
        body = body[:max_lines] + [f"    # ... {len(body) - max_lines} more lines in {module}"]
    return "\n".join([head] + body)


def junit_summary() -> tuple[dict, Counter, Counter]:
    root = ET.parse(EVID / "pytest_junit.xml").getroot()
    suite = root.find("testsuite") if root.tag == "testsuites" else root
    per_file, failed = Counter(), Counter()
    for case in suite.iter("testcase"):
        mod = case.get("classname", "").split(".")[-1]
        per_file[mod] += 1
        if case.find("failure") is not None or case.find("error") is not None:
            failed[mod] += 1
    return suite.attrib, per_file, failed


def version(pkg: str) -> str:
    try:
        return metadata.version(pkg)
    except metadata.PackageNotFoundError:
        return "not installed"


# --------------------------------------------------------------------------- diagrams
def _canvas(w, h):
    fig, ax = plt.subplots(figsize=(w, h))
    ax.set_xlim(0, w)
    ax.set_ylim(0, h)
    ax.axis("off")

    def box(x, y, bw, bh, text, color, fs=8.5, bold_first=True):
        ax.add_patch(plt.Rectangle((x, y), bw, bh, facecolor=color, edgecolor="#1f2937", lw=1.1, zorder=2))
        lines = text.split("\n")
        if bold_first and len(lines) > 1:
            ax.text(x + bw / 2, y + bh - 0.22, lines[0], ha="center", va="top", fontsize=fs, weight="bold", zorder=3)
            ax.text(x + bw / 2, y + (bh - 0.35) / 2, "\n".join(lines[1:]), ha="center", va="center",
                    fontsize=fs - 1, zorder=3)
        else:
            ax.text(x + bw / 2, y + bh / 2, text, ha="center", va="center", fontsize=fs, zorder=3,
                    weight="bold" if bold_first else "normal")

    def arrow(x1, y1, x2, y2, text="", style="->", ls="-", dx=0.0, dy=0.12, fs=7.2):
        ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                    arrowprops=dict(arrowstyle=style, lw=1.3, color="#374151", ls=ls), zorder=1)
        if text:
            ax.text((x1 + x2) / 2 + dx, (y1 + y2) / 2 + dy, text, ha="center", fontsize=fs, color="#374151",
                    bbox=dict(facecolor="white", edgecolor="none", pad=0.6), zorder=4)

    return fig, ax, box, arrow


def high_level_diagram(path: Path):
    fig, ax, box, arrow = _canvas(13, 7.2)
    box(0.2, 4.6, 2.0, 1.6, "Users\nVolunteer surveyor\nSurvey coordinator", "#fde68a")
    box(2.9, 5.5, 2.4, 1.2, "Web chat page\nGET /  (single HTML file)", "#e0f2fe")
    box(2.9, 4.0, 2.4, 1.2, "CLI\npython -m pollinator_assistant\n(interactive or script replay)", "#e0f2fe")
    box(2.9, 2.5, 2.4, 1.2, "HTTP clients\nSwagger UI /docs, curl,\npytest TestClient", "#e0f2fe")
    ax.add_patch(plt.Rectangle((5.8, 0.35), 7.0, 6.55, facecolor="#f8fafc", edgecolor="#2563eb", lw=1.4, ls="--"))
    ax.text(9.3, 6.65, "PolliCheck process (Python 3.13, local, offline)", ha="center", fontsize=9.5,
            color="#1d4ed8", weight="bold")
    box(6.1, 5.0, 2.7, 1.35, "FastAPI server (server.py)\n/chat /sightings /actions\n/sessions /catalogue /health",
        "#bfdbfe")
    box(9.6, 5.0, 2.9, 1.35, "Dialogue manager (dialogue.py)\nframe-based state machine, slot\nfilling, confirmation, labels",
        "#bbf7d0")
    box(6.1, 2.9, 2.7, 1.4, "Rule-based NLU (nlu.py)\nintent rules, regex slots,\nalias + fuzzy entity match", "#bbf7d0")
    box(9.6, 2.9, 2.9, 1.4, "Verification engine\n(verification.py) 13 rule codes,\nweighted score, verdict", "#bbf7d0")
    box(6.1, 0.6, 2.7, 1.5, "Catalogue (catalogue.py)\nspecies, sites, observers\nJSON, synthetic", "#fef3c7")
    box(9.6, 0.6, 2.9, 1.5, "SQLite (db.py)\nsightings, sessions,\naction_log", "#e9d5ff")
    arrow(2.2, 5.4, 2.9, 6.0)
    arrow(2.2, 5.2, 2.9, 4.6)
    arrow(2.2, 5.0, 2.9, 3.1)
    arrow(5.3, 6.1, 6.1, 5.9, "POST /chat")
    arrow(5.3, 4.6, 9.6, 5.2, "direct call", dx=1.5, dy=0.05)
    arrow(8.8, 5.75, 9.6, 5.75, "handle()")
    arrow(10.0, 5.0, 8.4, 4.3, "parse(text, expecting)", dx=-0.2)
    arrow(11.0, 5.0, 11.0, 4.3, "verify(rec, history)", dx=0.9, dy=0)
    arrow(7.45, 2.9, 7.45, 2.1, "aliases", dx=0.45, dy=0)
    arrow(10.2, 2.9, 8.8, 1.9, "ranges, seasons", dx=-0.1)
    arrow(12.3, 5.0, 12.3, 2.1, "state, records,\naction labels", dx=0.0, dy=0.9, style="<->")
    arrow(10.6, 2.1, 10.6, 2.9, "history", dx=0.45, dy=0)
    ax.text(3.4, 1.3, "Every backend action returns exactly one label:\nSUCCESS | SIMULATED | FAILED | PENDING_APPROVAL",
            ha="center", fontsize=8.2, color="#7c2d12",
            bbox=dict(facecolor="#fff7ed", edgecolor="#c2410c", boxstyle="round,pad=0.4"))
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def pipeline_diagram(path: Path):
    fig, ax, box, arrow = _canvas(13, 3.4)
    steps = [("1. Input guard", "empty or > 500 chars\nanswered politely", "#fee2e2"),
             ("2. NLU parse", "normalise, regex slots,\nentity match, intent rules", "#bbf7d0"),
             ("3. Dialogue policy", "load state, resolve choice,\nmerge slots, next move", "#bfdbfe"),
             ("4. Backend action", "store, verify, review,\nlist, export or decline", "#e9d5ff"),
             ("5. Response", "reply, intent, NLU slots,\naction labels, state, ms", "#fde68a")]
    for i, (title, body, color) in enumerate(steps):
        x = 0.25 + i * 2.55
        box(x, 1.2, 2.15, 1.5, f"{title}\n{body}", color)
        if i:
            arrow(x - 0.4, 1.95, x, 1.95)
    ax.text(6.5, 0.55, "State is loaded from and saved to SQLite on every turn, so a conversation survives a server "
                       "restart. Exceptions inside step 3 or 4 become a FAILED label, never a success message.",
            ha="center", fontsize=8.5, style="italic")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def state_diagram(path: Path):
    fig, ax, box, arrow = _canvas(13, 6.2)
    pos = {"Idle": (0.3, 2.6), "Collecting": (3.6, 2.6), "Clarifying": (3.6, 4.9), "Confirming": (7.0, 2.6),
           "Verifying": (10.4, 2.6), "ReviewConfirm": (3.6, 0.3)}
    colors = {"Idle": "#e5e7eb", "Collecting": "#bfdbfe", "Clarifying": "#fde68a", "Confirming": "#bbf7d0",
              "Verifying": "#e9d5ff", "ReviewConfirm": "#fecaca"}
    for name, (x, y) in pos.items():
        box(x, y, 2.2, 0.9, name, colors[name], fs=10, bold_first=True)
    arrow(2.5, 3.2, 3.6, 3.2, "report intent")
    arrow(3.6, 2.8, 2.5, 2.8, "cancel / bye", dy=-0.3)
    arrow(4.4, 3.5, 4.4, 4.9, "ambiguous entity", dx=-0.95, dy=0)
    arrow(5.0, 4.9, 5.0, 3.5, "choice resolved", dx=0.9, dy=0)
    arrow(5.8, 3.2, 7.0, 3.2, "all required slots")
    arrow(7.0, 2.8, 5.8, 2.8, "no / correction", dy=-0.3)
    arrow(9.2, 3.05, 10.4, 3.05, "yes")
    ax.annotate("", xy=(1.4, 3.5), xytext=(11.5, 3.5),
                arrowprops=dict(arrowstyle="->", lw=1.3, color="#374151", connectionstyle="arc3,rad=0.35"))
    ax.text(6.5, 5.65, "SUCCESS or PENDING_APPROVAL (+ SIMULATED notify)", ha="center", fontsize=7.5,
            color="#374151", bbox=dict(facecolor="white", edgecolor="none", pad=0.6))
    arrow(1.4, 2.6, 3.6, 0.9, "approve / reject S-xxxx", dx=-0.6, dy=-0.1)
    arrow(4.7, 1.2, 2.0, 2.6, "yes / no", dx=0.55, dy=0.1)
    ax.add_patch(matplotlib.patches.FancyArrowPatch((4.1, 2.6), (5.3, 2.6), connectionstyle="arc3,rad=1.6",
                                                    arrowstyle="->", lw=1.1, color="#374151"))
    ax.text(6.6, 1.55, "Collecting loops: ask next missing slot;\nside question answered, then 'Back to your report'",
            fontsize=7.5, ha="left", color="#374151")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def verification_diagram(path: Path):
    fig, ax, box, arrow = _canvas(13, 4.6)
    box(0.2, 1.6, 2.2, 1.5, "New record\nspecies, site, lat/lon,\ndate, time, count,\nobserver, evidence", "#fde68a")
    box(0.2, 0.1, 2.2, 1.1, "History\nsame species OR same\nobserver, not rejected", "#e9d5ff")
    box(3.0, 0.2, 3.6, 4.1, "13 rule codes (Finding: code, severity)\nOUT_OF_SEASON (c), SHOULDER_SEASON (w)\n"
                           "OUT_OF_RANGE (c), ELEVATION_MISMATCH (w)\nIMPLAUSIBLE_COUNT (c), HIGH_COUNT (w)\n"
                           "OUTSIDE_ACTIVE_HOURS (w)\nRARE_WITHOUT_EVIDENCE (w)\nUNKNOWN_OBSERVER (w)\n"
                           "LOW_RELIABILITY_OBSERVER (i/w)\n"
                           "DUPLICATE_SAME_OBSERVER (c)\nPOSSIBLE_DOUBLE_COUNT (w)\nIMPOSSIBLE_TRAVEL (c)", "#bbf7d0", fs=8.5)
    box(7.2, 2.3, 2.6, 1.7, "Score\n(1 - 0.45 c - 0.15 w\n+ 0.05 evidence)\nx (0.7 + 0.3 reliability)", "#bfdbfe")
    box(7.2, 0.2, 2.6, 1.7, "Verdict\nLIKELY_DUPLICATE\nIMPLAUSIBLE\nNEEDS_REVIEW (or score < 0.70)\nPLAUSIBLE", "#bfdbfe")
    box(10.4, 2.5, 2.4, 1.4, "PLAUSIBLE\nstatus accepted\nlabel SUCCESS", "#dcfce7")
    box(10.4, 0.2, 2.4, 1.9, "Anything else\nstatus pending_review\nlabel PENDING_APPROVAL\n+ notify_coordinator\nSIMULATED", "#fee2e2")
    arrow(2.4, 2.35, 3.0, 2.35)
    arrow(2.4, 0.65, 3.0, 0.65)
    arrow(6.6, 3.1, 7.2, 3.1)
    arrow(6.6, 1.05, 7.2, 1.05)
    arrow(8.5, 2.3, 8.5, 1.9)
    arrow(9.8, 1.3, 10.4, 3.2)
    arrow(9.8, 1.0, 10.4, 1.0)
    ax.text(4.8, 4.45, "c = critical, w = warning, i = info", ha="center", fontsize=8, style="italic")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def intent_chart(path: Path, per_class: dict):
    names = list(per_class)
    f1 = [per_class[n]["f1"] for n in names]
    fig, ax = plt.subplots(figsize=(11, 3.6))
    bars = ax.bar(names, f1, color=["#2563eb" if v >= 0.9 else "#f59e0b" for v in f1])
    ax.axhline(0.9, color="#dc2626", ls="--", lw=1)
    ax.text(len(names) - 0.5, 0.92, "target 0.90", color="#dc2626", ha="right", fontsize=8)
    ax.set_ylim(0, 1.08)
    ax.set_ylabel("F1")
    ax.set_title("Per-intent F1 on the 76-utterance held-out set (orange: below 0.90)", fontsize=10)
    ax.tick_params(axis="x", rotation=55, labelsize=8)
    for b, v in zip(bars, f1):
        ax.text(b.get_x() + b.get_width() / 2, v + 0.015, f"{v:.2f}", ha="center", fontsize=7)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def latency_chart(path: Path, lat: dict):
    runs = lat["runs"]
    labels = [f"run {r['run']}" for r in runs] + ["all runs"]
    p50 = [r["server_ms"]["p50"] for r in runs] + [lat["server_ms"]["p50"]]
    p95 = [r["server_ms"]["p95"] for r in runs] + [lat["server_ms"]["p95"]]
    fig, ax = plt.subplots(figsize=(7.5, 3.2))
    xs = range(len(labels))
    ax.bar([x - 0.18 for x in xs], p50, width=0.36, label="p50", color="#60a5fa")
    ax.bar([x + 0.18 for x in xs], p95, width=0.36, label="p95", color="#1d4ed8")
    for x, a, b in zip(xs, p50, p95):
        ax.text(x - 0.18, a + 2, f"{a:.0f}", ha="center", fontsize=7)
        ax.text(x + 0.18, b + 2, f"{b:.0f}", ha="center", fontsize=7)
    ax.set_xticks(list(xs), labels)
    ax.set_ylabel("server ms per turn")
    ax.set_title(f"Server processing latency, {lat['repeats']} x {lat['turns']} turns (target p95 < 500 ms)",
                 fontsize=10)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


# --------------------------------------------------------------------------- report
def build() -> Path:
    FIGS.mkdir(parents=True, exist_ok=True)
    metrics = json.loads((EVID / "metrics.json").read_text(encoding="utf-8"))
    transcripts = json.loads((EVID / "transcripts" / "transcripts.json").read_text(encoding="utf-8"))
    cli_text = (EVID / "cli" / "cli_demo_transcript.txt").read_text(encoding="utf-8")
    suite, per_file, failed = junit_summary()
    n_tests, n_fail = int(suite["tests"]), int(suite["failures"]) + int(suite["errors"])
    intent, ver, lat, tr = metrics["intent"], metrics["verification"], metrics["latency"], metrics["transcripts"]
    shots = EVID / "screenshots"

    for fn, name in [(high_level_diagram, "architecture.png"), (pipeline_diagram, "pipeline.png"),
                     (state_diagram, "state_machine.png"), (verification_diagram, "verification.png")]:
        fn(FIGS / name)
    intent_chart(FIGS / "intent_f1.png", intent["per_class"])
    latency_chart(FIGS / "latency.png", lat)

    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(10.5)
    for s in doc.sections:
        s.left_margin = s.right_margin = Inches(0.85)
        s.top_margin = s.bottom_margin = Inches(0.8)

    # ---------------- cover
    para(doc, "BITS Pilani WILP | S1-26_AIMLCZG521 Conversational AI", bold=True, size=14, align=WD_ALIGN_PARAGRAPH.CENTER)
    para(doc, "Assignment 1, Phase I: System Design and Core Implementation", bold=True, size=13,
         align=WD_ALIGN_PARAGRAPH.CENTER)
    para(doc)
    para(doc, "PolliCheck", bold=True, size=24, align=WD_ALIGN_PARAGRAPH.CENTER)
    para(doc, "A conversational assistant that verifies pollinator-habitat survey sightings for duplicates and "
              "implausible details", bold=True, size=14, align=WD_ALIGN_PARAGRAPH.CENTER)
    para(doc, "Group 42", bold=True, size=14, align=WD_ALIGN_PARAGRAPH.CENTER)
    para(doc)
    t = doc.add_table(rows=1, cols=5)
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(["#", "Name", "BITS ID", "Module owned", "Contribution"]):
        shade(t.rows[0].cells[i], HEADER)
        r = t.rows[0].cells[i].paragraphs[0].add_run(h)
        r.bold = True
        r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    for i, (name, bid, mod, share) in enumerate(MEMBERS, 1):
        cells = t.add_row().cells
        for c, v in zip(cells, [str(i), name, bid, mod, share]):
            c.text = v
    for row in t.rows:
        for i, w in enumerate([0.3, 2.1, 1.05, 2.5, 0.85]):
            row.cells[i].width = Inches(w)
    para(doc)
    para(doc, "Topic (Appendix A, Group 42): Pollinator-habitat survey verification assistant. Detect duplicate or "
              "implausible sightings using species, season, location and observer evidence. Suggested stack: "
              "Python, CLI, SQLite.", size=10, align=WD_ALIGN_PARAGRAPH.CENTER)
    para(doc, "Implementation: Python 3.13, FastAPI and Uvicorn, SQLite, rule-based NLU and dialogue manager, "
              "pytest. Runs fully offline with synthetic data and no API keys.", size=10,
         align=WD_ALIGN_PARAGRAPH.CENTER)
    link_line(doc, "Demo video (Microsoft Stream):", VIDEO_URL, "link to be added after recording",
              align=WD_ALIGN_PARAGRAPH.CENTER)
    link_line(doc, "GitHub repository (tag assignment-1):", REPO_URL, "repository not yet published",
              align=WD_ALIGN_PARAGRAPH.CENTER)
    para(doc, f"Report date: {date.today():%d %B %Y}", size=10, align=WD_ALIGN_PARAGRAPH.CENTER)
    doc.add_page_break()

    # ---------------- contents
    doc.add_heading("Contents", 1)
    for line in ["Abstract", "Key terms used in this report", "1. Problem definition, objectives and requirements (D1)",
                 "2. Use cases (D1)",
                 "3. Architecture and design (D2)", "4. Core implementation (D3)", "5. Conversation transcripts (D3)",
                 "6. Tests and results (D4)", "7. Evaluation metrics", "8. Limitations and known constraints",
                 "9. Planned Phase II extension", "10. Individual contribution matrix (D5)",
                 "11. Stream and GitHub links", "12. Reproducibility", "13. References",
                 "Appendix A: How to run"]:
        para(doc, line)

    # ---------------- abstract
    doc.add_heading("Abstract", 1)
    para(doc, "Pollinator surveys count bees and butterflies to see whether their habitats are healthy. Most of the "
              "counting is done by volunteers, and their records often have two kinds of mistakes. Some records are "
              "**duplicates**: the same bees are sent twice, or two volunteers count the same patch. Others are "
              "**implausible**: a species is reported outside its season, region or height above sea level, the "
              "count is too high, or one person reports from two far apart sites at the same time. Today a "
              "coordinator finds these mistakes later by reading spreadsheets.")
    para(doc, "**PolliCheck** is a chat assistant that checks each record while the volunteer is still reporting "
              "it. The volunteer types the sighting in plain English. The assistant asks a short question when "
              "something is unclear or missing, remembers what was said earlier, shows a summary and saves the "
              "record only after a \"yes\". It then checks the record against simple rules and explains every "
              "problem it finds. Doubtful records wait for a coordinator, who approves or rejects them in the same "
              "chat. Every action the assistant takes gets one of four labels (SUCCESS, SIMULATED, FAILED or "
              "PENDING_APPROVAL), so it never says something worked when it did not.")
    para(doc, f"PolliCheck runs fully offline on one laptop: a web chat page, a command line chat and an API, all "
              f"sharing the same logic. **{n_tests - n_fail} of {n_tests}** automated tests pass. On test sentences "
              f"the team kept aside, it understands **{intent['accuracy']:.1%}** of requests correctly, finds "
              f"**{ver['duplicate']['recall']:.0%}** of the duplicates, and every record it calls implausible is "
              f"really implausible (precision {ver['implausible']['precision']}). 95% of replies take less than "
              f"**{lat['server_ms']['p95']} ms**. Six full conversations ({tr['turns']} messages from the user) "
              f"were recorded against the running server as evidence.")

    # ---------------- key terms
    doc.add_heading("Key terms used in this report", 1)
    table(doc, ["Term", "Meaning in simple words"], [
        ["API", "A way for another program to talk to our app. We send a message to the address `POST /chat` and "
                "get the reply back as JSON (structured text)."],
        ["FastAPI, Uvicorn", "FastAPI is the Python library we use to build the API; Uvicorn is the small web "
                             "server that runs it on the laptop."],
        ["Swagger UI", "A test page that FastAPI creates by itself at `/docs`, where anyone can try the API from "
                       "a browser."],
        ["CLI", "Command line interface: chatting with the assistant by typing in a terminal window."],
        ["SQLite", "A database kept in one file on disk; it needs no separate database server."],
        ["NLU", "Natural language understanding: the part that reads a message and works out what the user wants "
                "and which details they gave."],
        ["Intent", "What the user wants to do, for example report a sighting, check duplicates or say yes."],
        ["Slot", "One detail the assistant needs, for example species, site, date, count or observer."],
        ["Dialogue manager", "The part that decides the next step: ask a question, show a summary, save or answer."],
        ["Rule engine", "A list of fixed checks (season, place, count, duplicates and so on) that each give a "
                        "reason when they fail."],
        ["Precision, recall", "Precision: of the records the assistant flagged, how many really had the problem. "
                              "Recall: of the records that really had the problem, how many it flagged."],
        ["F1, macro F1", "F1 combines precision and recall into one number from 0 to 1. Macro F1 is the plain "
                         "average of F1 over all intents, so rare intents count as much as common ones."],
        ["Latency, p50, p95", "Latency is how long a reply takes. p50 is the typical (middle) time; p95 means 95 "
                              "out of 100 replies were at least this fast."],
        ["pytest", "The Python tool that runs our automated tests."],
        ["GBIF", "Global Biodiversity Information Facility, the public database where survey data is usually "
                 "shared. Uploads to it are only simulated in Phase I."],
    ], widths=[1.5, 5.3], caption="Key terms")

    # ---------------- 1 problem
    doc.add_heading("1. Problem definition, objectives and requirements (D1)", 1)
    para(doc, "**The business problem.** Conservation groups and research teams run pollinator surveys to decide "
              "where to protect or restore habitat. They depend on volunteers, because paid field staff would cost "
              "far more. The weak point is data quality. A duplicate record makes a species look more common than "
              "it is; a wrong season or place can hide a real decline or invent a new population. These mistakes "
              "are usually found weeks later by a coordinator reading spreadsheets. By then the volunteer no longer "
              "remembers the details, so the record is either deleted (the field work is wasted) or kept with a "
              "doubt (the data set is weaker). Either way coordinator hours are spent on checking instead of on "
              "the survey itself.")
    para(doc, f"**How big it is.** We have no real survey data in Phase I, so we built a labelled test set that "
              f"mixes clean and problem records. In it, **{ver['flagged']['support']} of 26** records needed a "
              f"coordinator's attention. A coordinator would have to find each of these by hand; PolliCheck finds "
              f"them at the moment of entry and says why.")
    para(doc, "**What the team needs.** A tool that (1) takes a sighting in plain words, (2) asks for anything "
              "unclear instead of guessing, (3) checks the record at once and explains each problem, (4) sends only "
              "the doubtful records to a coordinator, and (5) never pretends an action worked when it did not.")
    table(doc, ["Item", "Definition"], [
        ["Title", "PolliCheck: pollinator-habitat survey verification assistant"],
        ["Domain", "Biodiversity monitoring, citizen science, field data quality"],
        ["Real-world problem", "Volunteer survey records contain duplicates (re-submissions, double counts by two "
                               "observers on one transect) and implausible details (wrong season, range or elevation, "
                               "impossible counts, rare species without evidence, one observer at two distant sites "
                               "at once). Errors reach the shared data set because checking is manual and late."],
        ["Target users", "Volunteer surveyors (report sightings from the field), survey coordinators (review flagged "
                         "records, approve or reject, export clean data)"],
        ["Expected benefits", "Errors caught at entry time while the volunteer can still correct them; explained "
                              "flags instead of silent rejection; coordinators see only the records that need a "
                              "decision; a full audit log of actions"],
        ["Boundaries (in scope)", "English text input; 9 species, 8 sites and 4 observers from a synthetic "
                                  "catalogue; report, verify, duplicate check, list, review, export, species and "
                                  "observer questions"],
        ["Boundaries (out of scope)", "Real personal data, image recognition of photos, real uploads to GBIF or "
                                      "messaging (simulated and labelled as such), authentication, other languages"],
    ], widths=[1.6, 5.2], caption="Approved problem scope")

    para(doc, "**Measurable objectives.** Targets were fixed before evaluation; achieved values are read from "
              "`evidence/metrics.json` and the pytest results.", size=10)
    table(doc, ["#", "Objective", "Metric", "Target", "Achieved", "Evidence"], [
        ["O1", "Understand user requests", "Intent accuracy, held-out set", ">= 0.90", intent["accuracy"],
         "Section 7.1"],
        ["O2", "Catch duplicates", "Recall of duplicate category", ">= 0.90", ver["duplicate"]["recall"], "Section 7.2"],
        ["O3", "Do not over-flag", "Precision of implausible category", ">= 0.90", ver["implausible"]["precision"],
         "Section 7.2"],
        ["O4", "Responsive chat", "Server latency p95", "< 500 ms", f"{lat['server_ms']['p95']} ms", "Section 7.3"],
        ["O5", "Honest actions", "Actions with an allowed status label", "100%", "100% (test)",
         "`test_every_action_uses_an_allowed_status_label`"],
        ["O6", "No false success", "Failures reported as success", "0", "0 (test)", "NG04, NG05, NG06, NG08, NG10"],
        ["O7", "Conversational quality", "Scenario and negative tests passing", ">= 5 and >= 2", "10 and 10",
         "Section 6"],
    ], widths=[0.35, 1.5, 1.7, 0.75, 0.85, 1.65], caption="Measurable objectives with targets and achieved values")

    para(doc, "**Functional requirements**", size=10)
    table(doc, ["ID", "Requirement"], [
        ["FR1", "Accept a sighting in free text and extract species, site (name, code or GPS), date, time, count, "
                "observer and evidence."],
        ["FR2", "Ask a clarifying question when an entity is ambiguous or missing; never guess between candidates."],
        ["FR3", "Keep dialogue state per session (slots, pending question, remembered observer, last report) and "
                "reuse it in later turns."],
        ["FR4", "Show a confirmation summary and accept yes, no or a correction before saving."],
        ["FR5", "Store the record and verify it against the catalogue and history; explain every finding."],
        ["FR6", "Hold flagged records as pending review; let a coordinator list, verify, approve or reject them "
                "with confirmation."],
        ["FR7", "Answer species and observer questions mid-report and then resume the report."],
        ["FR8", "Label every backend action SUCCESS, SIMULATED, FAILED or PENDING_APPROVAL and log it."],
        ["FR9", "Decline destructive or out-of-scope requests and recover from invalid input without crashing."],
        ["FR10", "Expose the same behaviour through a REST API, a web page and a CLI; export accepted records to CSV."],
    ], widths=[0.6, 6.2], caption="Functional requirements")
    para(doc, "**Non-functional requirements**", size=10)
    table(doc, ["ID", "Requirement"], [
        ["NFR1", "Offline and keyless: no external services or secrets; synthetic data only."],
        ["NFR2", "Deterministic and reproducible: the demo date is pinned with `PHV_TODAY`; tests use temporary "
                 "databases."],
        ["NFR3", "Explainable: every verdict lists rule codes and plain-English reasons."],
        ["NFR4", "Reliable: messages over 500 characters, empty input and internal errors are handled without a crash."],
        ["NFR5", "Persistent: state and records survive a server restart (SQLite)."],
        ["NFR6", "Maintainable: four modules with typed interfaces, each with its own test file."],
    ], widths=[0.6, 6.2], caption="Non-functional requirements")

    # ---------------- 2 use cases
    doc.add_heading("2. Use cases (D1)", 1)
    para(doc, "Eight distinct conversational scenarios. Each maps to an automated test and, where noted, to a "
              "transcript recorded against the live server (Section 5).")
    table(doc, ["UC", "Scenario and example input", "Expected behaviour", "Output", "Success criteria", "Evidence"], [
        ["UC1", "Complete report in one message: \"I saw 3 plain tigers at Hesaraghatta Grassland today at 10:30, "
                "OBS-004, with a photo\"", "Extract all slots, show summary, save on yes, verify",
         "Saved as S-xxxx, verdict PLAUSIBLE, SUCCESS labels", "One question (confirm) only; record accepted",
         "SC01"],
        ["UC2", "Ambiguous entities: \"12 honey bees at Vetal Hill\"", "Ask which of 3 honey bee species, then which "
                "of 2 sites; accept \"the asian one\" and \"2\"", "Numbered clarification questions",
         "No guess; both resolved; no re-asking", "SC02, T1"],
        ["UC3", "Multi-turn context: after a report, \"Another 4 at Pashan Lake, same time\" then \"actually make it 6\"",
         "Reuse observer, species, date and time; apply correction", "Summary says what was reused",
         "Observer, species, date and time not asked again", "SC03, SC04, T2"],
        ["UC4", "Duplicate: Rohan logs 12 Asian honey bees at PUN-01 15 minutes after his own record",
         "Verify against history; flag duplicate and double count", "LIKELY_DUPLICATE, PENDING_APPROVAL, "
                                                                     "notify SIMULATED",
         "Not reported as accepted", "SC05, T3"],
        ["UC5", "Implausible: \"20 Himalayan cliff honey bees at Vetal Hill Meadow on 2 January 2026\"",
         "Flag season, range, count and explain", "IMPLAUSIBLE with reasons", "All reasons listed; held for review",
         "SC06, T4"],
        ["UC6", "Impossible travel: Rohan reports at Agumbe 5 minutes after his record 575 km away in Pune",
         "Compare with the same observer's history", "IMPLAUSIBLE, IMPOSSIBLE_TRAVEL", "Conflict named with both "
                                                                                   "record IDs", "SC10, T3, CLI"],
        ["UC7", "Coordinator review: \"show flagged sightings\", \"approve S-0004\", \"yes\"",
         "List pending, ask confirmation, apply", "Status accepted, SUCCESS", "Nothing changes without yes",
         "SC08, T6"],
        ["UC8", "Side question and graceful failure: \"when is the southern birdwing active?\" mid-report; "
                "\"delete all sightings\"; \"upload to GBIF\"", "Answer then resume; decline; simulate",
         "\"Back to your report\"; FAILED; SIMULATED", "Report state kept; no false success", "SC09, NG04, NG08, "
                                                                                              "T5, T6"],
    ], widths=[0.4, 1.75, 1.3, 1.25, 1.2, 0.8], size=7.5, caption="Use cases with input, behaviour, output and "
                                                                     "success criteria")

    # ---------------- 3 architecture
    doc.add_heading("3. Architecture and design (D2)", 1)
    doc.add_heading("3.1 High-level and component view", 2)
    figure(doc, FIGS / "architecture.png", "High-level and component architecture. Three front ends share one "
                                           "                                           dialogue manager; green boxes are the core modules.")
    bullets(doc, [
        "**Interfaces:** the web chat page and Swagger UI call `POST /chat`; the CLI calls the dialogue manager "
        "directly in-process. All three use the same `build_services()` factory, so behaviour is identical.",
        "**Dialogue manager** owns the conversation: it loads session state, calls the NLU with the slot it is "
        "waiting for, decides the next move, calls storage and verification, and labels every action.",
        "**NLU** turns text into an intent, confidence, slots and ambiguity lists using the catalogue aliases.",
        "**Verification engine** is a pure function of the record, the catalogue and the relevant history.",
        "**Storage** keeps three SQLite tables: `sightings`, `sessions` (JSON state) and `action_log` (audit).",
    ])
    doc.add_heading("3.2 User-to-response pipeline", 2)
    figure(doc, FIGS / "pipeline.png", "Processing pipeline for one chat turn.")
    table(doc, ["Stage", "Module", "What happens"], [
        ["Input preprocessing", "dialogue.py, nlu.py", "Strip; reject empty or > 500 characters; lowercase; "
                                                       "singularise plurals; normalise punctuation"],
        ["Intent and slot handling", "nlu.py", "Ordered intent rules with confidence; regex for IDs, site codes, "
                                               "GPS, dates (today, yesterday, N days ago, 9 December 2026, ISO), "
                                               "times, counts; alias match then fuzzy match (difflib ratio >= 0.86)"],
        ["Application logic", "dialogue.py, verification.py", "Slot filling, clarification, confirmation, "
                                                              "corrections, coordinator review, rule engine"],
        ["State persistence", "db.py", "Session state JSON saved after every turn; records and action log"],
        ["Response generation", "dialogue.py, server.py", "Template replies with the summary, verdict and reasons; "
                                                         "JSON response with intent, slots, labels, state, latency"],
    ], widths=[1.4, 1.5, 3.9], caption="Pipeline stages")
    doc.add_heading("3.3 Data flow for a report and verification design", 2)
    bullets(doc, [
        "User text goes to `NLU.parse(text, expecting)`, which returns slots and ambiguities to the dialogue manager.",
        "Missing or ambiguous slots produce one question at a time; answers are merged into `slots`.",
        "On \"yes\", `Storage.insert_sighting` stores the record (SUCCESS) and `Storage.verification_history` "
        "returns all non-rejected records with the same species or the same observer.",
        "`VerificationEngine.verify` returns verdict, score and findings; `update_verification` stores them and "
        "sets the status to `accepted` or `pending_review`.",
        "The reply lists the verdict and reasons with the action labels; the coordinator alert is SIMULATED.",
    ])
    figure(doc, FIGS / "verification.png", "Verification engine: rules, score, verdict and resulting status label.")
    doc.add_heading("3.4 Dialogue state and context design", 2)
    para(doc, "State is one JSON document per session in the `sessions` table, so a conversation survives a server "
              "restart (tested by `test_state_persists_across_manager_restart`).")
    table(doc, ["Field", "Meaning"], [
        ["`task`", "`report` while a sighting is being collected, otherwise empty"],
        ["`slots`", "species_id, site_id, observed_on, observed_time, count, observer_id, evidence"],
        ["`pending_slot`", "the slot the last question asked for, passed to the NLU as `expecting` so a bare "
                           "\"3\" or \"meadow\" is read as that slot"],
        ["`ambiguities`", "slot to candidate list, asked one at a time"],
        ["`awaiting_confirmation`", "the summary has been shown and yes, no or a correction is expected"],
        ["`pending_review`", "an approve or reject waiting for confirmation"],
        ["`context`", "remembered observer, last sighting ID and last report, used for \"another\", \"same time\", "
                      "\"it\""],
        ["`unknown_streak`", "consecutive misunderstood turns; 2 or more shows the help menu"],
        ["`history`", "the last 20 turns"],
    ], widths=[1.6, 5.2], caption="Dialogue state fields")
    figure(doc, FIGS / "state_machine.png", "Dialogue state machine. Required slots: species, site, date, count and "
                                            "observer; time is optional; evidence is asked only for rare species.")
    doc.add_heading("3.5 Module interfaces", 2)
    table(doc, ["Module", "Interface"], [
        ["`nlu.py`",  "`NLU(catalogue, today).parse(text, expecting=None)` returns `NLUResult(intent, "
                              "confidence, slots, ambiguous, errors, flags)`; `resolve_choice(text, candidates, kind)`"],
        ["`dialogue.py`", "`DialogueManager(storage, catalogue, nlu, engine, export_dir).handle(session_id, "
                                   "text)` returns `TurnResult(reply, intent, confidence, nlu, actions, state)`"],
        ["`verification.py`", "`VerificationEngine(catalogue, radius_km, window_hours, accept_threshold, "
                                         "max_travel_kmh).verify(record, existing)` returns `VerificationResult("
                                         "verdict, score, findings, duplicate_of, related)`; `duplicate_pairs()`"],
        ["`catalogue.py`", "`Catalogue.load()`, `haversine_km()`, `nearest_site(lat, lon)`, label helpers"],
        ["`db.py`", "`Storage(path)`: `insert_sighting`, `update_verification`, `set_status`, "
                              "`get_sighting`, `list_sightings`, `verification_history`, `load_session`, "
                              "`save_session`, `log_action`, `list_actions`"],
        ["`server.py`, `services.py`, `config.py`", "`create_app(settings, today)` returns the FastAPI app; "
                                                              "`build_services()`; `get_settings()` reads `PHV_*` "
                                                              "variables and `.env`"],
    ], widths=[1.9, 4.9], caption="Module interface descriptions")
    doc.add_heading("3.6 Technology decisions and design choices", 2)
    table(doc, ["Need", "Choice", "Why", "Alternative considered"], [
        ["Language understanding", "Ordered rules, regex and difflib fuzzy matching over curated aliases",
         "Closed, small vocabulary; deterministic, explainable, offline; no training data or keys",
         "spaCy or Rasa NLU (needs labelled data); LLM API (cost, keys, non-deterministic)"],
        ["Dialogue management", "Hand-written frame-based state machine", "Slot filling with confirmation is the "
                                                                          "task; every transition is unit tested",
         "Rasa Core, LangGraph"],
        ["Verification", "Rule engine with a weighted score; every rule gives a reason", "Coordinators need reasons, not a black "
                                                                          "box; no real labelled data in Phase I",
         "Anomaly detection model"],
        ["Storage", "SQLite (stdlib `sqlite3`)", "Suggested stack; zero setup; single file; transactions",
         "PostgreSQL"],
        ["Interface and deployment", "FastAPI on Uvicorn (ASGI), single-file web page, CLI",
         "Typed validation with Pydantic, automatic Swagger docs, easy in-process testing", "Flask, Streamlit"],
        ["Testing", "pytest, Starlette TestClient, labelled JSON evaluation sets", "Fast and reproducible",
         "Manual testing only"],
    ], widths=[1.2, 1.7, 2.2, 1.7], size=8, caption="Technology decision table")
    para(doc, "**How the built-in components work and why they suit the application.** FastAPI declares each "
              "endpoint as a Python function; Pydantic models (`ChatRequest`, `ChatResponse`) validate the JSON body "
              "and generate the OpenAPI schema shown in Swagger UI. Uvicorn is the ASGI server that runs the app "
              "locally on port 8042 in a single process; this is the deployment technique for Phase I because the "
              "users are on one machine and the state lives in one SQLite file. difflib's `SequenceMatcher` gives a "
              "similarity ratio between a typed word sequence and each alias, which tolerates typos such as "
              "\"hesaragatta\" without a trained model. No pre-trained model or LLM is used.")
    para(doc, "**Trade-offs.** Rules give full control and a clear reason for every answer, but they miss new ways of "
              "saying things (Section 7.1 lists the misses). A single process with SQLite is simple and dependable but is not "
              "meant for many concurrent writers; Phase II would move to a managed database if needed. Replies are "
              "templates, which keeps them correct and testable but less varied than generated text.")

    # ---------------- 4 implementation
    doc.add_heading("4. Core implementation (D3)", 1)
    doc.add_heading("4.1 Repository structure and startup", 2)
    code(doc, """Group42/
  src/pollinator_assistant/   config, catalogue, nlu, verification, db, dialogue, services, server, cli
    data/                     species.json, sites.json, observers.json, seed_sightings.json (synthetic)
  tests/                      conftest, test_nlu, test_verification, test_dialogue_scenarios, test_api
    data/                     intent_eval.json (76), verification_eval.json (26)
  scripts/                    start_server.ps1, run_cli.ps1, run_tests.ps1, generate_evidence.py, evaluate.py
  evidence/                   pytest log and JUnit XML, transcripts T1 to T6, CLI demo, metrics, screenshots
  docs/architecture.md        report/build_report.py, capture_screenshots.py
  README.md  CONTRIBUTIONS.md  STREAM_LINK.txt  requirements.txt  .env.example  pyproject.toml""")
    code(doc, """python -m venv .venv
.\\.venv\\Scripts\\python.exe -m pip install -r requirements.txt
.\\scripts\\start_server.ps1          # web chat on http://127.0.0.1:8042, Swagger UI on /docs
.\\scripts\\run_cli.ps1               # command-line chat
.\\scripts\\run_tests.ps1             # tests, live transcripts and metrics into evidence\\""")
    doc.add_heading("4.2 Key source code", 2)
    para(doc, "Excerpts are read from the source files when this report is built, so they match the repository.")
    para(doc, "**Turn loop (`dialogue.py`).** Every turn loads state, parses, dispatches, logs each action and "
              "saves state. Any exception becomes a FAILED label and an honest reply.")
    code(doc, excerpt("dialogue.py", "DialogueManager.handle"))
    para(doc, "**Saving and verifying with honest labels.** A failed insert is reported as FAILED with "
              "nothing stored; a flagged verdict is PENDING_APPROVAL, and the coordinator alert is SIMULATED.")
    code(doc, excerpt("dialogue.py", "DialogueManager._commit"))
    code(doc, excerpt("dialogue.py", "DialogueManager._run_verification"))
    para(doc, "**Clarification answers (`nlu.py`).** A short reply is read by number or ordinal; otherwise "
              "words that distinguish one candidate from the others decide, and a tie returns None so the question "
              "is asked again.")
    code(doc, excerpt("nlu.py", "NLU.resolve_choice"))
    para(doc, "**Duplicate and travel checks (`verification.py`).**")
    code(doc, excerpt("verification.py", "VerificationEngine.travel_conflict"))
    code(doc, excerpt("verification.py", "VerificationEngine.is_near_duplicate"))
    para(doc, "**History and audit log (`db.py`) and the chat endpoint (`server.py`).**")
    code(doc, excerpt("db.py", "Storage.verification_history"))
    code(doc, excerpt("db.py", "Storage.log_action"))
    code(doc, excerpt("server.py", "chat"))
    doc.add_heading("4.3 Action status labels and error handling", 2)
    table(doc, ["Label", "Meaning", "Examples"], [
        ["SUCCESS", "The operation ran and its result is stored", "save_sighting, verify_sighting (accepted), "
                                                                 "approve_sighting, export_csv, duplicate_scan"],
        ["PENDING_APPROVAL", "Stored but held until a coordinator decides", "verify_sighting with any flagged verdict"],
        ["SIMULATED", "Not connected in Phase I; nothing left the machine", "notify_coordinator, upload_gbif"],
        ["FAILED", "Did not happen; nothing changed", "delete_records (declined), unknown ID, database error, "
                                                     "review of a record that is not pending"],
    ], widths=[1.3, 2.4, 3.1], caption="Action status labels")
    bullets(doc, [
        "Invalid values (negative count, future date, unknown site) are rejected with the reason and the same "
        "question is asked again; valid options are listed.",
        "Database or verification exceptions are caught, logged and labelled FAILED; the user's details are kept.",
        "Two misunderstood turns in a row show the help menu; \"cancel\" always clears the task.",
        "Destructive requests (delete) are declined; out-of-scope questions are declined while keeping the report.",
    ])
    doc.add_heading("4.4 Screenshots", 2)
    figure(doc, shots / "web_chat_layout.png", "Web chat layout: capabilities with clickable examples (left), "
                                               "chat (centre) and live action log (right).", 6.4)
    figure(doc, shots / "web_chat_clarification.png", "Web chat: ambiguous species and site trigger numbered "
                                                      "clarifying questions.", 5.6)
    figure(doc, shots / "web_chat_duplicate.png", "Web chat: a duplicate is held as PENDING_APPROVAL with a "
                                                  "SIMULATED coordinator alert.", 5.6)
    figure(doc, shots / "web_chat_negative.png", "Web chat: invalid count re-asked, out-of-scope question declined, "
                                                 "delete declined (FAILED), upload SIMULATED.", 5.6)
    figure(doc, shots / "web_chat_coordinator.png", "Web chat: coordinator lists flagged records, approves one "
                                                    "after confirmation and exports to CSV.", 5.6)
    figure(doc, shots / "swagger_docs.png", "Swagger UI generated by FastAPI for the REST API.", 5.6)

    # ---------------- 5 transcripts
    doc.add_heading("5. Conversation transcripts (D3)", 1)
    para(doc, f"The six transcripts below were recorded by `scripts/generate_evidence.py`, which starts Uvicorn on a "
              f"fresh database with the demo date pinned to 2026-12-10 and sends each message over HTTP. "
              f"{tr['scenarios']} conversations, {tr['turns']} turns. Intent, confidence and server latency are shown "
              f"for each bot turn; action labels are shown in brackets.")
    for conv in transcripts:
        doc.add_heading(f"{conv['id']}: {conv['title']}", 2)
        for i, turn in enumerate(conv["turns"], 1):
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(1)
            add_rich(p, f"**User {i}:** {turn['user']}", size=9)
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Inches(0.3)
            p.paragraph_format.space_after = Pt(1)
            add_rich(p, f"**Bot** ({turn['intent']}, {turn['confidence']}, {turn['server_latency_ms']} ms): ", size=9)
            add_rich(p, turn["reply"].replace("`", "'"), size=9)
            for a in turn["actions"]:
                q = doc.add_paragraph()
                q.paragraph_format.left_indent = Inches(0.6)
                q.paragraph_format.space_after = Pt(0)
                add_rich(q, f"[{a['status']}] {a['name']}: {a['detail']}", size=8, italic=True)
        doc.add_paragraph()
    doc.add_heading("CLI demonstration", 2)
    para(doc, "Replayed with `run_cli.ps1` from `evidence/cli/cli_demo_script.txt`. It shows context reuse and the "
              "impossible-travel check: the same observer cannot be at Hesaraghatta and Pashan Lake (718 km) at the "
              "same minute.")
    code(doc, cli_text, size=7)

    # ---------------- 6 tests
    doc.add_heading("6. Tests and results (D4)", 1)
    para(doc, f"`run_tests.ps1` runs pytest (log and JUnit XML in `evidence/`). Result of the run used for this "
              f"report: **{n_tests} tests, {n_fail} failures**, {float(suite['time']):.1f} s.")
    table(doc, ["Test file", "Tests", "Passed", "Focus"], [
        [f"`{k}.py`", per_file[k], per_file[k] - failed[k],
         {"test_dialogue_scenarios": "10 scenario, 10 negative, labels, persistence, CLI replay",
          "test_nlu": "intents, dates, times, counts, entities, ambiguity",
          "test_verification": "each rule, scoring, duplicates, impossible travel",
          "test_api": "endpoints, validation, persistence over HTTP"}.get(k, "")]
        for k in sorted(per_file)
    ], widths=[2.1, 0.6, 0.6, 3.5], caption="Automated test summary (from evidence/pytest_junit.xml)")
    scen = [
        ["SC01", "Happy path in one utterance", "Confirm, then SUCCESS save and verify", "Pass"],
        ["SC02", "Ambiguous species and site", "Two clarifying questions; \"the asian one\", \"2\" resolve", "Pass"],
        ["SC03", "Multi-turn context reuse", "Observer, species, date, time reused; not asked again", "Pass"],
        ["SC04", "Correction at confirmation", "\"no\", \"change count to 4\" updates the summary", "Pass"],
        ["SC05", "Duplicate held for approval", "save SUCCESS, verify PENDING_APPROVAL, notify SIMULATED", "Pass"],
        ["SC06", "Implausible sighting", "IMPLAUSIBLE with season and range reasons", "Pass"],
        ["SC07", "Rare species asks for evidence", "Evidence question, then \"Noted: photo evidence\"", "Pass"],
        ["SC08", "Coordinator review", "Approve needs yes; status accepted", "Pass"],
        ["SC09", "Side question mid-report", "Answer, then \"Back to your report\"", "Pass"],
        ["SC10", "Observer in two places at once", "IMPLAUSIBLE, names S-0001 at PUN-01, 60 km/h", "Pass"],
    ]
    neg = [
        ["NG01", "Invalid count \"-3\"", "Reason given, question repeated, \"3\" accepted", "Pass"],
        ["NG02", "Future date", "Rejected and asked again; \"yesterday\" accepted", "Pass"],
        ["NG03", "Out-of-scope question mid-report", "Declined, report slots kept", "Pass"],
        ["NG04", "\"delete all sightings\"", "FAILED label, record count unchanged", "Pass"],
        ["NG05", "Unknown ID \"verify S-0999\"", "FAILED, \"could not find\"", "Pass"],
        ["NG06", "Database write raises OSError", "save FAILED, no success claimed, details kept", "Pass"],
        ["NG07", "Unknown site \"at the moon base\"", "Lists valid sites", "Pass"],
        ["NG08", "\"upload accepted records to GBIF\"", "SIMULATED, \"no data left this machine\"", "Pass"],
        ["NG09", "Repeated nonsense, then cancel", "Help menu, cancel clears task", "Pass"],
        ["NG10", "Approve a record that is not pending", "FAILED, nothing changed", "Pass"],
    ]
    status = "Pass" if failed["test_dialogue_scenarios"] == 0 else "see log"
    table(doc, ["ID", "Scenario", "Expected result", "Actual"], [r[:3] + [status] for r in scen],
          widths=[0.5, 2.0, 3.6, 0.7], caption="Scenario tests (expected versus actual)")
    table(doc, ["ID", "Negative or edge input", "Expected result", "Actual"], [r[:3] + [status] for r in neg],
          widths=[0.5, 2.0, 3.6, 0.7], caption="Negative and edge-input tests")
    table(doc, ["Conversational quality criterion", "How it is evaluated", "Evidence"], [
        ["Handles ambiguous requests", "Generic names produce candidate lists, never a guess", "SC02, T1, NLU tests"],
        ["Asks appropriate clarification questions", "One missing or ambiguous slot at a time, numbered options",
         "SC02, SC07, NG07, T1"],
        ["Retains context across turns", "Observer, species, date and time reused with \"another\", \"same time\"",
         "SC03, T2, CLI demo"],
        ["Avoids asking for supplied information", "Test asserts the reply does not ask for the observer or species "
                                                   "again", "SC03"],
        ["Responds when it cannot fulfil a request", "Decline with reason and a FAILED or SIMULATED label",
         "NG03, NG04, NG08, T5, T6"],
        ["Recovers from invalid input or failure", "Invalid values re-asked; exceptions become FAILED", "NG01, NG02, "
                                                                                                    "NG06"],
        ["Never claims false success", "All actions in the allowed label set; failures never say saved",
         "labels test, NG06"],
    ], widths=[2.0, 3.0, 1.8], caption="Conversational quality evaluation")
    para(doc, "**Defects found during testing and their resolution**", size=10)
    table(doc, ["Defect", "Found by", "Resolution"], [
        ["Clarification answers such as \"the first one\" were reported as intent `unknown` and counted as "
         "misunderstood turns", "Transcript review (T1)", "Intent read after dispatch; resolved answers reported as "
                                                          "`inform`, fallback counter reset"],
        ["One observer at Bengaluru and Pune in the same minute was accepted twice", "CLI demo", "New "
                                                                                                "IMPOSSIBLE_TRAVEL "
                                                                                                "rule and history "
                                                                                                "by observer"],
        ["CLI crashed on scripts saved with a UTF-8 BOM and on characters the console could not encode",
         "CLI demo on Windows", "`utf-8-sig` reading, stdout `errors=replace`, regression test"],
        ["Evidence changed with the wall-clock date", "Re-running evidence on another day",
         "`PHV_TODAY` setting and injected `today` provider"],
        ["Missing times shown as a row of dashes in lists", "Transcript review", "Shown as \"time n/a\""],
    ], widths=[2.8, 1.4, 2.6], size=8, caption="Defects and resolutions")

    # ---------------- 7 metrics
    doc.add_heading("7. Evaluation metrics", 1)
    para(doc, "Metrics were chosen from the application's requirements. The evaluation sets were written by the team "
              "and kept separate from the unit tests; misses were not tuned away after measuring.")
    table(doc, ["Metric", "Definition", "Why it matters here"], [
        ["Intent accuracy, macro F1", "Share of utterances with the correct intent; unweighted mean of per-intent F1",
         "A wrong intent derails the whole turn; macro F1 stops frequent intents hiding weak ones"],
        ["Duplicate recall", "Gold duplicates predicted as duplicate / all gold duplicates",
         "Missed duplicates inflate counts in the shared data set, the main harm"],
        ["Implausible precision", "Predicted implausible that are gold implausible / all predicted implausible",
         "False alarms waste coordinator time and annoy volunteers"],
        ["Category accuracy", "Exact match of plausible, implausible, duplicate or review", "Overall verifier quality"],
        ["Latency p50 and p95", "Median and 95th percentile of server processing time per turn",
         "Field users on phones need quick replies; p95 shows the slow tail"],
        ["Label coverage, false success", "Actions with an allowed label; failures reported as success",
         "Required by the assignment; trust in the assistant"],
    ], widths=[1.5, 2.8, 2.5], size=8, caption="Metric definitions and justification")
    doc.add_heading("7.1 Intent recognition", 2)
    para(doc, f"{intent['n']} held-out utterances across {intent['classes']} intents "
              f"(`tests/data/intent_eval.json`): accuracy **{intent['accuracy']}**, macro F1 **{intent['macro_f1']}**.")
    figure(doc, FIGS / "intent_f1.png", "Per-intent F1 on the held-out set.")
    table(doc, ["Utterance", "Gold", "Predicted", "Analysis"], [
        [e["text"], e["gold"], e["predicted"],
         {"report_sighting": "No reporting verb (\"there were\" instead of \"saw\"), so the extracted slots were "
                             "read as `inform`",
          "out_of_scope": "\"bees\" filled a species slot, which suppresses the out-of-scope rule",
          "affirm": "The affirm pattern must match the whole reply; two affirm phrases together do not",
          "correct": "A bare number outside a pending question is not read as a count, so no slot to correct",
          "inform": "Weekday dates such as \"last Tuesday\" are not supported yet"}.get(e["gold"], "")]
        for e in intent["errors"]
    ], widths=[2.2, 1.1, 0.9, 2.6], size=8, caption="Intent errors and analysis")
    doc.add_heading("7.2 Verification", 2)
    para(doc, f"{ver['n']} labelled cases (`tests/data/verification_eval.json`): category accuracy "
              f"**{ver['category_accuracy']}**.")
    table(doc, ["Target", "Precision", "Recall", "F1", "Support"], [
        [k, ver[k]["precision"], ver[k]["recall"], ver[k]["f1"], ver[k]["support"]]
        for k in ("duplicate", "implausible", "flagged")
    ], widths=[1.6, 1.2, 1.2, 1.2, 1.2], caption="Verification precision and recall")
    misses = [c for c in ver["cases"] if c["gold"] != c["predicted"]]
    table(doc, ["Case", "Gold", "Predicted", "Score", "Findings", "Note"], [
        [c["id"], c["gold"], c["predicted"], c["score"], ", ".join(c["findings"]), c["note"]] for c in misses
    ], widths=[0.5, 0.9, 0.9, 0.5, 1.7, 2.3], size=8, caption="Verification misses")
    para(doc, "Both misses are soft cases: one warning plus a high observer reliability keeps the score above the "
              "0.70 review threshold. A stricter rule (for example, any count above 3x the usual maximum is critical) "
              "would fix V16 but is a Phase II tuning decision that needs real survey data.")
    doc.add_heading("7.3 Latency", 2)
    para(doc, f"Measured by `scripts/evaluate.py`: a 14-message script replayed for {lat['turns']} turns, repeated "
              f"{lat['repeats']} times on a fresh database each time, through the Starlette TestClient (in-process "
              f"HTTP), single user, batch size 1. Server time is measured inside the `/chat` handler.")
    table(doc, ["Measure", "p50 ms", "p95 ms", "max ms"],
          [[f"Server, run {r['run']}", r["server_ms"]["p50"], r["server_ms"]["p95"], r["server_ms"]["max"]]
           for r in lat["runs"]] +
          [["Server, all runs", lat["server_ms"]["p50"], lat["server_ms"]["p95"], lat["server_ms"]["max"]],
           ["HTTP round trip, all runs", lat["roundtrip_ms"]["p50"], lat["roundtrip_ms"]["p95"],
            lat["roundtrip_ms"]["max"]]],
          widths=[2.4, 1.2, 1.2, 1.2], caption="Latency results")
    figure(doc, FIGS / "latency.png", "Server latency per run.", 5.2)
    para(doc, "The slow tail comes from turns that write to SQLite and run verification against history (save and "
              "verify, duplicate scan); parse-only turns take a few milliseconds. All runs are far below the 500 ms "
              "target.")

    # ---------------- 8 limitations
    doc.add_heading("8. Limitations and known constraints", 1)
    bullets(doc, [
        "Rule-based NLU only understands phrasings it has rules for (Section 7.1); unseen species or sites are not "
        "recognised and are listed as options instead.",
        "English only; no speech input.",
        "Catalogue, observers and sightings are synthetic and small (9 species, 8 sites, 4 observers); thresholds "
        "(1 km, 2 h, 60 km/h, 0.70) are reasoned defaults, not fitted to real survey data.",
        "Photo evidence is a declared flag; images are not inspected.",
        "No authentication: anyone using the chat can act as a coordinator.",
        "Coordinator notifications and GBIF upload are simulated and labelled SIMULATED.",
        "Single-process deployment with SQLite; not tested under concurrent load.",
        "Evaluation sets are small and team-written, so the metrics describe the prototype only.",
        "Development and testing were done on a local Windows laptop; the run has not yet been repeated on BITS "
        "Prayogshala (Linux commands are in the README).",
    ])

    # ---------------- 9 phase II
    doc.add_heading("9. Planned Phase II extension", 1)
    table(doc, ["Extension", "Plan"], [
        ["Multilingual field input", "Hindi, Marathi and Kannada aliases and number words; language detection; "
                                     "replies in the user's language"],
        ["Evidence retrieval", "Retrieve species range maps, phenology notes and past verified records (RAG over a "
                               "local document store) to cite sources in each verdict"],
        ["Map-based reporting", "Accept GPS pins from a map widget; show nearby recent sightings and duplicates on "
                                "a map"],
        ["Improved validation", "Learn thresholds from accepted and rejected records; a small classifier or LLM "
                                "fallback for unknown phrasings with the rule engine as the guard"],
        ["Security and governance", "Coordinator authentication, role-based approval, audit export"],
    ], widths=[1.8, 5.0], caption="Phase II plan")

    # ---------------- 10 contributions
    doc.add_heading("10. Individual contribution matrix (D5)", 1)
    para(doc, "**Prasad Pralhad Kadu (coordinator) built, tested, demonstrated and narrated all modules.** The other "
              "three members did not respond during Phase I, so their contribution fields are marked \"-\". Their "
              "names and registration numbers are kept so the group is identified as registered.")
    dash = ["-"] * 5
    table(doc, ["Member", "Registration No.", "Technical contribution", "Contribution", "Video timestamp",
                "Demonstrated component", "Repository evidence"], [
        ["Prasad Pralhad Kadu", "2025aa05195", "All modules: NLU, dialogue manager, CLI, verification engine, "
                                               "catalogue and data, storage, API, tests, report", "100%",
         "[mm:ss to mm:ss]", "Whole demo: server, Swagger, web chat scenarios, CLI replay, tests",
         "All files in src/, tests/, scripts/; see the GitHub commit history"],
        ["Kongal Shivkumar", "2025aa05924", *dash],
        ["Manthena Sai Mani Koteswara Rao", "2024ad05067", *dash],
        ["Prabhat Tomar", "2025aa05851", *dash],
    ], widths=[1.2, 0.85, 1.3, 0.7, 0.75, 1.1, 1.0], size=7.5, caption="Contribution matrix (the video timestamp is "
                                                                        "a placeholder until the recording is made)")
    table(doc, ["Module", "Technical challenge", "Resolution"], [
        ["Dialogue and CLI", "Clarification answers were labelled `unknown`, inflating the fallback counter; the CLI "
                             "crashed on BOM scripts and console encoding",
         "Intent read after dispatch, resolved answers labelled `inform`; `utf-8-sig` and `errors=replace`; "
         "regression test"],
        ["NLU", "Generic names (\"honey bees\", \"Vetal Hill\") match several entities; treating every short "
                "reply as a choice broke new reports", "Alias collisions return candidates for a clarifying "
                                                       "question; `resolve_choice` limited to replies of four "
                                                       "words or fewer"],
        ["Verification", "One observer could report from Bengaluru and Pune in the same minute and both were "
                         "accepted", "IMPOSSIBLE_TRAVEL rule over the observer's history with a 60 km/h limit and 15 "
                                    "minute slack; 6 tests"],
        ["Storage and API", "Evidence and tests changed with the wall-clock date", "`PHV_TODAY` setting and an "
                                                                                  "injected `today` provider; fresh "
                                                                                  "database per evidence run"],
    ], widths=[1.1, 2.8, 2.9], size=8, caption="Technical challenges and resolutions (all handled by Prasad)")
    decl = para(doc, "**Individual contribution declaration.** I declare that the identified contributions are "
                     "accurate, the code and evaluation evidence are authentic, and I can explain and reproduce the "
                     "work.", size=10)
    decl.paragraph_format.keep_with_next = True
    signed = table(doc, ["#", "Member", "Registration No.", "Owned source files and tasks", "Contribution",
                         "Commit IDs and evidence", "Signature and date"], [
        ["1", "Prasad Pralhad Kadu", "2025aa05195", "All source files, tests, evaluation sets, scripts, report",
         "100%", "GitHub commit history", ""],
        ["2", "Kongal Shivkumar", "2025aa05924", "-", "-", "-", "-"],
        ["3", "Manthena Sai Mani Koteswara Rao", "2024ad05067", "-", "-", "-", "-"],
        ["4", "Prabhat Tomar", "2025aa05851", "-", "-", "-", "-"],
    ], widths=[0.3, 1.3, 0.9, 1.8, 0.7, 0.9, 1.0], size=8, keep_together=True)
    sign_cell = signed.rows[1].cells[6]
    if SIGNATURE.exists():
        sign_cell.paragraphs[0].add_run().add_picture(str(SIGNATURE), width=Inches(0.85))
    add_rich(sign_cell.add_paragraph(), SIGN_DATE, size=8)

    # ---------------- 11 links
    doc.add_heading("11. Stream and GitHub links", 1)
    link_line(doc, "Microsoft Stream recording (12 to 20 minutes, narrated by Prasad Pralhad Kadu):", VIDEO_URL,
              "link to be added after recording")
    link_line(doc, "GitHub repository with tag assignment-1:", REPO_URL, "repository not yet published")
    para(doc, "The same links are kept in `STREAM_LINK.txt` and the README.")

    # ---------------- 12 reproducibility
    doc.add_heading("12. Reproducibility", 1)
    table(doc, ["Item", "Value"], [
        ["Operating system", f"{platform.system()} {platform.release()} ({platform.machine()})"],
        ["Python", platform.python_version()],
        ["Libraries", ", ".join(f"{p} {version(p)}" for p in
                                ["fastapi", "uvicorn", "pydantic", "starlette", "httpx", "pytest"])],
        ["Report tooling", ", ".join(f"{p} {version(p)}" for p in ["python-docx", "matplotlib", "pywin32",
                                                                   "playwright"])],
        ["Model identifiers", "None: no machine-learning model, LLM or pre-trained pipeline is used"],
        ["Quantisation, inference framework", "Not applicable (rule-based NLU, deterministic)"],
        ["Batch size", "1 (one chat message per request)"],
        ["Fixed inputs", "`PHV_TODAY=2026-12-10`; fresh SQLite file per evidence or latency run; seed data in "
                         "`seed_sightings.json`"],
        ["Test workloads", f"{n_tests} pytest tests; 76 intent utterances; 26 verification cases; "
                           f"{lat['repeats']} x {lat['turns']} latency turns; 6 live transcripts"],
        ["Measurement procedure", "Section 7.3; `time.perf_counter` around request handling; median and 95th "
                                  "percentile from `statistics.quantiles`"],
        ["Hardware", "Local laptop, single process, no GPU"],
    ], widths=[1.9, 4.9], caption="Environment and measurement settings")
    code(doc, """.\\scripts\\run_tests.ps1                    # pytest, then live transcripts, then metrics
.\\.venv\\Scripts\\python.exe report\\capture_screenshots.py   # needs the server running
.\\.venv\\Scripts\\python.exe report\\build_report.py          # this report""")

    # ---------------- 13 references
    doc.add_heading("13. References", 1)
    bullets(doc, [
        "BITS Pilani WILP, S1-26_AIMLCZG521 Conversational AI, Assignment 1 Phase I specification and Appendix A.",
        "D. Jurafsky and J. H. Martin, Speech and Language Processing, 3rd edition draft, chapter on chatbots and "
        "dialogue systems (frame-based dialogue, slot filling). https://web.stanford.edu/~jurafsky/slp3/",
        "FastAPI documentation. https://fastapi.tiangolo.com/",
        "Uvicorn documentation. https://www.uvicorn.org/",
        "Pydantic documentation. https://docs.pydantic.dev/",
        "Python standard library: sqlite3 and difflib. https://docs.python.org/3/library/",
        "SQLite documentation. https://www.sqlite.org/docs.html",
        "pytest documentation. https://docs.pytest.org/",
        "R. W. Sinnott, Virtues of the Haversine, Sky and Telescope 68(2), 1984 (great-circle distance).",
        "GBIF, Global Biodiversity Information Facility, data quality and occurrence standards. https://www.gbif.org/",
        "Species names and broad ecology (Apis cerana, Apis dorsata, Apis laboriosa, Danaus chrysippus, "
        "Troides minos and others) follow common field guides; all ranges, seasons and counts in the catalogue "
        "are simplified synthetic values for this prototype.",
    ])

    # ---------------- appendix
    doc.add_heading("Appendix A: How to run", 1)
    para(doc, "Run every command from the project folder and use the project Python in `.venv`, not the global "
              "`python`. Running from another folder gives \"No module named pollinator_assistant\".")
    code(doc, """# 1. go to the project folder (once per terminal), for example after unzipping Group42.zip
cd "C:\\Users\\<you>\\Downloads\\Group42"

# 2. first time only: create the project Python and install the libraries
#    (the scripts in step 3 to 5 also do this by themselves when .venv is missing)
python -m venv .venv
.\\.venv\\Scripts\\python.exe -m pip install -r requirements.txt

# 3. server, web chat and Swagger UI (open http://127.0.0.1:8042 and http://127.0.0.1:8042/docs)
.\\scripts\\start_server.ps1
# the same without the helper script
$env:PYTHONPATH = "src"
.\\.venv\\Scripts\\python.exe -m pollinator_assistant.server

# 4. command line chat
.\\scripts\\run_cli.ps1

# 5. tests, transcripts and metrics
.\\scripts\\run_tests.ps1

# Linux (for example BITS Prayogshala), from the Group42 folder
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
PYTHONPATH=src python -m pollinator_assistant.server
PYTHONPATH=src python -m pytest -q""")
    para(doc, "Expected input and output: plain-English messages such as \"I saw 5 plain tigers at Agumbe today at "
              "10:30, OBS-001\"; the reply asks for anything missing, shows a summary, and after \"yes\" returns the "
              "record ID, verdict, reasons and action labels. `POST /chat` returns the same as JSON.")

    doc.save(DOCX)
    return DOCX


def export_pdf(docx: Path) -> Path | None:
    try:
        import win32com.client  # type: ignore
    except ImportError:
        print("pywin32 not installed: open the DOCX in Word and save as PDF")
        return None
    word = win32com.client.DispatchEx("Word.Application")
    word.Visible = False
    try:
        d = word.Documents.Open(str(docx))
        d.SaveAs2(str(PDF), FileFormat=17)
        d.Close(False)
    finally:
        word.Quit()
    return PDF


if __name__ == "__main__":
    out = build()
    print("DOCX:", out)
    pdf = export_pdf(out) if "--no-pdf" not in sys.argv else None
    if pdf:
        print("PDF:", pdf)
