"""Financial warning and exception engine (prompts A7). Flags never modify financial data."""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Optional

from .models import ZERO, VisitInputs

SEV_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


def flag(code, title, severity, description, *, amount=None, component=None, reason="", action="",
         source="", status="review") -> dict:
    return {"code": code, "title": title, "severity": severity, "description": description,
            "amount": amount, "component": component, "reason": reason, "action": action,
            "source": source, "status": status}


def daily_run_rate(inp: VisitInputs, pnl: dict, rules: dict) -> dict:
    heads = {h.lower() for h in rules["stay_charge_heads"]}
    stay = sum((c.net for c in inp.charges if (c.charge_head or "").lower() in heads), ZERO)
    days = pnl["bed_day"]["own_days"] or ZERO
    rate = pnl["bed_day"]["rate"]
    daily_stay = (stay / days) if days > 0 else None
    gap = (rate - daily_stay) if daily_stay is not None else None
    margin = pnl["margins"]["fully_loaded"]
    days_to_zero: Optional[Decimal] = None
    if gap is not None and gap > 0:
        days_to_zero = (margin / gap).quantize(Decimal("0.1")) if margin > 0 else ZERO
    return {"stay_billing": stay, "daily_stay_billing": daily_stay, "bed_day_rate": rate,
            "daily_gap": gap, "loses_each_day": bool(gap is not None and gap > 0),
            "days_to_zero_margin": days_to_zero,
            "heads": rules["stay_charge_heads"]}


def compute_flags(inp: VisitInputs, pnl: dict, coll: dict, credit: Optional[dict],
                  package: Optional[dict], run_rate: dict, rules: dict) -> list[dict]:
    out: list[dict] = []
    s = pnl["summary"]
    rev = pnl["revenue"]["total"]

    # Data-quality / classification
    if pnl["classification"] == "FINAL" and "still Open" in pnl["classification_note"]:
        out.append(flag("BILL_OPEN_AFTER_DISCHARGE", "Discharged with primary bill still Open", "medium",
                        pnl["classification_note"], component="Revenue",
                        reason="Open bills can change after the cost table was built.",
                        action="Finalise the bill in HIMS; re-run the P&L after the next refresh.",
                        source=f"staging.bills / {s['visit_id']}"))

    # 1. On-bed daily loss
    if pnl["classification"] == "INTERIM" and run_rate["loses_each_day"]:
        dz = run_rate["days_to_zero_margin"]
        out.append(flag(
            "ONBED_DAILY_LOSS", "Each extra day loses money", "high" if (dz is not None and dz <= 3) else "medium",
            f"Daily stay billing ₹{run_rate['daily_stay_billing']:,.0f} vs bed-day rate ₹{run_rate['bed_day_rate']:,.0f}: "
            f"each extra day loses about ₹{run_rate['daily_gap']:,.0f}"
            + (f"; current margin is used up in {dz} days." if dz is not None else "."),
            amount=run_rate["daily_gap"], component="Bed-day Overhead",
            reason="Daily overhead allocation exceeds daily stay billing (bed, ICU, nursing, duty doctor, IP visit).",
            action="Review discharge planning and daily charges with the treating team.",
            source="staging.bill_charge stay heads ÷ bed days vs bed_day_cost_rate_total", status="confirmed"))

    # 2. Doctor fees billed but not costed
    dheads = {h.lower() for h in rules["doctor_fee_heads"]}
    doc_fees = sum((c.net for c in inp.charges if (c.charge_head or "").lower() in dheads), ZERO)
    if doc_fees > 0:
        out.append(flag("DOCTOR_FEES_NOT_COSTED", "Doctor fees billed but not costed per case", "info",
                        f"₹{doc_fees:,.0f} billed under Surgeon/Doctor, Anesthetist, Cross Consultation and "
                        "IP Doctor Visit. Doctors are costed only through bed-day overheads.",
                        amount=doc_fees, component="Bed-day Overhead",
                        reason="Known limitation: per-case doctor payouts are not in the costing model.",
                        action="If any doctor is paid per case, the true margin is lower than shown.",
                        source="staging.bill_charge"))

    # 3. Package economics
    if package:
        cp = package["consumable_pct_of_package"]
        bad = package["margin_after_acquisition"] < 0 or (cp is not None and cp >= Decimal(str(rules["package_consumable_alert_pct"])))
        if bad:
            out.append(flag("PACKAGE_ECONOMICS", "Package does not cover consumables and referral",
                            "critical" if package["margin_after_acquisition"] < 0 else "high",
                            f"Consumables ₹{package['consumable_cost']:,.0f} = {cp}% of package "
                            f"₹{package['package_amount']:,.0f}; margin after acquisition "
                            f"₹{package['margin_after_acquisition']:,.0f}.",
                            amount=package["margin_after_acquisition"], component="Direct Cost",
                            reason="A case that does not cover its consumables and referral is a loss whatever the overhead allocation.",
                            action="Review package selection, rate card and consumable kit.",
                            source="staging.bill_charge (Package Margin) + direct cost", status="confirmed"))

    # 4. Referral anomalies
    titles = {"REF_TARGET_INCENTIVE": ("Target-incentive referral moved to group level", "medium"),
              "REF_NON_REFERRAL_ITEMS": ("Referral remarks include non-referral items", "high"),
              "REF_PROPOSED_APPROVED_GAP": ("Approved referral far from proposed", "low"),
              "REF_LEAD_AFTER_DISCHARGE": ("Referral lead created after discharge", "high"),
              "REF_NO_REF_CASE_PAID": ("'No Ref' remark but referral paid", "high")}
    for a in pnl["referral"]["anomalies"]:
        t, sev = titles[a["code"]]
        out.append(flag(a["code"], t, sev, a["detail"], amount=a["amount"], component="Acquisition – Referral",
                        reason="Referral anomaly rule (A7.4).", action="Referral team to review the lead and payout.",
                        source=f"staging.tab_referral_calculation / {a['lead']}"))

    # 5. Copay mismatch
    copay_text = any(re.search(r"co-?pay", " ".join(filter(None, (l.remarks, l.vp_remarks))), re.I)
                     for l in inp.referrals) or any(re.search(r"co-?pay", " ".join(filter(None, (r.payment_type, r.payment_type_detailed))), re.I)
                                                    for r in inp.receipts)
    if copay_text and pnl["revenue"]["copay"] == 0:
        out.append(flag("COPAY_MISMATCH", "Copay mentioned but HIMS copay is zero", "high",
                        "Referral remarks or receipts mention copay while copay_paid_amount is ₹0.",
                        component="Revenue", reason="Copay may be unrecorded income or mis-posted in a referral payout.",
                        action="Billing team to confirm whether copay was collected and post it in HIMS.",
                        source="tab_referral_calculation.remarks / landing.collections"))

    # 6. Inter-company issues
    firm = s.get("firm")
    pharm_firms = {f.upper() for f in rules["pharmacy_entity_firms"]}
    if firm:
        other = {}
        for sl in inp.sales:
            f = (sl.firm_name or "").strip()
            if f and f.upper() != firm.upper() and f.upper() not in pharm_firms:
                other.setdefault((f, sl.store_name), ZERO)
                other[(f, sl.store_name)] += sl.cost
        for (f, store), cost in other.items():
            out.append(flag("INTER_COMPANY", "Consumables issued by another hospital firm", "medium",
                            f"{store or 'Store'} ({f}) issued items costing ₹{cost:,.0f} to a {firm} patient.",
                            amount=cost, component="Direct Cost – Pharmacy",
                            reason="Issuing firm differs from the visit's hospital firm.",
                            action="Check that an inter-company charge was raised.",
                            source="staging.sales_item.firm_name"))
    elif inp.sales:
        out.append(flag("FIRM_UNMAPPED", "Hospital firm for this centre is not configured", "low",
                        f"Cannot run the inter-company check: no firm mapped for centre {s['centre']}.",
                        reason="Firm mapping (data context section 1.1) not supplied.",
                        action="Add the centre's firm in Settings.", source="settings.centre_firms"))

    # 7. Credit issues
    if credit:
        sev = {"CREDIT_NO_CLAIM": "high", "CREDIT_BILL_ABOVE_PREAUTH": "high", "CREDIT_REJECTED": "critical",
               "CREDIT_AR_AGED": "medium", "CREDIT_LARGE_DEDUCTION": "medium", "CREDIT_NOT_SUBMITTED": "medium",
               "CREDIT_AWAITING_APPROVAL": "low", "CREDIT_UNSETTLED": "low"}
        for w in credit["warnings"]:
            out.append(flag(w["code"], w["detail"].split(".")[0], sev.get(w["code"], "medium"), w["detail"],
                            amount=w.get("amount"), component="Collections – Sponsor",
                            reason="Credit check (A7.7).", action="Credit/TPA desk to follow up the claim.",
                            source="staging.tab_cashless_claims / staging.bills", status="confirmed"))

    # 8. Cash limit (s.269ST)
    cl = coll["cash_limit"]
    if cl["level"] != "ok":
        out.append(flag("CASH_LIMIT", "Cash receipts near the ₹2 lakh limit" if cl["level"] == "warning"
                        else "Cash receipts at or above ₹2 lakh", "critical" if cl["level"] == "breach" else "high",
                        f"Cash received for this episode ₹{cl['cash_received_episode']:,.0f}; headroom "
                        f"₹{cl['headroom']:,.0f} (must stay below ₹2,00,000). Confirm with the tax team.",
                        amount=cl["cash_received_episode"], component="Collections – Cash",
                        reason="Section 269ST – a hospital stay is usually treated as one event.",
                        action="Take any further payment by non-cash modes. Confirm with the tax team.",
                        source="landing.collections (IP + related OP)", status="confirmed"))

    # 9. Billing housekeeping
    for b in inp.closed_op_bills_during_stay:
        out.append(flag("BILLING_HOUSEKEEPING", "Bill posted to a closed OP visit during the stay", "low",
                        f"₹{b['amount']:,.0f} billed on {b['bill_no']} (OP visit {b['visit_id']}) while the patient was an inpatient.",
                        amount=b["amount"], component="Revenue",
                        reason="Charges belong to the IP visit.", action="Billing to move the charge to the IP visit.",
                        source=f"staging.bills / {b['bill_no']}"))

    # 10. Missing consumable cost
    cons = pnl["estimates"]["consumables"]
    if cons["lines"]:
        est = cons["estimated_cost"]
        out.append(flag("MISSING_CONSUMABLE_COST", "Inventory items billed without a costed issue",
                        "high" if est > 0 else "medium",
                        f"₹{cons['uncosted_billed']:,.0f} of Inventory Item lines have no cost in the final table"
                        + (f"; estimated cost ₹{est:,.0f} (ESTIMATE)." if est > 0 else "; review only."),
                        amount=est or cons["uncosted_billed"], component="Direct Cost",
                        reason="Known gap: Nizamabad cath-lab consumables are not costed in the final table.",
                        action="Data team to cost inventory items in the final table. Margin shown is overstated.",
                        source="staging.bill_charge vs staging.sales_item"))

    # Tie-out failures are surfaced as flags too – never hidden
    if not coll["tie_out"]["ok"]:
        out.append(flag("TIEOUT_COLLECTIONS", "Receipts do not tie to bills", "medium",
                        f"Receipts ₹{coll['tie_out']['receipts']:,.0f} vs Σ total_paid ₹{coll['tie_out']['bills_total_paid']:,.0f}.",
                        amount=coll["tie_out"]["difference"], component="Collections",
                        reason="Refresh timing or missing sponsor receipts (before Aug-2026).",
                        action="Re-check after the next hourly refresh.", source="landing.collections vs staging.bills"))
    if coll["duplicates"]:
        out.append(flag("DUPLICATE_RECEIPTS", "Duplicate receipt rows ignored", "low",
                        f"{len(coll['duplicates'])} identical receipt row(s) counted once.",
                        component="Collections", reason="Same receipt number, bill and amount.",
                        action="Data team to check the collections load.", source="landing.collections"))
    if rev == 0:
        out.append(flag("ZERO_REVENUE", "Visit has zero revenue", "medium", "Percentages are shown as N/A.",
                        component="Revenue", reason="No billed amount.", action="Check billing.", source="core table"))

    out.sort(key=lambda f: SEV_ORDER.get(f["severity"], 9))
    return out
