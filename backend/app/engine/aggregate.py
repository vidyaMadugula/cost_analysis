"""Roll visit analyses up to centre / department / payer / overall.

Dashboard figures are ALWAYS sums of the same visit-level engine results shown on the Patient P&L
screen – there is no second calculation path (acceptance criterion 17).
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from .models import ZERO
from .pnl import pct

ONE = Decimal(1)


def payer_category(summary: dict) -> str:
    """Cash, Govt, Insurance, Corporate, Other – from sponsor / cash_flow_type text."""
    sp = (summary.get("sponsor") or "").upper()
    cft = (summary.get("cash_flow_type") or "").upper()
    if not sp or sp == "CASH":
        return "Cash"
    blob = f"{sp} {cft}"
    if any(k in blob for k in ("AAROGYASRI", "AROGYASRI", "GOVT", "GOVERNMENT", "ESI", "CGHS", "ECHS", "PMJAY", "EHS", "JHS")):
        return "Govt"
    if any(k in blob for k in ("INSURANCE", "TPA", "ASSURANCE", "HEALTH INS", "GENERAL")):
        return "Insurance"
    if any(k in blob for k in ("CORP", "LTD", "LIMITED", "PVT")):
        return "Corporate"
    return "Other"


def visit_row(a: dict) -> dict:
    """Flat row used by tables, filters and exports."""
    s = a["summary"]
    c = a["collections"]
    return {
        "mr_no": s["mr_no"], "visit_id": a["visit_id"], "centre": s["centre"], "firm": s["firm"],
        "department": s["department"], "doctor": s["doctor"], "payer_category": payer_category(s),
        "sponsor": s["sponsor"], "case_type": s["case_type"], "admitted": s["admitted"],
        "discharged": s["discharged"], "bed_days": a["bed_day"]["days"], "bill_status": s["bill_status"],
        "classification": a["classification"], "is_credit": s["is_credit"],
        "gross": a["revenue"]["gross"], "discount": a["revenue"]["discount"],
        "net_billed": a["revenue"]["net_billed"], "copay": a["revenue"]["copay"],
        "pre_conversion": a["revenue"]["pre_conversion"], "revenue": a["revenue"]["total"],
        "pharmacy": a["direct"]["pharmacy"] + a["direct"]["pharmacy_return"],
        "lab": a["direct"]["lab"], "radiology": a["direct"]["radiology"], "blood": a["direct"]["blood"],
        "direct": a["direct"]["total"], "after_direct": a["margins"]["after_direct"],
        "referral": a["acquisition"]["referral"], "ambulance": a["acquisition"]["ambulance"],
        "acquisition": a["acquisition"]["total"], "after_acquisition": a["margins"]["after_acquisition"],
        **{f"bd_{k}": v for k, v in a["bed_day"]["components"].items()},
        "bed_day": a["bed_day"]["total"], "bed_day_rate": a["bed_day"]["rate"],
        "fully_loaded": a["margins"]["fully_loaded"], "fully_loaded_pct": a["margins"]["fully_loaded_pct"],
        "estimates": a["estimates"]["total"],
        "fully_loaded_incl_estimates": a["estimates"]["fully_loaded_incl_estimates"],
        "pending_referral_estimate": a["estimates"]["pending_referral"]["amount"],
        "consumable_estimate": a["estimates"]["consumables"]["estimated_cost"],
        "result": a["result"], "rag": a["decision"]["rag"],
        "collected": c["total_received"], "cash_received": c["by_mode"]["Cash"],
        "cash_headroom": c["cash_limit"]["headroom"], "due": c["still_due"],
        "deposit_coverage_pct": c["deposit_coverage_pct"],
        "sponsor_claim": a["credit"]["claim_amount"] if a["credit"] else None,
        "sponsor_received": a["credit"]["sponsor_received"] if a["credit"] else None,
        "outstanding_ar": a["credit"]["outstanding_ar"] if a["credit"] else None,
        "ageing_bucket": a["credit"]["ageing_bucket"] if a["credit"] else None,
        "claim_status": ((a["credit"]["claim"] or {}).get("workflow_state") or "NO CLAIM") if a["credit"] else None,
        "preauth_approved": ((a["credit"]["claim"] or {}).get("preauth_approved")) if a["credit"] else None,
        "daily_stay_billing": a["run_rate"]["daily_stay_billing"], "daily_gap": a["run_rate"]["daily_gap"],
        "days_to_zero": a["run_rate"]["days_to_zero_margin"],
        "flags": [f["code"] for f in a["flags"]], "flag_count": len(a["flags"]),
        "validation_status": a["validation_status"],
    }


def _blank() -> dict:
    return {k: ZERO for k in ("revenue", "net_billed", "copay", "pre_conversion", "direct", "pharmacy", "lab",
                              "radiology", "blood", "referral", "ambulance", "acquisition", "bed_day",
                              "bd_doctor_department", "bd_other_doctor", "bd_admin_salaries",
                              "bd_other_indirect", "bd_rental", "after_direct", "after_acquisition",
                              "fully_loaded", "collected", "due", "bed_days_arpob", "estimates",
                              "fully_loaded_incl_estimates")} | {"cases": 0, "loss_cases": 0, "profit_cases": 0}


def summarise(rows: list[dict]) -> dict:
    t = _blank()
    for r in rows:
        t["cases"] += 1
        t["loss_cases"] += r["fully_loaded"] < 0
        t["profit_cases"] += r["fully_loaded"] > 0
        for k in list(t):
            if k in r and isinstance(t[k], Decimal) and r[k] is not None:
                t[k] += r[k]
        t["bed_days_arpob"] += max(ONE, r["bed_days"] or ZERO)
    rev = t["revenue"]
    t["direct_pct"] = pct(t["direct"], rev)
    t["acquisition_pct"] = pct(t["acquisition"], rev)
    t["bed_day_pct"] = pct(t["bed_day"], rev)
    t["after_direct_pct"] = pct(t["after_direct"], rev)
    t["after_acquisition_pct"] = pct(t["after_acquisition"], rev)
    t["fully_loaded_pct"] = pct(t["fully_loaded"], rev)
    t["fully_loaded_incl_estimates_pct"] = pct(t["fully_loaded_incl_estimates"], rev)
    t["collection_pct"] = pct(t["collected"], rev)
    t["arpob"] = (rev / t["bed_days_arpob"]).quantize(Decimal("0.01")) if t["bed_days_arpob"] else None
    t["avg_bed_day_overhead"] = (t["bed_day"] / t["bed_days_arpob"]).quantize(Decimal("0.01")) if t["bed_days_arpob"] else None
    t["total_cost"] = t["direct"] + t["acquisition"] + t["bed_day"]
    return t


def group_by(rows: list[dict], key: str) -> list[dict]:
    groups = defaultdict(list)
    for r in rows:
        groups[r.get(key) or "Unknown"].append(r)
    out = [{"group": g, **summarise(rs)} for g, rs in groups.items()]
    out.sort(key=lambda x: -x["revenue"])
    return out
