"""Assemble the complete analysis of one IP visit from the separate engine modules."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from .collections import compute_collections
from .credit import compute_credit, compute_package
from .decision import compute_decision
from .flags import compute_flags, daily_run_rate
from .models import ZERO, VisitInputs
from .pnl import compute_pnl


def consistency_checks(pnl: dict, inp: VisitInputs, rules: dict) -> list[dict]:
    """Tie-outs A6.1–A6.3 for one visit."""
    tol = Decimal(str(rules["tolerance_rupees"]))
    checks = []
    internal = pnl["_internal"]
    # A6.3 stored cost_total = direct + cost_bed_day_total + cost_ip (consistency check ONLY)
    expected = pnl["direct"]["total"] + internal["stored_bed_total"] + internal["cost_ip"]
    diff = internal["cost_total"] - expected
    checks.append({"check": "Stored cost_total = direct + cost_bed_day_total + cost_ip",
                   "expected": expected, "actual": internal["cost_total"], "difference": diff,
                   "ok": abs(diff) <= tol, "note": "Consistency check only – cost_total is never used as the P&L cost."})
    checks.append({"check": "Bed-day components = cost_bed_day_total",
                   "expected": pnl["bed_day"]["total"], "actual": pnl["bed_day"]["stored_total"],
                   "difference": pnl["bed_day"]["total"] - pnl["bed_day"]["stored_total"],
                   "ok": pnl["bed_day"]["components_match_stored"], "note": ""})
    checks.append({"check": "Bed days × daily rate = bed-day overhead (own visit)",
                   "expected": None, "actual": None, "difference": pnl["bed_day"]["days_x_rate_diff"],
                   "ok": pnl["bed_day"]["days_x_rate_match"], "note": ""})
    # A6.2 pharmacy cost vs Σ sales_item.cost_value_derived (cost table pharmacy incl. returns)
    if inp.sales:
        sales_cost = sum((s.cost for s in inp.sales), ZERO)
        ph = pnl["direct"]["pharmacy"] + pnl["direct"]["pharmacy_return"] - _leg_pharmacy(inp)
        d = ph - sales_cost
        checks.append({"check": "Pharmacy cost = Σ sales_item.cost_value_derived", "expected": sales_cost,
                       "actual": ph, "difference": d, "ok": abs(d) <= tol, "note": "Tolerance ₹1."})
    # A6.1 cost table vs staging.bills
    if inp.status_rows:
        core = {r.bill_no: r for r in inp.cost_rows}
        stg = {b.bill_no: b for b in inp.status_rows if (b.bill_status or "").lower() != "cancelled"}
        missing = sorted(set(stg) - set(core))
        extra = sorted(set(core) - set(stg))
        amt_diff = [{"bill_no": k, "status_core": core[k].bill_status, "status_bills": stg[k].bill_status,
                     "net_core": core[k].bill_amt, "net_bills": stg[k].bill_amt}
                    for k in set(core) & set(stg)
                    if abs(core[k].bill_amt - stg[k].bill_amt) > tol or (core[k].bill_status != stg[k].bill_status)]
        ok = not missing and not extra and not amt_diff
        checks.append({"check": "Cost table bills = staging.bills (count, status, net billed)",
                       "expected": len(stg), "actual": len(core), "difference": None, "ok": ok,
                       "detail": {"missing_in_cost_table": missing, "not_in_bills": extra, "differences": amt_diff},
                       "note": "" if ok else "Open bills can differ when the cost table was built before the latest bills refresh."})
    return checks


def _leg_pharmacy(inp: VisitInputs) -> Decimal:
    return sum((r.cost_pharma + r.cost_pharma_return for l in inp.conversion_legs if l.merged
                for r in l.cost_rows), ZERO)


def analyse_visit(inp: VisitInputs, rules: dict, as_of: date | None = None) -> dict:
    as_of = as_of or inp.as_of or date.today()
    pnl = compute_pnl(inp, rules)
    total_cost = pnl["direct"]["total"] + pnl["acquisition"]["total"] + pnl["bed_day"]["total"]
    coll = compute_collections(inp.receipts, inp.status_rows, pnl["revenue"]["total"],
                               pnl["revenue"]["net_billed"], total_cost, inp.related_op_cash, rules,
                               pnl["classification"])
    credit = None
    if pnl["summary"]["is_credit"]:
        credit = compute_credit(inp.status_rows, inp.claims, pnl["summary"]["sponsor"],
                                pnl["revenue"]["net_billed"], as_of, rules)
    est_cons = pnl["estimates"]["consumables"]["estimated_cost"] if pnl["estimates"]["consumables"]["estimate_applies"] else ZERO
    consumable_cost = pnl["direct"]["pharmacy"] + pnl["direct"]["pharmacy_return"] + est_cons
    package = compute_package(inp.charges, pnl["revenue"]["net_billed"], consumable_cost,
                              pnl["margins"]["after_direct"], pnl["margins"]["after_acquisition"],
                              pnl["margins"]["fully_loaded"])
    run_rate = daily_run_rate(inp, pnl, rules)
    flags = compute_flags(inp, pnl, coll, credit, package, run_rate, rules)
    decision = compute_decision(pnl, rules, use_estimates=True)
    checks = consistency_checks(pnl, inp, rules)
    pnl.pop("_internal", None)
    needs_review = not all(c["ok"] for c in checks)
    detail = {
        "bills": [{"bill_no": r.bill_no, "bill_type": r.bill_type, "status": r.bill_status, "primary": r.primary_bill,
                   "gross": r.gross_amt, "discount": r.discount_amt, "net": r.bill_amt, "copay": r.copay_paid_amount,
                   "direct_cost": r.cost_pharma + r.cost_pharma_return + r.cost_lab + r.cost_radiology + r.cost_blood}
                  for r in inp.cost_rows if (r.bill_status or "").lower() != "cancelled"],
        "cancelled_bills": [b.bill_no for b in inp.status_rows if (b.bill_status or "").lower() == "cancelled"],
        "charges": [{"bill_no": c.bill_no, "charge_head": c.charge_head, "lines": c.lines, "qty": c.qty, "gross": c.gross,
                     "discount": c.discount, "net": c.net, "item": c.item_name} for c in inp.charges],
        "sales": [{"bill_no": s.hospital_bill_no, "store": s.store_name, "firm": s.firm_name, "category": s.item_category,
                   "lines": s.lines, "qty": s.qty, "net": s.net, "cost": s.cost, "item": s.item_name} for s in inp.sales],
    }
    return {**pnl, "detail": detail, "collections": coll, "credit": credit, "package": package, "run_rate": run_rate,
            "flags": flags, "decision": decision, "reconciliation": checks,
            "validation_status": "REQUIRES REVIEW" if needs_review else "VALIDATED",
            "conversion_legs": [{"cash_mr": l.cash_mr, "cash_visit_id": l.cash_visit_id,
                                 "confidence": l.confidence, "review_status": l.review_status,
                                 "merged": l.merged, "match_detail": l.match_detail}
                                for l in inp.conversion_legs]}
