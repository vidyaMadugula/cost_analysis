"""Discount and pricing decision support (context doc section 5, agreed 15-Dec-2026).

Decision-support only: nothing here approves a discount.

    ARPOB              = revenue / max(1, bed days)
    Green              = margin >= target AND ARPOB >= target
    Amber              = margin up to 5 points below target, OR ARPOB below target
    Red                = margin more than 5 points below target, OR margin after acquisition < 0
    Max further discount D: (R-D - direct - acq(D) - bed) / (R-D) >= target margin
                        AND (R-D) / bed_days >= target ARPOB
    Cash floor D:       largest D before R - D - direct - acq(D) < 0
    acq(D) = fixed acquisition + e x (R - D - pharmacy billed), e = pending-referral rate when the
    estimate applies (the estimate falls with the discount), else 0.
"""
from __future__ import annotations

from decimal import ROUND_FLOOR, Decimal
from typing import Optional

from .models import ZERO
from .rules import targets_for

ONE = Decimal(1)


def _floor(x: Decimal) -> Decimal:
    return x.quantize(Decimal("1"), rounding=ROUND_FLOOR)


def compute_decision(pnl: dict, rules: dict, use_estimates: bool = True) -> dict:
    t = targets_for(rules, pnl["summary"]["centre"])
    R = pnl["revenue"]["total"]
    direct = pnl["direct"]["total"]
    bed = pnl["bed_day"]["total"]
    fixed_acq = pnl["acquisition"]["total"]
    est = pnl["estimates"]
    pend = est["pending_referral"]
    cons_est = est["consumables"]["estimated_cost"] if est["consumables"]["estimate_applies"] else ZERO
    e = pend["rate"] if (use_estimates and pend["applies"]) else ZERO
    if use_estimates:
        direct = direct + cons_est
    P = pnl["revenue"]["pharmacy_billed_net"]
    days = max(ONE, pnl["bed_day"]["days"] or ZERO)
    tm = t.margin_pct / 100

    acq_now = fixed_acq + e * max(ZERO, R - P)
    fl = R - direct - acq_now - bed
    margin_pct = (fl / R * 100) if R else None
    after_acq = R - direct - acq_now
    arpob = R / days

    reasons = []
    if R == 0:
        rag = "N/A"
        reasons.append("Revenue is zero – classification not applicable.")
    else:
        gap = t.margin_pct - margin_pct
        if after_acq < 0:
            rag = "RED"; reasons.append(f"Margin after acquisition is negative (₹{after_acq:,.0f}).")
        elif gap > Decimal(str(rules["amber_band_points"])):
            rag = "RED"; reasons.append(f"Fully loaded margin {margin_pct:.1f}% is more than "
                                        f"{rules['amber_band_points']} points below target {t.margin_pct}%.")
        elif gap > 0 or arpob < t.arpob:
            rag = "AMBER"
            if gap > 0:
                reasons.append(f"Margin {margin_pct:.1f}% is within {rules['amber_band_points']} points below target.")
            if arpob < t.arpob:
                reasons.append(f"ARPOB ₹{arpob:,.0f} below target ₹{t.arpob:,.0f}.")
        else:
            rag = "GREEN"; reasons.append("Margin and ARPOB both meet target.")

    # Constraint 1 (margin): X(1 - tm - e) >= direct + bed + fixed_acq - e*P, X = R - D
    def solve(coef: Decimal, rhs: Decimal) -> Optional[Decimal]:
        if coef <= 0:
            return None
        return rhs / coef

    x_margin = solve(ONE - tm - e, direct + bed + fixed_acq - e * P)
    x_arpob = t.arpob * days
    x_floor = solve(ONE - e, direct + fixed_acq - e * P)

    def max_d(x_min: Optional[Decimal]) -> Optional[Decimal]:
        if x_min is None:
            return None
        return max(ZERO, _floor(R - x_min))

    d_margin, d_arpob = max_d(x_margin), max_d(x_arpob)
    candidates = [d for d in (d_margin, d_arpob) if d is not None]
    d_target = min(candidates) if candidates else None
    binding = None
    if d_target is not None:
        binding = "target margin" if d_target == d_margin else "target ARPOB"
    return {
        "targets": {"margin_pct": t.margin_pct, "arpob": t.arpob, "source": t.source, "status": t.status},
        "basis": "incl. estimates (pending referral and consumable estimates)" if use_estimates else "recorded only",
        "metrics": {"revenue": R, "fully_loaded": fl, "fully_loaded_pct": margin_pct, "arpob": arpob,
                    "bed_days_used": days, "after_acquisition": after_acq},
        "rag": rag, "reasons": reasons,
        "max_further_discount": d_target, "binding_constraint": binding,
        "max_discount_by_margin": d_margin, "max_discount_by_arpob": d_arpob,
        "cash_floor_discount": max_d(x_floor),
        "pending_referral_falls_with_discount": bool(e),
        "note": "Decision support only – not an approved discount. Targets are placeholders until the CFO confirms.",
    }
