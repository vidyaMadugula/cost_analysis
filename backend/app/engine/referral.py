"""Referral (acquisition) rules – Case_PnL_Prompts_v1.md A3/A7.4 and context doc section 4.

Four amounts are kept strictly apart and never mixed:
  * actual paid (case level)  – core `cost_total_referral_paid_amount`, less target-incentive lines
  * approved but unpaid        – approved on referral lines but not yet in the paid column (memo)
  * pending estimate           – 20% x (revenue - pharmacy billed) for eligible pending leads (estimate)
  * group-level incentives     – target/offer lines moved out of the case, shown once at group level
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Optional

from .models import ZERO, ReferralLine

LEAD_DATE_RE = re.compile(r"LEAD-(\d{4})-(\d{2})-(\d{2})", re.I)


def lead_created_date(lead: str) -> Optional[date]:
    m = LEAD_DATE_RE.search(lead or "")
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _text(line: ReferralLine) -> str:
    return " ".join(x for x in (line.remarks, line.vp_remarks) if x)


def is_target_incentive(line: ReferralLine, rules: dict) -> bool:
    return bool(re.search(rules["target_incentive_pattern"], _text(line), re.I))


def analyse_referrals(
    lines: list[ReferralLine],
    recorded_paid: Decimal,
    revenue: Decimal,
    pharmacy_billed_net: Decimal,
    discharge_date: Optional[date],
    rules: dict,
) -> dict:
    pr = rules["pending_referral"]
    states = {s.lower() for s in pr["workflow_states"]}
    eligible = {s.lower() for s in pr["eligible_types"]}

    out_lines, anomalies = [], []
    incentive_total = ZERO
    approved_case = ZERO
    proposed_case = ZERO
    leads: dict[str, dict] = {}

    for ln in lines:
        lead = leads.setdefault(ln.lead, {
            "lead": ln.lead, "workflow_state": ln.workflow_state, "created": lead_created_date(ln.lead),
            "types": set(), "has_approved": False, "lead_amb_amount": ln.lead_amb_amount,
        })
        if ln.referral_type:
            lead["types"].add(ln.referral_type)
        if not ln.has_line:
            continue
        incentive = is_target_incentive(ln, rules)
        if ln.approved > 0:
            lead["has_approved"] = True
        if incentive:
            incentive_total += ln.approved
            treatment = "group_level_incentive"
        else:
            approved_case += ln.approved
            proposed_case += ln.proposed
            treatment = "case"
        if ln.approved > 0:
            status = "approved"
        elif (ln.workflow_state or "").lower() in states:
            status = "pending"
        else:
            status = "no_amount"
        role = "primary" if ln.is_primary else ("secondary / split" if ln.is_primary is False else "unknown")
        out_lines.append({
            "lead": ln.lead, "workflow_state": ln.workflow_state, "referral_type": ln.referral_type,
            "role": role, "percentage": ln.percentage, "proposed": ln.proposed, "approved": ln.approved,
            "tds": ln.tds, "net_pay": ln.net_pay, "remarks": ln.remarks, "vp_remarks": ln.vp_remarks,
            "management_remarks": ln.management_remarks, "treatment": treatment, "status": status,
        })

        # ---- anomalies (A7.4) – flagged for review, never auto-corrected ----
        txt = _text(ln)
        if incentive:
            anomalies.append({"code": "REF_TARGET_INCENTIVE", "lead": ln.lead, "amount": ln.approved,
                              "detail": f"Target/offer line moved to group level: \"{txt.strip()}\""})
        if txt and re.search(rules["referral_non_referral_item_pattern"], txt, re.I) and not incentive:
            anomalies.append({"code": "REF_NON_REFERRAL_ITEMS", "lead": ln.lead, "amount": ln.approved,
                              "detail": f"Remarks include non-referral items: \"{txt.strip()}\""})
        if ln.proposed > 0 and ln.approved > 0:
            gap = abs(ln.approved - ln.proposed) / ln.proposed
            if gap > Decimal(str(rules["referral_proposed_vs_approved_gap"])):
                anomalies.append({"code": "REF_PROPOSED_APPROVED_GAP", "lead": ln.lead,
                                  "amount": ln.approved - ln.proposed,
                                  "detail": f"Approved ₹{ln.approved:,.0f} vs proposed ₹{ln.proposed:,.0f} "
                                            f"({gap * 100:.0f}% difference)"})
        if ln.management_remarks and re.search(rules["no_referral_pattern"], ln.management_remarks, re.I) \
                and ln.approved > 0:
            anomalies.append({"code": "REF_NO_REF_CASE_PAID", "lead": ln.lead, "amount": ln.approved,
                              "detail": f"Management remark \"{ln.management_remarks}\" but "
                                        f"₹{ln.approved:,.0f} approved ({role})"})

    for lead in leads.values():
        if lead["created"] and discharge_date and lead["created"] > discharge_date:
            anomalies.append({"code": "REF_LEAD_AFTER_DISCHARGE", "lead": lead["lead"], "amount": None,
                              "detail": f"Lead created {lead['created']:%d-%b-%Y}, after discharge "
                                        f"{discharge_date:%d-%b-%Y}"})

    # Target-incentive lines are removed from the case; cannot remove more than was recorded as paid.
    incentive_in_paid = min(incentive_total, recorded_paid) if recorded_paid > 0 else ZERO
    case_paid = recorded_paid - incentive_in_paid
    approved_unpaid = max(ZERO, approved_case - case_paid)

    # ---- pending referral estimate (agreed 15-Dec-2026) ----
    pending = {"applies": False, "amount": ZERO, "rate": Decimal(str(pr["rate"])),
               "basis": max(ZERO, revenue - pharmacy_billed_net), "reason": "", "lead": None}
    candidates = [l for l in leads.values() if (l["workflow_state"] or "").lower() in states
                  and not l["has_approved"]]
    if not leads:
        pending["reason"] = "No referral lead for this visit (walk-in or lead not created)."
    elif recorded_paid > 0:
        pending["reason"] = "Referral already paid – no estimate."
    elif not candidates:
        pending["reason"] = "No lead in a pending workflow state without an approved amount."
    else:
        lead = candidates[0]
        types = {t.lower() for t in lead["types"]}
        if types and not (types & eligible):
            pending["reason"] = f"Lead type {', '.join(sorted(lead['types']))} not eligible for the estimate."
        else:
            pending.update(
                applies=True, lead=lead["lead"],
                amount=(pending["rate"] * pending["basis"]).quantize(Decimal("0.01")),
                reason=(f"Lead {lead['lead']} is '{lead['workflow_state']}' with nothing paid; "
                        f"estimate = {pending['rate'] * 100:.0f}% x (revenue - pharmacy billed)."
                        + ("" if types else " Lead type not recorded – eligibility needs review.")),
            )

    status = ("paid" if case_paid > 0 else "pending" if pending["applies"]
              else "approved_unpaid" if approved_unpaid > 0 else "none" if not leads else "no_amount")
    return {
        "recorded_paid": recorded_paid,
        "group_level_incentive_removed": incentive_in_paid,
        "group_level_incentive_total": incentive_total,
        "case_paid": case_paid,
        "approved_case": approved_case,
        "approved_unpaid": approved_unpaid,
        "proposed_case": proposed_case,
        "pending_estimate": pending,
        "status": status,
        "leads": [{"lead": l["lead"], "workflow_state": l["workflow_state"], "created": l["created"],
                   "types": sorted(l["types"]), "ambulance_on_lead": l["lead_amb_amount"]}
                  for l in leads.values()],
        "lines": out_lines,
        "anomalies": anomalies,
    }
