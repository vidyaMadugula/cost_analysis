"""Business rules and thresholds used by the engine.

Every value here comes from Wellness_Hospitals_Case_Costing_Context_v1.md or
Case_PnL_Prompts_v1.md. Values marked PLACEHOLDER are not CFO-approved; they are editable in
Settings (stored in the app database, audit-logged) and are never baked into a formula.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional

DEFAULT_RULES: dict = {
    "targets": {
        # PLACEHOLDER until the CFO confirms (context doc section 5 / open item 3).
        "group": {"fully_loaded_margin_pct": 20.0, "arpob": 27500.0},
        "centres": {},  # e.g. {"Kompally": {"fully_loaded_margin_pct": 15.0, "arpob": 25000}}
        "status": "PLACEHOLDER – pending CFO confirmation",
    },
    "amber_band_points": 5.0,  # Amber: margin up to 5 points below target
    "pending_referral": {
        "rate": 0.20,  # 20% of revenue excluding pharmacy billed (agreed 15-Dec-2026)
        "workflow_states": ["Admitted", "Discharged", "Submitted for Approval", "Submitted for VP Approval"],
        "eligible_types": ["HVC", "Doctor Referral", "Corp/Govt"],
    },
    "target_incentive_pattern": r"(target|incentive|offer|achieved\s*\d+\s*cases?|\d+\s*cases?\s*achieved)",
    "no_referral_pattern": r"no\s*ref",
    "referral_non_referral_item_pattern": r"(co-?pay|\bMVR\b|\+)",
    "referral_proposed_vs_approved_gap": 0.25,  # flag when |approved-proposed|/proposed exceeds this
    "consumables": {
        "estimate_centres": ["Nizamabad"],  # documented gap: Nizamabad cath-lab consumables only
        "charge_heads": ["Inventory Item"],
        "fallback_pct_of_billed": 0.40,
    },
    "package_placeholder_centres": ["Begumpet"],  # ₹0 "Package Charges" lines are a standard placeholder
    "stay_charge_heads": [
        "Bed Charge", "Bed Charge (ICU)", "Nurse Charge", "Nurse Charge (ICU)",
        "Duty Doctor Charge", "Duty Doctor Charge (ICU)", "IP Doctor Visit",
    ],
    "doctor_fee_heads": ["Surgeon/Doctor", "Anesthetist", "Cross Consultation", "IP Doctor Visit"],
    "package_consumable_alert_pct": 50.0,  # flag packages whose consumables exceed this % of package
    "cash_limit": {"limit": 200000.0, "warn_at": 150000.0},  # s.269ST – operational warning only
    "ar_days_alert": 30,
    "large_deduction_pct": 10.0,
    "stale_admission_days": 60,
    "watchlist_days_to_zero": 3,
    "deposit_coverage_alert_pct": 50.0,
    "tolerance_rupees": 1.0,
    # Hospital firm per centre (data context file section 1.1 was NOT supplied – only the two firms
    # named in the case notes are prefilled; the rest must be confirmed in Settings).
    "centre_firms": {"Begumpet": "SWHPL", "Lalbungalow": "SMA"},
    "pharmacy_entity_firms": ["WHCP"],  # WHCP on OP pharmacy counter sales is normal
}


def merged_rules(overrides: Optional[dict]) -> dict:
    """Deep-merge saved overrides onto the documented defaults."""
    rules = copy.deepcopy(DEFAULT_RULES)

    def _merge(dst, src):
        for k, v in (src or {}).items():
            if isinstance(v, dict) and isinstance(dst.get(k), dict):
                _merge(dst[k], v)
            else:
                dst[k] = v

    _merge(rules, overrides or {})
    return rules


@dataclass
class Targets:
    margin_pct: Decimal
    arpob: Decimal
    source: str  # "group" | "centre override"
    status: str = field(default="")


def targets_for(rules: dict, centre: Optional[str]) -> Targets:
    t = rules["targets"]
    grp = t["group"]
    ov = (t.get("centres") or {}).get(centre or "", {}) if centre else {}
    return Targets(
        margin_pct=Decimal(str(ov.get("fully_loaded_margin_pct", grp["fully_loaded_margin_pct"]))),
        arpob=Decimal(str(ov.get("arpob", grp["arpob"]))),
        source="centre override" if ov else "group",
        status=t.get("status", ""),
    )
