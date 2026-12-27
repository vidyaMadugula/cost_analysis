"""Batch Excel workbooks (prompts B2/B3, data-context 4.4 conventions).

Arial 10 · navy headers · blue = hard-coded source values · black = formulas · SUMIFS/COUNTIFS on the
data tab (never pasted results) · total row above the data · freeze panes + filters · ₹ lakhs on summary
tables, ₹ on detail rows · a new version every time (never overwrite).
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as L

NAVY = "1F3864"
F = Font(name="Arial", size=10)
FB = Font(name="Arial", size=10, bold=True)
FBLUE = Font(name="Arial", size=10, color="0000FF")
FHEAD = Font(name="Arial", size=10, bold=True, color="FFFFFF")
FTITLE = Font(name="Arial", size=12, bold=True, color=NAVY)
FILL_HEAD = PatternFill("solid", fgColor=NAVY)
FILL_TOTAL = PatternFill("solid", fgColor="DDE3EE")
THIN = Border(bottom=Side(style="thin", color="B4BCCB"))
RS = '#,##0;[Red](#,##0)'
LK = '#,##0.00;[Red](#,##0.00)'
PC = '0.0%;[Red]-0.0%'
DT = 'dd-mmm-yyyy'


def _v(x):
    if isinstance(x, Decimal):
        return float(x)
    if isinstance(x, list):
        return "; ".join(map(str, x))
    return x


def _title(ws, text, sub):
    ws["A1"] = text
    ws["A1"].font = FTITLE
    ws["A2"] = sub
    ws["A2"].font = Font(name="Arial", size=9, italic=True, color="555555")


def _header(ws, row, headers, widths=None):
    for i, h in enumerate(headers, 1):
        c = ws.cell(row=row, column=i, value=h)
        c.font, c.fill = FHEAD, FILL_HEAD
        c.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[L(i)].width = (widths or {}).get(h, max(10, min(28, len(h) + 4)))
    ws.row_dimensions[row].height = 30


# Column spec: (header, key or None, kind, number format, formula template using {r} and column letters)
def case_columns(onbed: bool):
    cols = [
        ("MR", "mr_no", "in", None), ("Visit", "visit_id", "in", None), ("Centre", "centre", "in", None),
        ("Firm", "firm", "in", None), ("Department", "department", "in", None), ("Doctor", "doctor", "in", None),
        ("Payer category", "payer_category", "in", None), ("Sponsor", "sponsor", "in", None),
        ("Case type", "case_type", "in", None), ("Admitted", "admitted", "in", DT), ("Discharged", "discharged", "in", DT),
        ("Bed days", "bed_days", "in", "0"), ("Bill status", "bill_status", "in", None),
        ("Gross", "gross", "in", RS), ("Discount", "discount", "in", RS), ("Net billed", "net_billed", "in", RS),
        ("Copay", "copay", "in", RS), ("Pre-conversion pay", "pre_conversion", "in", RS),
        ("Revenue", None, "f", RS, "={Net billed}{r}+{Copay}{r}+{Pre-conversion pay}{r}"),
        ("Pharmacy cost", "pharmacy", "in", RS), ("Lab cost", "lab", "in", RS), ("Radiology cost", "radiology", "in", RS),
        ("Blood cost", "blood", "in", RS),
        ("Direct cost", None, "f", RS, "=SUM({Pharmacy cost}{r}:{Blood cost}{r})"),
        ("Margin after direct", None, "f", RS, "={Revenue}{r}-{Direct cost}{r}"),
        ("Margin after direct %", None, "f", PC, '=IF({Revenue}{r}=0,"N/A",{Margin after direct}{r}/{Revenue}{r})'),
        ("Referral", "referral", "in", RS), ("Ambulance", "ambulance", "in", RS),
        ("Margin after acquisition", None, "f", RS, "={Margin after direct}{r}-{Referral}{r}-{Ambulance}{r}"),
        ("BD dept doctors", "bd_doctor_department", "in", RS), ("BD other doctors", "bd_other_doctor", "in", RS),
        ("BD admin salaries", "bd_admin_salaries", "in", RS), ("BD other indirect", "bd_other_indirect", "in", RS),
        ("BD rental", "bd_rental", "in", RS),
        ("Bed-day total", None, "f", RS, "=SUM({BD dept doctors}{r}:{BD rental}{r})"),
        ("Fully loaded margin", None, "f", RS, "={Margin after acquisition}{r}-{Bed-day total}{r}"),
        ("Fully loaded %", None, "f", PC, '=IF({Revenue}{r}=0,"N/A",{Fully loaded margin}{r}/{Revenue}{r})'),
        ("Collected", "collected", "in", RS), ("Due", "due", "in", RS),
        ("Sponsor claim", "sponsor_claim", "in", RS), ("Sponsor received", "sponsor_received", "in", RS),
        ("Insider claim status", "claim_status", "in", None),
        ("EST pending referral", "pending_referral_estimate", "in", RS),
        ("EST consumables", "consumable_estimate", "in", RS),
        ("RAG", "rag", "in", None), ("Validation", "validation_status", "in", None), ("Flags", "flags", "in", None),
    ]
    if onbed:
        cols[cols.index(("Flags", "flags", "in", None)):cols.index(("Flags", "flags", "in", None))] = [
            ("Daily stay billing", "daily_stay_billing", "in", RS), ("Bed-day rate", "bed_day_rate", "in", RS),
            ("Daily gap", None, "f", RS, '=IF({Daily stay billing}{r}="","",{Bed-day rate}{r}-{Daily stay billing}{r})'),
            ("Days to zero margin", "days_to_zero", "in", "0.0"),
            ("Deposit coverage", None, "f", PC, '=IF({Net billed}{r}=0,"N/A",{Collected}{r}/{Net billed}{r})'),
            ("Cash received", "cash_received", "in", RS),
            ("Cash headroom (s.269ST)", None, "f", RS, "=MAX(0,200000-{Cash received}{r})"),
            ("Pre-auth approved", "preauth_approved", "in", RS)]
    return cols


def write_data_tab(ws, title, sub, rows, cols):
    _title(ws, title, sub)
    headers = [c[0] for c in cols]
    letter = {h: L(i) for i, h in enumerate(headers, 1)}
    TOT, HDR, FIRST = 3, 4, 5
    _header(ws, HDR, headers, {"Flags": 50, "MR": 13, "Visit": 15, "Doctor": 16, "Sponsor": 22})
    last = FIRST + max(len(rows), 1) - 1
    for i, r in enumerate(rows):
        rr = FIRST + i
        for j, c in enumerate(cols, 1):
            cell = ws.cell(row=rr, column=j)
            if c[2] == "in":
                cell.value = _v(r.get(c[1]))
                cell.font = FBLUE
            else:
                cell.value = c[4].format(r=rr, **letter)
                cell.font = F
            if c[3]:
                cell.number_format = c[3]
    ws.cell(row=TOT, column=1, value="TOTAL (visible rows)").font = FB
    for j, c in enumerate(cols, 1):
        col = L(j)
        if c[3] in (RS,) and c[0] not in ("Daily stay billing", "Bed-day rate", "Daily gap"):
            cell = ws.cell(row=TOT, column=j, value=f"=SUBTOTAL(9,{col}{FIRST}:{col}{last})")
        elif c[0] == "Fully loaded %":
            cell = ws.cell(row=TOT, column=j, value=f'=IF({letter["Revenue"]}{TOT}=0,"N/A",{letter["Fully loaded margin"]}{TOT}/{letter["Revenue"]}{TOT})')
        elif c[0] == "Margin after direct %":
            cell = ws.cell(row=TOT, column=j, value=f'=IF({letter["Revenue"]}{TOT}=0,"N/A",{letter["Margin after direct"]}{TOT}/{letter["Revenue"]}{TOT})')
        elif c[0] == "Visit":
            cell = ws.cell(row=TOT, column=j, value=f"=SUBTOTAL(3,{col}{FIRST}:{col}{last})")
        else:
            continue
        cell.font, cell.fill = FB, FILL_TOTAL
        cell.number_format = c[3] or "0"
    ws.freeze_panes = ws.cell(row=FIRST, column=3)
    ws.auto_filter.ref = f"A{HDR}:{L(len(cols))}{last}"
    return letter, FIRST, last


def _kpi(ws, row, label, formula, fmt):
    ws.cell(row=row, column=1, value=label).font = FB
    c = ws.cell(row=row, column=2, value=formula)
    c.font, c.number_format = F, fmt


def write_summary(ws, title, sub, data_tab, letter, first, last, groups, onbed=False):
    _title(ws, title, sub)
    rng = lambda h: f"{data_tab}!${letter[h]}${first}:${letter[h]}${last}"  # noqa: E731
    lk = lambda h: f"SUM({rng(h)})/100000"  # noqa: E731
    r = 4
    ws.cell(row=r, column=1, value="Key figures (₹ lakhs where amounts)").font = FTITLE
    r += 1
    tiles = [("Visits", f"=COUNTA({rng('Visit')})", "0"),
             ("Net billed (₹ L)", f"={lk('Net billed')}", LK), ("Revenue (₹ L)", f"={lk('Revenue')}", LK)]
    pct = lambda h: f'=IF(SUM({rng("Revenue")})=0,"N/A",SUM({rng(h)})/SUM({rng("Revenue")}))'  # noqa: E731
    tiles += [("Direct cost %", pct("Direct cost"), PC), ("Margin after direct %", pct("Margin after direct"), PC),
              ("Acquisition %", f'=IF(SUM({rng("Revenue")})=0,"N/A",(SUM({rng("Referral")})+SUM({rng("Ambulance")}))/SUM({rng("Revenue")}))', PC),
              ("Bed-day %", pct("Bed-day total"), PC), ("Fully loaded margin %", pct("Fully loaded margin"), PC),
              ("Fully loaded margin (₹ L)", f"={lk('Fully loaded margin')}", LK),
              ("Collected %", pct("Collected"), PC),
              ("Loss cases", f'=COUNTIF({rng("Fully loaded margin")},"<0")', "0")]
    if onbed:
        tiles += [("Running bill (₹ L)", f"={lk('Net billed')}", LK), ("Uncollected (₹ L)", f"={lk('Due')}", LK),
                  ("Deposit coverage", f'=IF(SUM({rng("Net billed")})=0,"N/A",SUM({rng("Collected")})/SUM({rng("Net billed")}))', PC),
                  ("Cases losing money each extra day", f'=COUNTIF({rng("Daily gap")},">0")', "0")]
    for label, fml, fmt in tiles:
        _kpi(ws, r, label, fml, fmt)
        r += 1
    ws.column_dimensions["A"].width = 34
    for gname, key in groups:
        r += 1
        ws.cell(row=r, column=1, value=f"By {gname}").font = FTITLE
        r += 1
        hdr = [gname, "Visits", "Revenue ₹ L", "Direct ₹ L", "Acquisition ₹ L", "Bed-day ₹ L", "Fully loaded ₹ L",
               "Fully loaded %", "Loss cases", "Collected ₹ L"]
        for i, h in enumerate(hdr, 1):
            c = ws.cell(row=r, column=i, value=h)
            c.font, c.fill = FHEAD, FILL_HEAD
            ws.column_dimensions[L(i)].width = max(ws.column_dimensions[L(i)].width or 0, 15)
        r += 1
        for val in key:
            a = f"$A{r}"
            crit = f"{rng(gname if gname in letter else 'Centre')},{a}"
            si = lambda h: f"SUMIFS({rng(h)},{crit})/100000"  # noqa: E731
            ws.cell(row=r, column=1, value=val).font = FBLUE
            cells = [f"=COUNTIFS({crit})", f"={si('Revenue')}", f"={si('Direct cost')}",
                     f"={si('Referral')}+{si('Ambulance')}", f"={si('Bed-day total')}", f"={si('Fully loaded margin')}",
                     f'=IF(C{r}=0,"N/A",G{r}/C{r})', f'=COUNTIFS({crit},{rng("Fully loaded margin")},"<0")',
                     f"={si('Collected')}"]
            for i, fml in enumerate(cells, 2):
                c = ws.cell(row=r, column=i, value=fml)
                c.font = F
                c.number_format = PC if i == 8 else ("0" if i in (2, 9) else LK)
            r += 1


def write_simple(ws, title, sub, headers, rows, formats=None, widths=None):
    _title(ws, title, sub)
    _header(ws, 4, headers, widths)
    for i, row in enumerate(rows, 5):
        for j, val in enumerate(row, 1):
            c = ws.cell(row=i, column=j, value=_v(val))
            c.font = FBLUE if not (isinstance(val, str) and val.startswith("=")) else F
            if formats and formats.get(j):
                c.number_format = formats[j]
    ws.freeze_panes = "A5"
    if rows:
        ws.auto_filter.ref = f"A4:{L(len(headers))}{4 + len(rows)}"


def write_notes(ws, lines):
    _title(ws, "Notes – scope, definitions, exclusions, caveats", "")
    ws.column_dimensions["A"].width = 140
    for i, t in enumerate(lines, 4):
        c = ws.cell(row=i, column=1, value=t)
        c.font = FB if t and t.isupper() else F
        c.alignment = Alignment(wrap_text=True)


def write_tieout(ws, recon_checks, data_tab, letter, first, last):
    _title(ws, "Tie_Out – workbook totals vs SQL totals (tolerance ₹1)",
            "SQL totals are hard-coded (blue) from an independent aggregate query; workbook totals are formulas.")
    _header(ws, 4, ["Measure", "SQL total", "Workbook total", "Difference", "Status"], {"Measure": 40})
    mapping = {"visits": f"=COUNTA({data_tab}!{letter['Visit']}{first}:{letter['Visit']}{last})",
               "net_billed": f"=SUM({data_tab}!{letter['Net billed']}{first}:{letter['Net billed']}{last})",
               "direct_cost": f"=SUM({data_tab}!{letter['Direct cost']}{first}:{letter['Direct cost']}{last})",
               "bed_day": f"=SUM({data_tab}!{letter['Bed-day total']}{first}:{letter['Bed-day total']}{last})",
               "referral_incl_group_level": None, "collected_bills_total_paid": None}
    r = 5
    for ch in recon_checks:
        ws.cell(row=r, column=1, value=ch["measure"]).font = F
        ws.cell(row=r, column=2, value=_v(ch["sql"])).font = FBLUE
        wb_formula = mapping.get(ch["measure"])
        ws.cell(row=r, column=3, value=wb_formula if wb_formula else _v(ch["engine"])).font = F if wb_formula else FBLUE
        ws.cell(row=r, column=4, value=f"=IF(B{r}=\"\",\"\",C{r}-B{r})").font = F
        ws.cell(row=r, column=5, value=f'=IF(B{r}="","NO SQL TOTAL",IF(ABS(D{r})<=1,"OK","CHECK"))').font = FB
        for col in (2, 3, 4):
            ws.cell(row=r, column=col).number_format = '#,##0.00'
        r += 1


def notes_lines(kind, period_text, fresh, source_table, rules):
    t = rules["targets"]["group"]
    return [
        "SCOPE", f"{period_text}. All centres and payers (cash and credit). IP visits only; one P&L row per IP visit "
                 "covering every bill of the visit (Bill Later primary, Bill Now pharmacy, returns). Cancelled bills excluded.",
        ("Interim P&Ls to date for patients still admitted (primary bill Open, no discharge date). Visits admitted more than "
         "60 days ago are listed on Check_Stale and excluded.") if kind == "onbed" else "Period = discharge date.",
        "", "DEFINITIONS (agreed 09-Dec-2026, extended 10–15 Dec)",
        "Revenue = Σ bill_amt (net of discount) + Σ copay_paid_amount + pre-conversion pay (merged cash→credit episodes).",
        "Direct cost = cost_pharma + cost_pharma_return + cost_lab + cost_radiology + cost_blood.",
        "Acquisition = cost_total_referral_paid_amount (target-incentive lines moved to group level) + cost_amb_amount.",
        "Bed-day overheads = department doctors + other doctors + admin salaries + other indirect + rental (= cost_bed_day_total); days × discharge-month rate.",
        "Fully loaded margin = revenue − direct − acquisition − bed-day. Percentages on revenue.",
        "Never used: cost_ip, stored cost_total, cost_bd_salary, cost_lab_cost, cost_doctor_payout_*, cost_total_approved_referral_amount, cost_total_referral_count.",
        "", "ESTIMATES (shown in separate EST columns, never inside recorded cost)",
        "Pending referral estimate = 20% × (revenue − pharmacy billed) for leads in Admitted / Discharged / Submitted for (VP) Approval with nothing paid.",
        "Nizamabad cath-lab consumables (Inventory Item lines without a costed issue): purchase rate × qty, else 40% of billed value.",
        "", "CAVEATS",
        "Doctor fees billed to the patient (Surgeon/Doctor, Anesthetist, Cross Consultation, IP Doctor Visit) are not costed per case; doctors are costed only through bed-day overheads.",
        "Bed-day rates differ by centre and department (e.g. Begumpet CVTS ≈ ₹38,319/day); short stays absorb a full day.",
        "copay_payment_status is unreliable at source and is ignored; copay_paid_amount is used.",
        f"Targets ({t['fully_loaded_margin_pct']}% fully loaded, ₹{t['arpob']:,.0f} ARPOB) are PLACEHOLDERS until the CFO confirms.",
        "Cash limit (s.269ST) figures are operational warnings – confirm with the tax team.",
        "", "DATA",
        f"Source table: {source_table}. Bills refreshed: {fresh.get('bills_refreshed_at')}. Collections refreshed: {fresh.get('collections_refreshed_at')}.",
        f"Data status: {fresh.get('status')}. Generated {datetime.now():%d-%b-%Y %H:%M}.",
        "Privacy: no patient name, phone, DOB, address, PAN, policy or member number is included.",
    ] + (["", "DEMO DATA – synthetic records, not hospital data."] if fresh.get("demo") else [])


def build_discharged(path, batch, rows, recon, flags, refs, fresh, rules, period_text):
    wb = Workbook()
    cols = case_columns(False)
    ws_sum = wb.active
    ws_sum.title = "Summary"
    ws = wb.create_sheet("Case_PnL")
    letter, first, last = write_data_tab(ws, "Case_PnL – one row per IP visit (₹)", period_text, rows, cols)
    write_summary(ws_sum, "Case P&L – Discharged IP visits", period_text, "Case_PnL", letter, first, last,
                  [("Centre", sorted({r["centre"] or "" for r in rows})),
                   ("Department", sorted({r["department"] or "" for r in rows})),
                   ("Payer category", ["Cash", "Govt", "Insurance", "Corporate", "Other"]),
                   ("Case type", sorted({r["case_type"] or "" for r in rows}))])
    loss = sorted([r for r in rows if r["fully_loaded"] < 0], key=lambda r: r["fully_loaded"])
    write_data_tab(wb.create_sheet("Loss_Cases"), "Loss_Cases – fully loaded margin below zero, sorted by loss",
                   period_text, loss, cols)
    write_simple(wb.create_sheet("Flags"), "Flags – one row per visit per flag", period_text,
                 ["MR", "Visit", "Centre", "Flag", "Severity", "Description", "Amount ₹", "Component", "Action", "Status"],
                 [[f["mr_no"], f["visit_id"], f["centre"], f["title"], f["severity"], f["description"], f["amount"],
                   f["component"], f["action"], f["status"]] for f in flags], {7: RS}, {"Description": 70, "Action": 45, "Flag": 34})
    write_simple(wb.create_sheet("Referrals"), "Referrals – lead lines (case level) and group-level target incentives",
                 period_text,
                 ["MR", "Visit", "Centre", "Lead", "Workflow", "Type", "Role", "%", "Proposed ₹", "Approved ₹", "TDS ₹",
                  "Net paid ₹", "Remarks", "VP remarks", "Mgmt remarks", "Treatment"],
                 [[l["mr_no"], l["visit_id"], l["centre"], l["lead"], l["workflow_state"], l["referral_type"], l["role"],
                   l["percentage"], l["proposed"], l["approved"], l["tds"], l["net_pay"], l["remarks"], l["vp_remarks"],
                   l["management_remarks"], l["treatment"]] for l in refs["lines"] + refs["group_level_incentives"]],
                 {9: RS, 10: RS, 11: RS, 12: RS}, {"Remarks": 34, "Lead": 26})
    write_notes(wb.create_sheet("Notes"), notes_lines("discharged", period_text, fresh, "core.final_table_bill_level", rules))
    write_tieout(wb.create_sheet("Tie_Out"), recon["checks"], "Case_PnL", letter, first, last)
    wb.save(path)


def build_onbed(path, ob, fresh, rules, period_text, recon_checks):
    wb = Workbook()
    cols = case_columns(True)
    ws_sum = wb.active
    ws_sum.title = "Summary"
    ws = wb.create_sheet("OnBed_PnL")
    rows = ob["rows"]
    letter, first, last = write_data_tab(ws, "OnBed_PnL – interim P&L per visit to date (₹)", period_text, rows, cols)
    write_summary(ws_sum, "Interim P&L – patients on bed", period_text, "OnBed_PnL", letter, first, last,
                  [("Centre", sorted({r["centre"] or "" for r in rows})),
                   ("Department", sorted({r["department"] or "" for r in rows})),
                   ("Payer category", ["Cash", "Govt", "Insurance", "Corporate", "Other"])], onbed=True)
    write_simple(wb.create_sheet("Watchlist"), "Watchlist – reasons for attention", period_text,
                 ["MR", "Visit", "Centre", "Department", "Running bill ₹", "Fully loaded ₹", "Days to zero", "Reasons"],
                 [[r["mr_no"], r["visit_id"], r["centre"], r["department"], r["net_billed"], r["fully_loaded"],
                   r["days_to_zero"], "; ".join(r["reasons"])] for r in ob["watchlist"]], {5: RS, 6: RS},
                 {"Reasons": 90})
    write_simple(wb.create_sheet("Check_Stale"), "Check_Stale – Open visits admitted more than 60 days ago (excluded)",
                 period_text, ["MR", "Visit", "Centre", "Admitted", "Days since admission"],
                 [[s["mr_no"], s["visit_id"], s["centre"], s["admitted"], s["days"]] for s in ob["stale"]], {4: DT})
    write_notes(wb.create_sheet("Notes"), notes_lines("onbed", period_text, fresh, "core.final_table_bill_level", rules))
    write_tieout(wb.create_sheet("Tie_Out"), recon_checks, "OnBed_PnL", letter, first, last)
    wb.save(path)
