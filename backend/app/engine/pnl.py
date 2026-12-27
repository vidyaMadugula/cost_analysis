"""Visit-level P&L – the approved cost definitions of 09-Dec-2026 (extended 10–15 Dec).

    Revenue            = Σ bill_amt (net of discount) + Σ copay_paid_amount + pre-conversion pay
    Direct cost        = cost_pharma + cost_pharma_return + cost_lab + cost_radiology + cost_blood
    Acquisition        = cost_total_referral_paid_amount (less target-incentive lines) + cost_amb_amount
    Bed-day overheads  = cost_doctor_department + cost_other_doctor + cost_non_clinical_admin_salaries
                         + cost_other_indirect_expenses + cost_rental   (cross-checked to cost_bed_day_total)
    Fully loaded       = Revenue - Direct - Acquisition - Bed-day.  Percentages are on revenue.

PROHIBITED in any P&L line: cost_ip, stored cost_total, cost_bd_salary, cost_lab_cost,
cost_doctor_payout_*, cost_total_approved_referral_amount, cost_total_referral_count.
(cost_ip and cost_total are read only for the A6.3 consistency check.)
"""
from __future__ import annotations

from decimal import Decimal
from typing import Optional

from .consumables import analyse_consumables
from .models import ZERO, CostRow, VisitInputs
from .referral import analyse_referrals

DIRECT_FIELDS = [
    ("pharmacy", "Pharmacy Cost", "cost_pharma"),
    ("pharmacy_return", "Pharmacy Return Cost", "cost_pharma_return"),
    ("lab", "Lab Cost", "cost_lab"),
    ("radiology", "Radiology Cost", "cost_radiology"),
    ("blood", "Blood Cost", "cost_blood"),
]
BED_DAY_FIELDS = [
    ("doctor_department", "Department Doctor Cost", "cost_doctor_department"),
    ("other_doctor", "Other Doctor Cost", "cost_other_doctor"),
    ("admin_salaries", "Administration Salaries", "cost_non_clinical_admin_salaries"),
    ("other_indirect", "Other Indirect Expenses", "cost_other_indirect_expenses"),
    ("rental", "Rental Expenses", "cost_rental"),
]
CENT = Decimal("0.01")


def pct(amount: Decimal, revenue: Decimal) -> Optional[Decimal]:
    """% of revenue; None (shown as N/A) when revenue is zero – never divides by zero."""
    if revenue == 0:
        return None
    return (amount / revenue * 100).quantize(Decimal("0.01"))


def _sum(rows: list[CostRow], attr: str) -> Decimal:
    return sum((getattr(r, attr) or ZERO for r in rows), ZERO)


def _active(rows: list[CostRow]) -> list[CostRow]:
    return [r for r in rows if (r.bill_status or "").strip().lower() != "cancelled"]


def primary_row(rows: list[CostRow]) -> CostRow:
    prim = [r for r in rows if r.primary_bill]
    prim.sort(key=lambda r: (0 if (r.bill_type or "") == "Bill Later" else 1, r.bill_no))
    return (prim or sorted(rows, key=lambda r: -r.gross_amt))[0]


def classify(primary: CostRow) -> tuple[str, str]:
    open_bill = (primary.bill_status or "").lower() == "open"
    if primary.date_of_discharge is None:
        if open_bill:
            return "INTERIM", "Primary bill is Open and there is no discharge date – costed to date."
        return "INTERIM", "No discharge date recorded although the primary bill is not Open – review in HIMS."
    if open_bill:
        return "FINAL", "Discharged, but the primary bill is still Open (draft) – figures may still move."
    return "FINAL", "Discharged and billed."


def compute_pnl(inp: VisitInputs, rules: dict) -> dict:
    rows = _active(inp.cost_rows)
    if not rows:
        raise ValueError(f"Visit {inp.visit_id} has no non-cancelled bills in the cost table.")
    prim = primary_row(rows)
    classification, class_note = classify(prim)
    legs = [l for l in inp.conversion_legs if l.merged]
    leg_rows = [r for l in legs for r in _active(l.cost_rows)]
    all_rows = rows + leg_rows

    # ---------------- Revenue ----------------
    gross = _sum(rows, "gross_amt")
    discount = _sum(rows, "discount_amt")
    net_billed = _sum(rows, "bill_amt")  # already net of discount – discount is NOT added again
    copay = _sum(rows, "copay_paid_amount")  # copay_payment_status is ignored (unreliable at source)
    pre_conversion = sum((sr.total_paid for l in legs for sr in l.status_rows
                          if (sr.bill_status or "").lower() != "cancelled"), ZERO)
    revenue = net_billed + copay + pre_conversion

    # ---------------- Direct cost ----------------
    direct = {k: _sum(all_rows, f) for k, _, f in DIRECT_FIELDS}
    direct_total = sum(direct.values(), ZERO)
    direct_from_legs = sum((_sum(leg_rows, f) for _, _, f in DIRECT_FIELDS), ZERO)

    # ---------------- Acquisition ----------------
    recorded_referral = _sum(all_rows, "cost_total_referral_paid_amount")
    ambulance = _sum(all_rows, "cost_amb_amount")
    pharmacy_billed_net = _sum(rows, "pharma_billed") - _sum(rows, "pharma_return_billed")
    ref = analyse_referrals(inp.referrals, recorded_referral, revenue, pharmacy_billed_net,
                            prim.date_of_discharge, rules)
    referral_case = ref["case_paid"]
    acquisition = referral_case + ambulance

    # ---------------- Bed-day overheads ----------------
    comps = {k: _sum(all_rows, f) for k, _, f in BED_DAY_FIELDS}
    bed_total = sum(comps.values(), ZERO)
    stored_bed_total = _sum(all_rows, "cost_bed_day_total")
    own_days = max((r.bed_day_cost_los or ZERO for r in rows), default=ZERO)
    rate = max((r.bed_day_cost_rate_total or ZERO for r in rows), default=ZERO)
    leg_days = sum((max((r.bed_day_cost_los or ZERO for r in _active(l.cost_rows)), default=ZERO)
                    for l in legs), ZERO)
    days = own_days + leg_days
    own_bed_total = sum((_sum(rows, f) for _, _, f in BED_DAY_FIELDS), ZERO)
    rate_check_diff = (own_days * rate - own_bed_total).quantize(CENT)
    tol = Decimal(str(rules["tolerance_rupees"]))

    # ---------------- Margins ----------------
    after_direct = revenue - direct_total
    after_acq = after_direct - acquisition
    fully_loaded = after_acq - bed_total

    # ---------------- Estimates (kept separate from actuals) ----------------
    cons = analyse_consumables(prim.center_name, inp.charges, inp.sales, inp.purchase_rates, rules)
    pend = ref["pending_estimate"]
    est_consumables = cons["estimated_cost"] if cons["estimate_applies"] else ZERO
    est_referral = pend["amount"] if pend["applies"] else ZERO
    fl_incl = fully_loaded - est_consumables - est_referral

    def line(key, label, amount, kind, source, children=None):
        return {"key": key, "label": label, "amount": amount, "pct": pct(amount, revenue), "kind": kind,
                "source": source, **({"children": children} if children else {})}

    lines = [line("revenue", "Total Revenue", revenue, "total",
                  "Σ bill_amt + Σ copay_paid_amount" + (" + pre-conversion pay" if pre_conversion else ""))]
    for k, label, f in DIRECT_FIELDS:
        lines.append(line(k, label, direct[k], "cost", f"core.final_table_bill_level.{f}"))
    lines += [
        line("direct_total", "Total Direct Cost", direct_total, "subtotal", "Σ of the five direct cost lines"),
        line("after_direct", "Margin After Direct Cost", after_direct, "margin", "Revenue − Direct Cost"),
        line("referral", "Referral Cost", referral_case, "cost",
             "cost_total_referral_paid_amount less group-level target-incentive lines"),
        line("ambulance", "Ambulance Cost", ambulance, "cost", "core.final_table_bill_level.cost_amb_amount"),
        line("acquisition_total", "Total Acquisition Cost", acquisition, "subtotal", "Referral + Ambulance"),
        line("after_acquisition", "Margin After Acquisition", after_acq, "margin", "Margin After Direct − Acquisition"),
    ]
    for k, label, f in BED_DAY_FIELDS:
        lines.append(line(k, label, comps[k], "cost", f"core.final_table_bill_level.{f}"))
    lines += [
        line("bed_day_total", "Total Bed-day Overhead", bed_total, "subtotal",
             f"{days} bed days × ₹{rate:,.2f}/day (five components)"),
        line("fully_loaded", "Fully Loaded Margin", fully_loaded, "result",
             "Revenue − Direct − Acquisition − Bed-day Overhead"),
    ]

    return {
        "visit_id": inp.visit_id,
        "classification": classification,
        "classification_note": class_note,
        "source_table": inp.source_table,
        "summary": {
            "mr_no": prim.mr_no, "visit_id": inp.visit_id, "centre": prim.center_name,
            "firm": prim.firm_name or (rules.get("centre_firms") or {}).get(prim.center_name or ""),
            "department": prim.department, "doctor": prim.admitting_doctor, "ward": prim.ward,
            "sponsor": prim.sponsor, "cash_flow_type": prim.cash_flow_type, "case_type": prim.case_type,
            "visit_status": prim.visit_status, "bill_status": prim.bill_status,
            "admitted": min((r.adm_reg_date for r in rows if r.adm_reg_date), default=None),
            "discharged": prim.date_of_discharge, "los": days, "bills": len(rows),
            "bill_statuses": sorted({r.bill_status or "" for r in rows}),
            "is_credit": (prim.sponsor or "CASH").strip().upper() != "CASH",
        },
        "revenue": {"gross": gross, "discount": discount, "net_billed": net_billed, "copay": copay,
                    "pre_conversion": pre_conversion, "total": revenue,
                    "pharmacy_billed_net": pharmacy_billed_net},
        "direct": {**direct, "total": direct_total, "from_conversion_legs": direct_from_legs},
        "acquisition": {"referral": referral_case, "ambulance": ambulance, "total": acquisition},
        "bed_day": {"days": days, "own_days": own_days, "conversion_leg_days": leg_days, "rate": rate,
                    "rate_department": prim.bed_day_cost_department, "rate_status": prim.bed_day_cost_status,
                    "rate_reference": ("Discharge-month reference rate for " f"{prim.center_name} / "
                                       f"{prim.bed_day_cost_department or prim.department}"),
                    "components": comps,
                    "component_pct": {k: pct(v, revenue) for k, v in comps.items()},
                    "total": bed_total, "stored_total": stored_bed_total,
                    "components_match_stored": abs(bed_total - stored_bed_total) <= tol,
                    "days_x_rate_diff": rate_check_diff,
                    "days_x_rate_match": abs(rate_check_diff) <= tol},
        "margins": {
            "after_direct": after_direct, "after_direct_pct": pct(after_direct, revenue),
            "after_acquisition": after_acq, "after_acquisition_pct": pct(after_acq, revenue),
            "fully_loaded": fully_loaded, "fully_loaded_pct": pct(fully_loaded, revenue),
            "direct_pct": pct(direct_total, revenue), "acquisition_pct": pct(acquisition, revenue),
            "bed_day_pct": pct(bed_total, revenue),
        },
        "result": "PROFIT" if fully_loaded > 0 else "LOSS" if fully_loaded < 0 else "BREAKEVEN",
        "lines": lines,
        "estimates": {
            "consumables": cons, "pending_referral": pend,
            "total": est_consumables + est_referral,
            "fully_loaded_incl_estimates": fl_incl,
            "fully_loaded_incl_estimates_pct": pct(fl_incl, revenue),
            "after_acquisition_incl_estimates": after_acq - est_consumables - est_referral,
            "label": "ESTIMATE – not a recorded cost",
        },
        "referral": ref,
        "_internal": {"cost_ip": _sum(all_rows, "cost_ip"), "cost_total": _sum(all_rows, "cost_total"),
                      "stored_bed_total": stored_bed_total},
    }
