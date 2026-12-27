"""Collections block (prompts A4) – cash actually received is kept apart from revenue.

Receipts come from landing.collections; still due and the tie-out total from staging.bills.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from .models import ZERO, BillStatusRow, Receipt
from .pnl import pct

MODES = ["Cash", "Card/EDC", "UPI", "NEFT", "Sponsor", "Other"]


def receipt_mode(r: Receipt) -> str:
    t = " ".join(x for x in (r.payment_type, r.payment_type_detailed, r.payment_mode) if x).lower()
    if "sponsor" in t or "insurance" in t or "tpa" in t:
        return "Sponsor"
    mode = (r.payment_mode or r.payment_type_detailed or "").lower()
    if "cash" in mode:
        return "Cash"
    if "upi" in mode:
        return "UPI"
    if "card" in mode or "edc" in mode or "debit" in mode or "credit card" in mode:
        return "Card/EDC"
    if any(k in mode for k in ("neft", "rtgs", "imps", "bank", "transfer", "cheque")):
        return "NEFT"
    return "Other"


def dedupe_receipts(receipts: list[Receipt]) -> tuple[list[Receipt], list[dict]]:
    """Identical receipt rows (same receipt_no, bill_no, amount) are counted once and reported."""
    seen, kept, dups = set(), [], []
    for r in receipts:
        key = (r.receipt_no, r.bill_no, r.amount)
        if key in seen:
            dups.append({"receipt_no": r.receipt_no, "bill_no": r.bill_no, "amount": r.amount})
            continue
        seen.add(key)
        kept.append(r)
    return kept, dups


def compute_collections(receipts: list[Receipt], status_rows: list[BillStatusRow], revenue: Decimal,
                        net_billed: Decimal, total_cost: Decimal, related_op_cash: Decimal,
                        rules: dict, classification: str) -> dict:
    kept, dups = dedupe_receipts(receipts)
    by_mode = {m: ZERO for m in MODES}
    schedule = []
    for r in sorted(kept, key=lambda x: (x.receipt_date or date.min, x.receipt_no)):
        m = receipt_mode(r)
        by_mode[m] += r.amount
        schedule.append({"receipt_no": r.receipt_no, "bill_no": r.bill_no, "date": r.receipt_date,
                         "amount": r.amount, "payment_type": r.payment_type, "mode": r.payment_mode,
                         "category": m, "parse_error": r.parse_error})
    total = sum(by_mode.values(), ZERO)
    sponsor = by_mode["Sponsor"]
    patient = total - sponsor
    active = [b for b in status_rows if (b.bill_status or "").lower() != "cancelled"]
    still_due = sum((b.total_due_amt for b in active), ZERO)
    bills_total_paid = sum((b.total_paid for b in active), ZERO)
    tol = Decimal(str(rules["tolerance_rupees"]))
    diff = total - bills_total_paid

    cash_episode = by_mode["Cash"] + related_op_cash
    lim = Decimal(str(rules["cash_limit"]["limit"]))
    warn = Decimal(str(rules["cash_limit"]["warn_at"]))
    level = "breach" if cash_episode >= lim else "warning" if cash_episode >= warn else "ok"
    return {
        "total_received": total, "patient_received": patient, "sponsor_received": sponsor,
        "by_mode": by_mode, "still_due": still_due,
        "collection_pct": pct(total, revenue),
        "deposit_coverage_pct": pct(total, net_billed),
        "cash_less_total_cost": total - total_cost,
        "schedule": schedule, "duplicates": dups,
        "parse_errors": [s for s in schedule if s["parse_error"]],
        "tie_out": {"receipts": total, "bills_total_paid": bills_total_paid, "difference": diff,
                    "ok": abs(diff) <= tol,
                    "note": "Receipts must equal Σ total_paid on the visit's bills (staging.bills). "
                            "Sponsor receipts exist in landing.collections only from Aug-2026."},
        "cash_limit": {"cash_received_episode": cash_episode, "ip_cash": by_mode["Cash"],
                       "related_op_cash": related_op_cash, "limit": lim, "warn_at": warn,
                       "headroom": max(ZERO, lim - cash_episode), "level": level,
                       "note": "Section 269ST: cash from one person for one event must stay below ₹2 lakh. "
                               "Operational warning only – confirm with the tax team."},
        "interim_note": ("Running bill – collections are to date, case not final."
                         if classification == "INTERIM" else None),
    }
