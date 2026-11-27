"""Build the Sakthi Hackathon Round 2 deck for ZeroTrace from the official template.
Usage: python scripts/build_deck.py  (needs python-pptx and Pillow)
Output: /Users/home/College/Sakthi Hack/ZeroTrace_Porygon_PS-036.pptx
"""
import copy
from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

ROOT = Path("/Users/home/College/Sakthi Hack")
TEMPLATE = ROOT / "Sakthi_Hackathon_Round2_PPT_Template.pptx"
OUT = ROOT / "ZeroTrace_Porygon_PS-036.pptx"
SHOTS = ROOT / "zerotrace/docs/screenshots"
TMP = Path("/tmp/zt_deck")
TMP.mkdir(exist_ok=True)

ORANGE = RGBColor(0xEF, 0x7D, 0x22)
ORANGE_LT = RGBColor(0xFD, 0xEB, 0xDC)
DARK = RGBColor(0x1F, 0x2A, 0x37)
GREY = RGBColor(0x55, 0x5F, 0x6D)
GREY_LT = RGBColor(0xF2, 0xF3, 0xF5)
LINE = RGBColor(0xD1, 0xD5, 0xDB)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
GREEN = RGBColor(0x15, 0x80, 0x3D)
FONT = "Arial"

TEAM = "Team Porygon"
LEAD = "Shane Israel"
MEMBERS = "Aneesh S Nikam, Sham Sundar S K"
PS_ID = "PS-036"
THEME = "AI/ML & Predictive Decision Support (THEME-04)"
PS_TITLE = ("ABT-CPD Zero Customer Complaint – AI-Based Complaint Analytics, "
            "Root Cause Identification & Prediction System")


# ---------- helpers ----------
def remove(shape):
    el = shape._element
    el.getparent().remove(el)


def style_run(run, size, bold=False, color=DARK, italic=False):
    f = run.font
    f.size = Pt(size)
    f.bold = bold
    f.italic = italic
    f.name = FONT
    f.color.rgb = color


def write(tf, paras, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, margin=0.08):
    """paras: list of (text, size, bold, color) or (text, size, bold, color, bullet)."""
    tf.clear()
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.auto_size = None
    for side in ("margin_left", "margin_right"):
        setattr(tf, side, Inches(margin))
    tf.margin_top = tf.margin_bottom = Inches(0.04)
    for i, p in enumerate(paras):
        text, size, bold, color = p[:4]
        bullet = p[4] if len(p) > 4 else False
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        para.alignment = align
        para.space_after = Pt(3)
        run = para.add_run()
        run.text = ("• " if bullet else "") + text
        style_run(run, size, bold, color)


def box(slide, x, y, w, h, paras, fill=None, line=None, shape=MSO_SHAPE.ROUNDED_RECTANGLE,
        align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, margin=0.08, radius=0.08):
    s = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        s.adjustments[0] = radius
    if fill is None:
        s.fill.background()
    else:
        s.fill.solid()
        s.fill.fore_color.rgb = fill
    if line is None:
        s.line.fill.background()
    else:
        s.line.color.rgb = line
        s.line.width = Pt(1)
    s.shadow.inherit = False
    write(s.text_frame, paras, align, anchor, margin)
    return s


def text(slide, x, y, w, h, paras, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, margin=0.02):
    t = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    write(t.text_frame, paras, align, anchor, margin)
    return t


def arrow(slide, x1, y1, x2, y2, color=GREY, width=1.5):
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    c.line.color.rgb = color
    c.line.width = Pt(width)
    ln = c.line._get_or_add_ln()
    tail = ln.makeelement(qn("a:tailEnd"), {"type": "triangle", "w": "med", "len": "med"})
    ln.append(tail)
    return c


def set_title(slide, title):
    for sh in slide.placeholders:
        if sh.placeholder_format.idx == 0:
            tf = sh.text_frame
            tf.clear()
            r = tf.paragraphs[0].add_run()
            r.text = title
            r.font.size = Pt(30)
            r.font.bold = True
            r.font.name = FONT
            r.font.color.rgb = DARK
            return sh


def footer_tag(slide):
    text(slide, 3.05, 7.16, 3.9, 0.28, [(f"{PS_ID} · {TEAM}", 10, True, WHITE)], align=PP_ALIGN.CENTER,
         anchor=MSO_ANCHOR.MIDDLE)


def clone_slide(prs, src):
    """Copy a template content slide (title, date, slide number) to a new slide at the end."""
    new = prs.slides.add_slide(src.slide_layout)
    for sh in list(new.shapes):
        remove(sh)
    for sh in src.shapes:
        new.shapes._spTree.insert_element_before(copy.deepcopy(sh._element), "p:extLst")
    return new


def move_slide(prs, slide, index):
    lst = prs.slides._sldIdLst
    for sid in lst:
        if prs.slides.get(int(sid.get("id"))) is slide:
            lst.remove(sid)
            lst.insert(index, sid)
            return


def delete_slide(prs, slide):
    lst = prs.slides._sldIdLst
    for sid in list(lst):
        if prs.slides.get(int(sid.get("id"))) is slide:
            prs.part.drop_rel(sid.get(qn("r:id")))
            lst.remove(sid)
            return


def crop(src, box_px, name):
    out = TMP / name
    Image.open(src).crop(box_px).save(out)
    return out


def picture(slide, path, x, y, w=None, h=None):
    kw = {}
    if w:
        kw["width"] = Inches(w)
    if h:
        kw["height"] = Inches(h)
    p = slide.shapes.add_picture(str(path), Inches(x), Inches(y), **kw)
    p.line.color.rgb = LINE
    p.line.width = Pt(0.75)
    return p


# ---------- build ----------
prs = Presentation(str(TEMPLATE))
s_title, s_idea, s_tech, s_feas, s_impact, s_refs, s_instr, s_thanks = list(prs.slides)

# Strip the instruction rectangles from the content slides.
for s in (s_idea, s_tech, s_feas, s_impact, s_refs):
    for sh in list(s.shapes):
        if not sh.is_placeholder:
            remove(sh)

# Extra content slides cloned from the Technical Approach layout (keeps footer and number).
s_flow = clone_slide(prs, s_tech)
s_ai = clone_slide(prs, s_tech)
s_proto = clone_slide(prs, s_tech)

# ===== Slide 1: title table =====
table = next(sh for sh in s_title.shapes if sh.has_table).table
tbl = table._tbl
proto_row = tbl.tr_lst[2]
for _ in range(2):
    tbl.append(copy.deepcopy(proto_row))
values = [
    ("Problem Statement ID", PS_ID),
    ("Submission Team ID", "SKH2-2026-00910"),
    ("Team Name", "Porygon"),
    ("Theme", THEME),
    ("Problem Statement Title", PS_TITLE),
    ("College Name", "Coimbatore Institute of Technology"),
    ("Team Lead", LEAD),
    ("Team Members", MEMBERS),
]
row_h = [0.4, 0.4, 0.4, 0.45, 0.75, 0.4, 0.4, 0.45]
for i, (k, v) in enumerate(values):
    row = table.rows[i]
    row.height = Inches(row_h[i])
    for j, val in enumerate((k, v)):
        tf = row.cells[j].text_frame
        tf.clear()
        r = tf.paragraphs[0].add_run()
        r.text = val
        style_run(r, 14 if j == 0 else 14, bold=(j == 0), color=DARK)
        row.cells[j].vertical_anchor = MSO_ANCHOR.MIDDLE

# ===== Slide 2: idea =====
set_title(s_idea, "ZeroTrace: catch, trace, fix, care")
footer_tag(s_idea)
text(s_idea, 0.5, 1.35, 9.0, 0.5, [(
    "Every complaint is treated as a signal of a wider incident, not an isolated record.", 15, True, ORANGE)])
cols = [
    ("The gap", [
        "19 years of complaints, mostly used for reports",
        "Line faults are fixed on the spot, so history mostly predicts solved problems",
        "New defects break any model trained only on the past",
    ]),
    ("Our idea", [
        "Group overlapping complaints into one incident",
        "Trace the affected batches, serials and customers",
        "Guide a series of root-cause checks",
        "Look after customers while the fix is underway",
    ]),
    ("How it meets PS-036", [
        "Classify, Pareto and find recurring issues (history)",
        "Link product, customer, batch and cause",
        "Risk score, forecast and preventive actions",
        "Dashboard, alerts and KPIs",
    ]),
]
cx = 0.5
for head, items in cols:
    box(s_idea, cx, 1.95, 2.9, 0.45, [(head, 15, True, WHITE)], fill=DARK, anchor=MSO_ANCHOR.MIDDLE,
        align=PP_ALIGN.CENTER, radius=0.15)
    box(s_idea, cx, 2.45, 2.9, 2.35, [(t, 12.5, False, DARK, True) for t in items], fill=GREY_LT,
        margin=0.12, radius=0.04)
    cx += 3.05
text(s_idea, 0.5, 5.05, 9.0, 0.35, [("What makes it different", 14, True, DARK)])
chips = [
    ("Explainable links", "every link shows its evidence"),
    ("Batch blast radius", "confirmed / potential / unverified"),
    ("Customer care in parallel", "quick, fair remedy within policy limits"),
    ("Humans decide", "money, quarantine, safety"),
]
cx = 0.5
for head, sub in chips:
    box(s_idea, cx, 5.45, 2.18, 1.05, [(head, 12.5, True, ORANGE), (sub, 11, False, DARK)],
        fill=ORANGE_LT, anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER, margin=0.06)
    cx += 2.27

# ===== Slide 3: how it works =====
set_title(s_flow, "How it works")
footer_tag(s_flow)
stages = [
    ("1  Capture", ["Import 19-yr history (CSV/SQL)", "New complaints via form/API", "Data-quality score per record"]),
    ("2  Understand", ["Multi-label category + confidence", "Safety keywords flagged", "Novel symptoms flagged"]),
    ("3  Connect", ["Shared lot, batch, line, supplier", "Time window + similar wording", "One incident, evidence per link"]),
    ("4  Trace", ["Batches, serials, deliveries, customers", "Missing batch: ranked candidates", "Containment proposal"]),
    ("5  Act & learn", ["Ordered root-cause checks", "Remedy recommended per policy", "Verified cause feeds back"]),
]
w, gap, x0 = 1.78, 0.04, 0.5
for i, (head, items) in enumerate(stages):
    x = x0 + i * (w + gap)
    shape = MSO_SHAPE.PENTAGON if i == 0 else MSO_SHAPE.CHEVRON
    s = box(s_flow, x, 1.45, w + 0.12, 0.6, [(head, 12, True, WHITE)], fill=ORANGE if i % 2 == 0 else DARK,
            shape=shape, anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER, margin=0.0)
    s.text_frame.word_wrap = False
    box(s_flow, x, 2.15, w, 1.75, [(t, 11, False, DARK, True) for t in items], fill=GREY_LT,
        margin=0.08, radius=0.05)
box(s_flow, 0.5, 4.0, 9.0, 0.45, [(
    "Human approval gate: no money, quarantine release, safety claim or batch link is decided by the system alone.",
    12, True, WHITE)], fill=GREEN, anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER, radius=0.2)
text(s_flow, 0.5, 4.6, 9.0, 0.35, [("Worked example (edge-test scenario from our proposal)", 14, True, DARK)])
ex = [
    ("5 complaints", "48 h, 2 products, 2 lines,\ndifferent wording"),
    ("1 incident", "linked via shared\nsupplier lot L-7701"),
    ("1 missing batch", "candidates B402 74%,\nB380 26%: a person picks"),
    ("Hold proposed", "B401, B402, B205, B206\n+ lot L-7701, awaits QM"),
]
cx = 0.5
for i, (head, sub) in enumerate(ex):
    box(s_flow, cx, 5.0, 2.05, 1.3, [(head, 14, True, ORANGE), (sub, 11, False, DARK)], fill=None, line=ORANGE,
        anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER)
    if i < 3:
        arrow(s_flow, cx + 2.07, 5.65, cx + 2.3, 5.65, color=ORANGE)
    cx += 2.32

# ===== Slide 4: technical approach =====
set_title(s_tech, "Technical approach")
footer_tag(s_tech)
text(s_tech, 0.5, 1.35, 4.3, 0.4, [("Technology stack", 15, True, ORANGE)])
stack = [
    ("Backend", "Python 3.12, FastAPI (72 role-gated APIs)"),
    ("Data", "SQLite now, PostgreSQL + pgvector for pilot"),
    ("NLP / ML", "scikit-learn: TF-IDF + SVD embeddings, logistic regression"),
    ("Frontend", "React + Vite dashboard"),
    ("LLM (optional)", "Rewords drafts only, behind a fact lock"),
    ("Security", "Role-based access, hash-chained audit log"),
    ("Runs on", "One laptop, offline, no GPU"),
]
y = 1.8
for k, v in stack:
    box(s_tech, 0.5, y, 1.35, 0.52, [(k, 11.5, True, WHITE)], fill=DARK, anchor=MSO_ANCHOR.MIDDLE, radius=0.1)
    box(s_tech, 1.9, y, 2.9, 0.52, [(v, 11, False, DARK)], fill=GREY_LT, anchor=MSO_ANCHOR.MIDDLE, radius=0.1)
    y += 0.6
text(s_tech, 5.1, 1.35, 4.4, 0.4, [("Methodology", 15, True, ORANGE)])
method = [
    ("Rules first, AI where it earns trust", "Joins, time windows and check lists are deterministic and auditable."),
    ("Hypothesis ≠ fact", "Root causes stay hypotheses until a person records evidence."),
    ("Never guess a batch", "Missing batch numbers produce ranked candidates for a human."),
    ("Honest prediction", "Forecast shown only if it beats a same-month-last-year baseline."),
    ("Proven on unseen data", "Correlation checked on 9 held-out synthetic datasets."),
]
y = 1.8
for head, sub in method:
    box(s_tech, 5.1, y, 4.4, 0.8, [(head, 12, True, DARK), (sub, 10.5, False, GREY)], fill=None, line=LINE,
        anchor=MSO_ANCHOR.MIDDLE)
    y += 0.86

# ===== Slide 5: AI flow =====
set_title(s_ai, "AI flow")
footer_tag(s_ai)
lanes = [
    ("Understand", 0.5, [
        ("Embeddings", "TF-IDF word + char → SVD, 128-d"),
        ("Classifier", "logistic regression, calibrated, multi-label"),
        ("Novelty", "distance to nearest past complaints"),
        ("Safety rules", "whole-word keywords, biased to flag"),
    ]),
    ("Connect", 2.85, [
        ("Correlation score", "lot × specificity, batch, line, supplier, time, text"),
        ("Decision", "≥ 0.55 and matches the incident's main shared entity"),
        ("Incident", "every link shows its evidence"),
        ("Watch link", "weak overlap, a person can merge"),
    ]),
    ("Act", 5.2, [
        ("Risk score", "severity, exposure, recurrence; uncertainty separate"),
        ("Check engine", "ordered root-cause checks"),
        ("Remedy engine", "policy rules + approval tiers"),
        ("LLM (optional)", "rewords; fact lock or template"),
    ]),
]
lane_w = 2.2
for name, x, items in lanes:
    box(s_ai, x, 1.4, lane_w, 0.42, [(name, 13, True, WHITE)], fill=ORANGE, anchor=MSO_ANCHOR.MIDDLE,
        align=PP_ALIGN.CENTER, radius=0.2)
    y = 1.92
    for head, sub in items:
        box(s_ai, x, y, lane_w, 0.82, [(head, 11.5, True, DARK), (sub, 10, False, GREY)], fill=GREY_LT,
            anchor=MSO_ANCHOR.MIDDLE, radius=0.06)
        y += 0.9
for x in (0.5 + lane_w, 2.85 + lane_w, 5.2 + lane_w):
    arrow(s_ai, x + 0.02, 3.65, x + 0.13, 3.65, color=ORANGE, width=2.25)
box(s_ai, 7.55, 1.4, 1.95, 1.8, [("Human approval", 13, True, WHITE),
                                 ("money · quarantine · safety · batch links · labels", 10.5, False, WHITE)],
    fill=GREEN, anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER)
box(s_ai, 7.55, 3.35, 1.95, 2.17, [("Learn", 13, True, WHITE),
                                   ("Verified causes, merges and labels retrain the models", 10.5, False, WHITE),
                                   ("Monthly forecast vs baseline", 10.5, True, WHITE)],
    fill=DARK, anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER)
arrow(s_ai, 8.52, 3.2, 8.52, 3.35, color=GREY, width=2)
box(s_ai, 0.5, 5.6, 9.0, 0.7, [(
    "Input: complaint text + product, batch, serial, date.   Output: an explained incident, its scope, "
    "ordered checks and a customer remedy, all waiting for a person to approve.", 11.5, False, DARK)],
    fill=ORANGE_LT, anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER)
text(s_ai, 0.5, 6.4, 9.0, 0.3, [(
    "Feedback loop: approved outcomes → retraining → better classification and correlation next time.",
    10, False, GREY, False)], align=PP_ALIGN.CENTER)

# ===== Slide 6: working prototype =====
set_title(s_proto, "Working prototype")
footer_tag(s_proto)
shots = [
    (SHOTS / "01-incident-command-centre.png", (0, 60, 1000, 480), "cc.png",
     "Command centre: incidents ranked by risk; scope split by status"),
    (SHOTS / "02-incident-overview-explanation.png", (728, 975, 1416, 1290), "why.png",
     "Why linked: every piece of shared evidence and its weight"),
    (SHOTS / "02-incident-overview-explanation.png", (728, 612, 1416, 860), "batch.png",
     "Missing batch: ranked candidates, a person confirms"),
]
img_w = 4.4
pos = [(0.5, 1.4), (5.1, 1.4), (0.5, 3.95)]
for (src, bx, name, cap), (x, y) in zip(shots, pos):
    path = crop(src, bx, name)
    h = img_w * (bx[3] - bx[1]) / (bx[2] - bx[0])
    picture(s_proto, path, x, y, w=img_w)
    text(s_proto, x, y + h + 0.04, img_w, 0.3, [(cap, 10, False, GREY)])
results = [
    ("1 incident", "5 complaints, 2 products"),
    ("9 / 9", "held-out sets keep decoy out"),
    ("362", "automated tests pass"),
    ("≤ 185 ms", "p95 API, 24k complaints"),
]
for i, (big, sub) in enumerate(results):
    x = 5.1 + (i % 2) * 2.24
    yy = 3.95 + (i // 2) * 0.98
    box(s_proto, x, yy, 2.16, 0.88, [(big, 17, True, ORANGE), (sub, 10, False, DARK)], fill=ORANGE_LT,
        anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER, margin=0.04)
box(s_proto, 0.5, 6.0, 9.0, 0.5, [(
    "Live demo loop replays the edge-test scenario over a synthetic 19-year history of 24,000 complaints.",
    11.5, True, WHITE)], fill=DARK, anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER, radius=0.2)

# ===== Slide 7: feasibility =====
set_title(s_feas, "Feasibility and viability")
footer_tag(s_feas)
feas = [
    ("Built", "working end-to-end prototype"),
    ("Light", "laptop, offline, no GPU, free tools"),
    ("Fits today's data", "uses complaint, batch and delivery records ABT-CPD already keeps"),
]
cx = 0.5
for head, sub in feas:
    box(s_feas, cx, 1.4, 2.9, 0.9, [(head, 14, True, WHITE), (sub, 10.5, False, WHITE)], fill=DARK,
        anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER)
    cx += 3.05
box(s_feas, 0.5, 2.5, 3.6, 0.42, [("Challenge / risk", 13, True, WHITE)], fill=ORANGE, anchor=MSO_ANCHOR.MIDDLE,
    radius=0.15)
box(s_feas, 4.2, 2.5, 5.3, 0.42, [("How we handle it", 13, True, WHITE)], fill=ORANGE, anchor=MSO_ANCHOR.MIDDLE,
    radius=0.15)
risks = [
    ("Messy 19-year records", "Quality score and reject log per row; gaps are shown, never filled in"),
    ("Missing batch numbers", "Ranked candidate batches; a person confirms with a reason"),
    ("False links between complaints", "Rare lots weigh more; weak matches become watch links; merge/split"),
    ("Brand-new defects", "Novelty detection plus correlation on shared lots, not past labels"),
    ("AI making things up", "LLM only rewords; fact lock; causes need recorded evidence"),
]
y = 3.0
for k, v in risks:
    box(s_feas, 0.5, y, 3.6, 0.62, [(k, 12, True, DARK)], fill=GREY_LT, anchor=MSO_ANCHOR.MIDDLE, radius=0.08)
    box(s_feas, 4.2, y, 5.3, 0.62, [(v, 11, False, DARK)], fill=None, line=LINE, anchor=MSO_ANCHOR.MIDDLE,
        radius=0.08)
    y += 0.68
text(s_feas, 0.5, 6.42, 9.0, 0.35, [(
    "Pilot path: connect real ABT-CPD exports, agree risk weights and remedy caps with the quality team.",
    11, False, GREY)])

# ===== Slide 8: impact =====
set_title(s_impact, "Impacts and benefits")
footer_tag(s_impact)
text(s_impact, 0.5, 1.35, 9.0, 0.4, [("KPIs on the road to zero complaints", 15, True, ORANGE)])
kpis = [
    ("MTTD", "time to detect an incident"),
    ("MTTC", "time to contain it"),
    ("Trace coverage", "% complaints linked to a batch"),
    ("Recurrence", "repeat after corrective action"),
    ("Resolution time", "time to the customer's remedy"),
    ("Complaints / M units", "normalised by units shipped"),
]
for i, (k, v) in enumerate(kpis):
    x = 0.5 + (i % 3) * 3.05
    y = 1.8 + (i // 3) * 0.95
    box(s_impact, x, y, 2.9, 0.85, [(k, 14, True, DARK), (v, 10.5, False, GREY)], fill=GREY_LT,
        anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER)
text(s_impact, 0.5, 3.8, 9.0, 0.4, [("Who benefits", 15, True, ORANGE)])
ben = [
    ("Customers", ["Acknowledged fast", "Remedy before the root-cause report", "Safer products"]),
    ("Quality & operations", ["Overlaps spotted as complaints arrive", "Precise batch scope, smaller holds",
                              "Fixes checked for effectiveness"]),
    ("Business & environment", ["Lower cost of poor quality", "Trust and repeat orders",
                                "Less scrap from blanket recalls"]),
]
cx = 0.5
for head, items in ben:
    box(s_impact, cx, 4.25, 2.9, 0.42, [(head, 13, True, WHITE)], fill=DARK, anchor=MSO_ANCHOR.MIDDLE,
        align=PP_ALIGN.CENTER, radius=0.15)
    box(s_impact, cx, 4.72, 2.9, 1.3, [(t, 11.5, False, DARK, True) for t in items], fill=ORANGE_LT,
        margin=0.12, radius=0.05)
    cx += 3.05

# ===== Slide 9: references =====
set_title(s_refs, "Research and references")
footer_tag(s_refs)
refs = [
    ("Quality standards", [
        "ISO 9001:2015, clause 10.2: nonconformity and corrective action",
        "ISO 22005:2007: traceability in the feed and food chain",
        "8D problem solving; Ishikawa diagrams and 5 Whys",
    ]),
    ("Methods", [
        "Juran: Pareto principle for quality",
        "Page, E.S. (1954), Continuous Inspection Schemes, Biometrika 41 (CUSUM)",
        "scikit-learn: TF-IDF, TruncatedSVD, logistic regression (scikit-learn.org)",
    ]),
    ("Customer care benchmark", [
        "Hassle-free returns: fixed return window, simple online request, remedy without long disputes",
        "Inspiration, a consumer-hardware refund policy: store.steampowered.com/hardware_order_terms",
    ]),
    ("Our project documents", [
        "ZeroTrace solution proposal and technical requirements document (TRD)",
        "Prototype repository with test, verification and deviation reports",
    ]),
]
y = 1.4
for head, items in refs:
    text(s_refs, 0.5, y, 9.0, 0.35, [(head, 14, True, ORANGE)])
    y += 0.38
    t = text(s_refs, 0.6, y, 8.9, 0.3 * len(items), [(i, 12, False, DARK, True) for i in items])
    y += 0.3 * len(items) + 0.2

# ===== Slide 10: thank you =====
for sh in s_thanks.shapes:
    if sh.is_placeholder and sh.placeholder_format.idx == 1:
        tf = sh.text_frame
        tf.clear()
        write(tf, [("", 12, False, DARK)])
text(s_thanks, 1.3, 3.5, 6.1, 1.4, [
    (f"{TEAM}", 20, True, ORANGE),
    (f"{LEAD} (Team Lead) · {MEMBERS}", 14, False, DARK),
    ("Coimbatore Institute of Technology · Team ID SKH2-2026-00910", 12, False, GREY),
    (f"{PS_ID} · {THEME}", 12, False, GREY),
], align=PP_ALIGN.CENTER)

# ----- order and cleanup -----
delete_slide(prs, s_instr)
order = [s_title, s_idea, s_flow, s_tech, s_ai, s_proto, s_feas, s_impact, s_refs, s_thanks]
for i, s in enumerate(order):
    move_slide(prs, s, i)
prs.save(str(OUT))
print("saved", OUT, "slides:", len(prs.slides))
