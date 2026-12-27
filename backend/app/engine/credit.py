"""Credit / insurance block (prompts A5) and package economics."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from .models import ZERO, BillStatusRow, ChargeLine, Claim
from .pnl import pct

BUCKETS = [(30, "0–30"), (60, "31–60"), (90, "61–90"), (180, "91–180"), (365, "181–365")]


def ageing_bucket(days: Optional[int]) -> Optional[str]:
    if days is None:
        return None
    for upper, label in BUCKETS:
        if days <= upper:
            return label
    return ">365"


def compute_credit(status_rows: list[BillStatusRow], claims: list[Claim], sponsor: Optional[str],
                   running_bill: Decimal, as_of: date, rules: dict) -> dict:
    active = [b for b in status_rows if (b.bill_status or "").lower() != "cancelled"]
    claim_amt = sum((b.total_sponsor_amt for b in active), ZERO)
    received = sum((b.total_sponsor_paid_amt for b in active), ZERO)
    # Deduction only on Closed bills (A5): what the sponsor did not pay on a closed bill.
    deduction = sum((b.total_sponsor_amt - b.total_sponsor_paid_amt for b in active
                     if (b.bill_status or "").lower() == "closed"), ZERO)
    ar = sum((b.total_sponsor_due_amt for b in active if (b.bill_status or "").lower() != "closed"), ZERO)
    prim = next((b for b in active if b.primary_bill), active[0] if active else None)
    fin = prim.bill_finalized_date if prim else None
    days = (as_of - fin).days if fin else None

    claim = None
    if claims:
        c = sorted(claims, key=lambda x: (x.admitted_date or date.min), reverse=True)[0]
        claim = {k: getattr(c, k) for k in c.__dataclass_fields__}
    warnings = []
    if not claims:
        warnings.append({"code": "CREDIT_NO_CLAIM", "detail": "Credit visit with no Insider claim found."})
    else:
        c = claims[0]
        state = (c.workflow_state or "").lower()
        approved = c.final_approval or c.preauth_approved
        if approved and running_bill > approved:
            warnings.append({"code": "CREDIT_BILL_ABOVE_PREAUTH",
                             "detail": f"Running bill ₹{running_bill:,.0f} exceeds approved ₹{approved:,.0f}.",
                             "amount": running_bill - approved})
        if "reject" in state or c.rejection_category:
            warnings.append({"code": "CREDIT_REJECTED", "detail": f"Claim rejected ({c.rejection_category or state})."})
        elif "submit" not in state and "approv" not in state and "settle" not in state and not c.received:
            warnings.append({"code": "CREDIT_NOT_SUBMITTED", "detail": f"Claim state '{c.workflow_state}'."})
        elif "await" in state or ("submit" in state and not c.claim_approved):
            warnings.append({"code": "CREDIT_AWAITING_APPROVAL", "detail": f"Claim state '{c.workflow_state}'."})
        if not c.settlement_date and ar > 0:
            warnings.append({"code": "CREDIT_UNSETTLED", "detail": "Claim not settled.", "amount": ar})
    if ar > 0 and days is not None and days > rules["ar_days_alert"]:
        warnings.append({"code": "CREDIT_AR_AGED", "detail": f"Outstanding AR ₹{ar:,.0f} is {days} days old.",
                         "amount": ar})
    if claim_amt > 0 and deduction / claim_amt * 100 > Decimal(str(rules["large_deduction_pct"])):
        warnings.append({"code": "CREDIT_LARGE_DEDUCTION",
                         "detail": f"Deduction ₹{deduction:,.0f} is {deduction / claim_amt * 100:.1f}% of the claim.",
                         "amount": deduction})
    return {"sponsor": sponsor, "claim_amount": claim_amt, "sponsor_received": received,
            "deduction": deduction, "outstanding_ar": ar, "bill_finalized_date": fin,
            "days_since_finalized": days, "ageing_bucket": ageing_bucket(days) if ar > 0 else None,
            "claim": claim, "claims_found": len(claims), "warnings": warnings}


def compute_package(charges: list[ChargeLine], net_billed: Decimal, consumable_cost: Decimal,
                    after_direct: Decimal, after_acq: Decimal, fully_loaded: Decimal) -> Optional[dict]:
    """Package cases: rate-card value = Σ item charges before the 'Package Margin' line."""
    pm = [c for c in charges if (c.charge_head or "").lower() == "package margin"]
    if not pm:
        return None
    rate_card = sum((c.net for c in charges if (c.charge_head or "").lower() != "package margin"), ZERO)
    margin_line = sum((c.net for c in pm), ZERO)
    package_amt = rate_card + margin_line
    return {"rate_card_value": rate_card, "package_margin_line": margin_line, "package_amount": package_amt,
            "net_billed": net_billed, "consumable_cost": consumable_cost,
            "consumable_pct_of_package": pct(consumable_cost, package_amt),
            "margin_after_direct": after_direct, "margin_after_acquisition": after_acq,
            "fully_loaded": fully_loaded}
