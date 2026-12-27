"""Patient P&L PDF (one section per IP visit) – same privacy rules as the screens."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

NAVY = colors.HexColor("#1F3864")
FONT, FONT_B, RUPEE = "Helvetica", "Helvetica-Bold", "Rs "
for reg, bold in (("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),):
    try:
        pdfmetrics.registerFont(TTFont("DejaVu", reg))
        pdfmetrics.registerFont(TTFont("DejaVu-Bold", bold))
        pdfmetrics.registerFontFamily("DejaVu", normal="DejaVu", bold="DejaVu-Bold", italic="DejaVu", boldItalic="DejaVu-Bold")
        FONT, FONT_B, RUPEE = "DejaVu", "DejaVu-Bold", "₹"
    except Exception:  # noqa: BLE001 – font not installed: fall back to "Rs"
        pass


def T(text) -> str:
    """Escape for Paragraph markup and swap ₹ when the font cannot draw it."""
    t = str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return t if RUPEE == "₹" else t.replace("₹", "Rs ")
SS = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=SS["Heading1"], fontName=FONT_B, fontSize=14, textColor=NAVY)
H2 = ParagraphStyle("h2", parent=SS["Heading2"], fontName=FONT_B, fontSize=11, textColor=NAVY, spaceBefore=8)
BODY = ParagraphStyle("b", parent=SS["BodyText"], fontName=FONT, fontSize=8.5, leading=11)
SMALL = ParagraphStyle("s", parent=BODY, fontSize=7.5, textColor=colors.HexColor("#555555"))


def inr(x) -> str:
    if x is None:
        return "–"
    x = Decimal(str(x)).quantize(Decimal("1"))
    neg = x < 0
    s = str(abs(int(x)))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts) + "," + tail
    return f"({RUPEE}{s})" if neg else f"{RUPEE}{s}"


def pct(x) -> str:
    return "N/A" if x is None else f"{Decimal(str(x)):.1f}%"


def _table(data, widths, bold_rows=(), red_col=None):
    t = Table(data, colWidths=widths, repeatRows=1)
    st = [("FONT", (0, 0), (-1, -1), FONT, 8), ("BACKGROUND", (0, 0), (-1, 0), NAVY),
          ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONT", (0, 0), (-1, 0), FONT_B, 8),
          ("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#CCD3E0")),
          ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
    for r in bold_rows:
        st += [("FONT", (0, r), (-1, r), FONT_B, 8), ("BACKGROUND", (0, r), (-1, r), colors.HexColor("#EEF1F7"))]
    t.setStyle(TableStyle(st))
    return t


def build_patient_pdf(path, view: dict, user: str):
    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
                            title=f"Case P&L {view['mr_no']}")
    f = view["freshness"]
    el = [Paragraph(f"Wellness Hospitals – Case P&amp;L · MR {view['mr_no']}", H1),
          Paragraph(f"Source: {view['source_table']} · Bills refreshed {f.get('bills_refreshed_at')} · Collections refreshed "
                    f"{f.get('collections_refreshed_at')} · Data status {f.get('status')} · Generated "
                    f"{datetime.now():%d-%b-%Y %H:%M} by {user}", SMALL)]
    if f.get("demo"):
        el.append(Paragraph("<b>DEMO DATA – synthetic records, not hospital data.</b>", BODY))
    for n in view["notes"]:
        el.append(Paragraph(T(n), SMALL))
    for i, a in enumerate(view["visits"]):
        if i:
            el.append(PageBreak())
        s = a["summary"]
        el.append(Paragraph(f"IP visit {a['visit_id']} – <b>{a['classification']} P&amp;L</b> ({a['validation_status']})", H2))
        el.append(Paragraph(f"{s['department']} · {s['centre']} ({s['firm'] or 'firm not mapped'}) · {s['case_type']} · "
                            f"Payer {s['sponsor']} · Doctor {s['doctor'] or '–'} · Admitted {s['admitted']} · "
                            f"Discharged {s['discharged'] or '– (still admitted)'} · {a['bed_day']['days']} bed days", BODY))
        rows = [["Financial component", "Amount", "% of revenue"]]
        bold = []
        for ln in a["lines"]:
            rows.append([ln["label"], inr(ln["amount"]), pct(ln["pct"])])
            if ln["kind"] in ("total", "subtotal", "margin", "result"):
                bold.append(len(rows) - 1)
        el.append(_table(rows, [95 * mm, 40 * mm, 30 * mm], bold))
        est = a["estimates"]
        if est["total"]:
            el.append(Paragraph(f"<b>ESTIMATES (not recorded costs):</b> pending referral {inr(est['pending_referral']['amount'] if est['pending_referral']['applies'] else 0)}, "
                                f"consumables {inr(est['consumables']['estimated_cost'] if est['consumables']['estimate_applies'] else 0)} → "
                                f"fully loaded incl. estimates {inr(est['fully_loaded_incl_estimates'])} ({pct(est['fully_loaded_incl_estimates_pct'])}).", BODY))
        c = a["collections"]
        el.append(Paragraph("Collections (cash received – separate from revenue)", H2))
        el.append(_table([["Received", "Cash", "Card/EDC", "UPI", "NEFT", "Sponsor", "Still due", "Cash less total cost"],
                          [inr(c["total_received"]), inr(c["by_mode"]["Cash"]), inr(c["by_mode"]["Card/EDC"]), inr(c["by_mode"]["UPI"]),
                           inr(c["by_mode"]["NEFT"]), inr(c["by_mode"]["Sponsor"]), inr(c["still_due"]), inr(c["cash_less_total_cost"])]],
                         [22 * mm] * 7 + [30 * mm]))
        el.append(Paragraph(f"Tie-out: receipts {inr(c['tie_out']['receipts'])} vs Σ total_paid {inr(c['tie_out']['bills_total_paid'])} – "
                            f"{'OK' if c['tie_out']['ok'] else 'DIFFERENCE ' + inr(c['tie_out']['difference'])}. "
                            f"Cash this episode {inr(c['cash_limit']['cash_received_episode'])}; s.269ST headroom {inr(c['cash_limit']['headroom'])} "
                            f"(confirm with the tax team).", SMALL))
        if a["credit"]:
            cr = a["credit"]
            cl = cr["claim"] or {}
            el.append(Paragraph("Credit / sponsor", H2))
            el.append(Paragraph(f"Sponsor {cr['sponsor']} · claim {inr(cr['claim_amount'])} · received {inr(cr['sponsor_received'])} · "
                                f"deduction {inr(cr['deduction'])} · AR {inr(cr['outstanding_ar'])} ({cr['ageing_bucket'] or '–'}) · "
                                f"Insider: {cl.get('claim_id') or 'NO CLAIM FOUND'} {cl.get('workflow_state') or ''} · "
                                f"pre-auth approved {inr(cl.get('preauth_approved'))}", BODY))
        if a["flags"]:
            el.append(Paragraph("Points to note", H2))
            for fl in a["flags"]:
                el.append(Paragraph(f"<b>[{fl['severity'].upper()}] {T(fl['title'])}</b> – {T(fl['description'])} "
                                    f"<i>Action:</i> {T(fl['action'])} ({fl['status']})", BODY))
        d = a["decision"]
        el.append(Paragraph("Decision support (not an approved discount)", H2))
        el.append(Paragraph(f"RAG {d['rag']} – {T(' '.join(d['reasons']))} Max further discount at target "
                            f"{inr(d['max_further_discount'])} ({d['binding_constraint'] or '–'}); cash floor {inr(d['cash_floor_discount'])}. "
                            f"Targets {d['targets']['margin_pct']}% / {inr(d['targets']['arpob'])} ARPOB – {T(d['targets']['status'])}.", BODY))
    if view["op_memo"]:
        el.append(Paragraph("OP visits (memo – no bed-day overheads)", H2))
        el.append(_table([["OP visit", "Date", "Net billed", "Direct", "Contribution", "Collected", "Due"]] +
                         [[o.visit_id, str(o.date), inr(o.net_billed), inr(o.direct), inr(o.contribution), inr(o.collected), inr(o.due)]
                          for o in view["op_memo"]], [30 * mm, 22 * mm] + [25 * mm] * 5))
    t = view["patient_total"]
    el.append(Paragraph("Patient total", H2))
    el.append(Paragraph(f"Revenue {inr(t['revenue'])} · cost {inr(t['cost'])} · margin {inr(t['margin'])} · collected "
                        f"{inr(t['collected'])} · due {inr(t['due'])}. {T(t['note'])}", BODY))
    el.append(Spacer(1, 6))
    el.append(Paragraph("No patient name, phone, DOB, address, PAN, policy or member number is included.", SMALL))
    doc.build(el)
