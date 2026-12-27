"""Batch analysis (discharged / on-bed), dashboard aggregation, reports and batch tie-out.

Each batch is pulled once per (period, freshness, rules version) and cached; every screen and export
for that period uses the same visit-level engine results, so the dashboard always equals the sum of
the patient P&Ls.
"""
from __future__ import annotations

import threading
import time
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from ..config import settings
from ..data.base import DataSourceError, InvalidInput
from ..engine.aggregate import group_by, summarise, visit_row
from ..engine.case import analyse_visit
from . import context as ctx

ZERO = Decimal(0)
_cache: dict = {}
_lock = threading.Lock()

FILTER_KEYS = ["centre", "department", "doctor", "payer_category", "sponsor", "case_type", "classification",
               "result", "rag"]


def check_range(date_from: date, date_to: date):
    if date_from > date_to:
        raise InvalidInput("The start date is after the end date.", "Choose a valid period.")
    if (date_to - date_from).days > settings.max_range_days:
        raise InvalidInput(f"The period is longer than {settings.max_range_days} days.",
                           "Choose a shorter period (large ranges are refused to protect the database).")


def run_batch(kind: str, date_from: Optional[date], date_to: Optional[date], user: Optional[dict] = None) -> dict:
    src = ctx.source()
    token = src.freshness_token() if hasattr(src, "freshness_token") else "x"
    key = (kind, date_from, date_to, token, ctx.rules_version())
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit["at"] < settings.batch_cache_minutes * 60:
            return hit
    t0 = time.time()
    try:
        visits, stale = src.batch(kind, date_from, date_to, ctx.today(), ctx.store().conversion_decisions())
        rules = ctx.rules()
        analyses, errors = [], []
        for v in visits:
            try:
                analyses.append(analyse_visit(v, rules, ctx.today()))
            except Exception as e:  # noqa: BLE001 – one bad visit must not hide the rest, but is reported
                errors.append({"visit_id": v.visit_id, "error": str(e)})
        result = {"at": time.time(), "kind": kind, "from": date_from, "to": date_to, "analyses": analyses,
                  "rows": [visit_row(a) for a in analyses], "stale": stale, "errors": errors,
                  "visit_ids": [v.visit_id for v in visits],
                  "leg_ids": [l.cash_visit_id for v in visits for l in v.conversion_legs if l.merged]}
        ctx.store().log_sync(f"{kind}:{date_from}:{date_to}", True, f"{len(analyses)} visits, {len(errors)} errors",
                             token, len(analyses), round(time.time() - t0, 2))
    except DataSourceError as e:
        ctx.store().log_sync(f"{kind}:{date_from}:{date_to}", False, e.message, token, 0, round(time.time() - t0, 2))
        raise
    with _lock:
        _cache[key] = result
        for k in [k for k, v in _cache.items() if time.time() - v["at"] > settings.batch_cache_minutes * 60]:
            _cache.pop(k, None)
    return result


def clear_cache():
    with _lock:
        _cache.clear()


def apply_filters(rows: list[dict], user: dict, f: dict) -> list[dict]:
    out = []
    for r in rows:
        if user.get("centres") and r["centre"] not in user["centres"]:
            continue
        if any(f.get(k) and str(r.get(k) or "") not in f[k] for k in FILTER_KEYS):
            continue
        if f.get("q") and f["q"].upper() not in f"{r['mr_no']} {r['visit_id']}".upper():
            continue
        out.append(r)
    return out


def filter_options(rows: list[dict]) -> dict:
    return {k: sorted({str(r.get(k)) for r in rows if r.get(k) is not None}) for k in FILTER_KEYS}


def _trend(rows: list[dict], date_from: date, date_to: date) -> list[dict]:
    weekly = (date_to - date_from).days <= 62
    buckets = defaultdict(list)
    for r in rows:
        dd = r["discharged"] or r["admitted"]
        if not dd:
            continue
        k = (dd - timedelta(days=dd.weekday())).isoformat() if weekly else dd.strftime("%Y-%m")
        buckets[k].append(r)
    out = []
    for k in sorted(buckets):
        s = summarise(buckets[k])
        out.append({"period": k, "granularity": "week starting" if weekly else "month", "cases": s["cases"],
                    "revenue": s["revenue"], "total_cost": s["total_cost"], "fully_loaded": s["fully_loaded"],
                    "fully_loaded_pct": s["fully_loaded_pct"], "after_direct_pct": s["after_direct_pct"]})
    return out


def dashboard(date_from: date, date_to: date, user: dict, f: dict) -> dict:
    check_range(date_from, date_to)
    b = run_batch("discharged", date_from, date_to, user)
    scoped = apply_filters(b["rows"], user, {})
    rows = apply_filters(b["rows"], user, f)
    k = summarise(rows)
    cash = [r for r in rows if not r["is_credit"]]
    credit = [r for r in rows if r["is_credit"]]
    flag_counts = Counter(code for r in rows for code in r["flags"])
    losses = sorted([r for r in rows if r["fully_loaded"] < 0], key=lambda r: r["fully_loaded"])
    return {
        "period": {"from": date_from, "to": date_to, "basis": "IP visits discharged in the period (date_of_discharge)"},
        "kpis": k,
        "by_centre": group_by(rows, "centre"), "by_department": group_by(rows, "department"),
        "by_payer": group_by(rows, "payer_category"), "by_doctor": group_by(rows, "doctor")[:15],
        "cash_vs_credit": [{"group": "Cash", **summarise(cash)}, {"group": "Credit", **summarise(credit)}],
        "direct_breakdown": [{"name": n, "value": k[x]} for n, x in
                             (("Pharmacy (net of returns)", "pharmacy"), ("Lab", "lab"), ("Radiology", "radiology"), ("Blood", "blood"))],
        "acquisition_breakdown": [{"name": "Referral (case level)", "value": k["referral"]},
                                  {"name": "Ambulance", "value": k["ambulance"]}],
        "bed_day_breakdown": [{"name": n, "value": k[x]} for n, x in
                              (("Department doctors", "bd_doctor_department"), ("Other doctors", "bd_other_doctor"),
                               ("Admin salaries", "bd_admin_salaries"), ("Other indirect", "bd_other_indirect"),
                               ("Rental", "bd_rental"))],
        "trend": _trend(rows, date_from, date_to),
        "loss_by_department": sorted(
            [{"group": g["group"], "loss_cases": g["loss_cases"], "cases": g["cases"],
              "loss_amount": sum((r["fully_loaded"] for r in rows if (r["department"] or "Unknown") == g["group"]
                                  and r["fully_loaded"] < 0), ZERO)}
             for g in group_by(rows, "department") if g["loss_cases"]], key=lambda x: -x["loss_cases"]),
        "top_losses": losses[:10],
        "flag_counts": [{"code": c, "count": n} for c, n in flag_counts.most_common()],
        "estimates": {"total": k["estimates"], "fully_loaded_incl_estimates": k["fully_loaded_incl_estimates"],
                      "fully_loaded_incl_estimates_pct": k["fully_loaded_incl_estimates_pct"]},
        "group_level_incentives": sum((a["referral"]["group_level_incentive_removed"] for a in b["analyses"]
                                       if a["visit_id"] in {r["visit_id"] for r in rows}), ZERO),
        "filter_options": filter_options(scoped), "errors": b["errors"],
        "freshness": ctx.freshness_view(),
    }


def paged(rows: list[dict], page: int, size: int, sort: Optional[str], desc: bool) -> dict:
    if sort:
        rows = sorted(rows, key=lambda r: (r.get(sort) is None, r.get(sort) if r.get(sort) is not None else 0), reverse=desc)
        if desc:  # keep None last
            rows = [r for r in rows if r.get(sort) is not None] + [r for r in rows if r.get(sort) is None]
    size = max(1, min(size, 500))
    return {"total": len(rows), "page": page, "size": size, "rows": rows[(page - 1) * size: page * size]}


def watch_reasons(r: dict, rules: dict) -> list[str]:
    reasons = []
    if r["fully_loaded"] < 0:
        reasons.append(f"Already loss-making (₹{r['fully_loaded']:,.0f})")
    if r["daily_gap"] is not None and r["daily_gap"] > 0:
        dz = r["days_to_zero"]
        if dz is not None and dz <= rules["watchlist_days_to_zero"]:
            reasons.append(f"Loses ₹{r['daily_gap']:,.0f}/day; margin gone in {dz} days")
    if not r["is_credit"] and r["deposit_coverage_pct"] is not None and r["deposit_coverage_pct"] < rules["deposit_coverage_alert_pct"]:
        reasons.append(f"Deposit coverage {r['deposit_coverage_pct']}% (< {rules['deposit_coverage_alert_pct']:.0f}%)")
    if "CREDIT_BILL_ABOVE_PREAUTH" in r["flags"]:
        reasons.append("Running bill above pre-auth approval")
    if r["cash_received"] >= Decimal(str(rules["cash_limit"]["warn_at"])):
        reasons.append(f"Cash received ₹{r['cash_received']:,.0f} (≥ ₹1.5 L) – confirm with the tax team")
    if "CREDIT_NO_CLAIM" in r["flags"]:
        reasons.append("Credit visit with no Insider claim")
    return reasons


def onbed(user: dict, f: dict) -> dict:
    b = run_batch("onbed", None, None, user)
    rows = apply_filters(b["rows"], user, f)
    rules = ctx.rules()
    watch = []
    for r in rows:
        rs = watch_reasons(r, rules)
        if rs:
            watch.append({**r, "reasons": rs})
    days = Counter()
    for r in rows:
        n = (ctx.today() - r["admitted"]).days if r["admitted"] else None
        days["0–3" if n is not None and n <= 3 else "4–7" if n is not None and n <= 7 else "8–14" if n is not None and n <= 14
             else "15–30" if n is not None and n <= 30 else "31–60"] += 1
    stale = [s for s in b["stale"] if not user.get("centres") or s["centre"] in user["centres"]]
    return {"kpis": summarise(rows), "rows": rows, "watchlist": watch, "stale": stale,
            "days_buckets": [{"bucket": k, "count": days.get(k, 0)} for k in ("0–3", "4–7", "8–14", "15–30", "31–60")],
            "by_centre": group_by(rows, "centre"),
            "losing_each_day": sum(1 for r in rows if r["daily_gap"] is not None and r["daily_gap"] > 0),
            "filter_options": filter_options(apply_filters(b["rows"], user, {})),
            "note": "Interim P&Ls to date. Visits admitted more than 60 days ago are listed separately (Check_Stale) "
                    "and excluded from the on-bed P&L.", "freshness": ctx.freshness_view()}


def referrals(date_from, date_to, user, f) -> dict:
    check_range(date_from, date_to)
    b = run_batch("discharged", date_from, date_to, user)
    ids = {r["visit_id"] for r in apply_filters(b["rows"], user, f)}
    lines, incentives, per_visit = [], [], []
    tot = {"actual_paid": ZERO, "approved_unpaid": ZERO, "pending_estimate": ZERO, "group_level": ZERO, "proposed": ZERO}
    for a in b["analyses"]:
        if a["visit_id"] not in ids:
            continue
        ref = a["referral"]
        tot["actual_paid"] += ref["case_paid"]
        tot["approved_unpaid"] += ref["approved_unpaid"]
        tot["pending_estimate"] += ref["pending_estimate"]["amount"] if ref["pending_estimate"]["applies"] else ZERO
        tot["group_level"] += ref["group_level_incentive_removed"]
        tot["proposed"] += ref["proposed_case"]
        if not ref["leads"] and not ref["recorded_paid"]:
            continue
        s = a["summary"]
        per_visit.append({"mr_no": s["mr_no"], "visit_id": a["visit_id"], "centre": s["centre"], "department": s["department"],
                          "case_type": s["case_type"], "revenue": a["revenue"]["total"], "status": ref["status"],
                          "actual_paid": ref["case_paid"], "approved_unpaid": ref["approved_unpaid"],
                          "proposed": ref["proposed_case"],
                          "pending_estimate": ref["pending_estimate"]["amount"] if ref["pending_estimate"]["applies"] else None,
                          "referral_pct": (ref["case_paid"] / a["revenue"]["total"] * 100).quantize(Decimal("0.1")) if a["revenue"]["total"] else None,
                          "fully_loaded": a["margins"]["fully_loaded"],
                          "anomalies": [x["code"] for x in ref["anomalies"]]})
        for ln in ref["lines"]:
            row = {"mr_no": s["mr_no"], "visit_id": a["visit_id"], "centre": s["centre"], **ln}
            (incentives if ln["treatment"] == "group_level_incentive" else lines).append(row)
    return {"totals": tot, "visits": per_visit, "lines": lines, "group_level_incentives": incentives,
            "note": "Actual paid, approved-but-unpaid, pending estimates and group-level target incentives are kept separate. "
                    "Only actual paid (case level) is deducted in the P&L."}


def collections(date_from, date_to, user, f) -> dict:
    check_range(date_from, date_to)
    b = run_batch("discharged", date_from, date_to, user)
    ids = {r["visit_id"] for r in apply_filters(b["rows"], user, f)}
    modes = defaultdict(lambda: ZERO)
    rows, ageing = [], defaultdict(lambda: {"count": 0, "amount": ZERO})
    tie_fail = 0
    for a in b["analyses"]:
        if a["visit_id"] not in ids:
            continue
        c = a["collections"]
        for m, v in c["by_mode"].items():
            modes[m] += v
        s = a["summary"]
        cr = a["credit"]
        if cr and cr["ageing_bucket"]:
            ageing[cr["ageing_bucket"]]["count"] += 1
            ageing[cr["ageing_bucket"]]["amount"] += cr["outstanding_ar"]
        tie_fail += not c["tie_out"]["ok"]
        rows.append({"mr_no": s["mr_no"], "visit_id": a["visit_id"], "centre": s["centre"], "sponsor": s["sponsor"],
                     "is_credit": s["is_credit"], "revenue": a["revenue"]["total"], "collected": c["total_received"],
                     "patient_received": c["patient_received"], "sponsor_received": c["sponsor_received"],
                     "due": c["still_due"], "collection_pct": c["collection_pct"],
                     "outstanding_ar": cr["outstanding_ar"] if cr else None, "ageing": cr["ageing_bucket"] if cr else None,
                     "tie_out_ok": c["tie_out"]["ok"], "tie_out_diff": c["tie_out"]["difference"],
                     "cash_less_total_cost": c["cash_less_total_cost"]})
    tot_rev = sum((r["revenue"] for r in rows), ZERO)
    tot_col = sum((r["collected"] for r in rows), ZERO)
    order = ["0–30", "31–60", "61–90", "91–180", "181–365", ">365"]
    return {"totals": {"revenue": tot_rev, "collected": tot_col, "due": sum((r["due"] for r in rows), ZERO),
                       "collection_pct": (tot_col / tot_rev * 100).quantize(Decimal("0.01")) if tot_rev else None,
                       "sponsor_received": sum((r["sponsor_received"] for r in rows), ZERO),
                       "patient_received": sum((r["patient_received"] for r in rows), ZERO),
                       "outstanding_ar": sum((r["outstanding_ar"] or ZERO for r in rows), ZERO),
                       "tie_out_failures": tie_fail},
            "by_mode": [{"mode": m, "amount": modes[m]} for m in ("Cash", "Card/EDC", "UPI", "NEFT", "Sponsor", "Other")],
            "ar_ageing": [{"bucket": k, **ageing[k]} for k in order],
            "by_centre": [{"group": g, "collected": sum((r["collected"] for r in rows if r["centre"] == g), ZERO),
                           "due": sum((r["due"] for r in rows if r["centre"] == g), ZERO)}
                          for g in sorted({r["centre"] for r in rows})],
            "rows": rows, "note": "Revenue is billed income; collected is cash actually received (landing.collections). "
                                  "Sponsor receipts exist in landing.collections only from Aug-2026."}


def credit(date_from, date_to, user, f) -> dict:
    check_range(date_from, date_to)
    b = run_batch("discharged", date_from, date_to, user)
    ids = {r["visit_id"] for r in apply_filters(b["rows"], user, f)}
    rows, warn = [], Counter()
    for a in b["analyses"]:
        if a["visit_id"] not in ids or not a["credit"]:
            continue
        c, s = a["credit"], a["summary"]
        cl = c["claim"] or {}
        for w in c["warnings"]:
            warn[w["code"]] += 1
        rows.append({"mr_no": s["mr_no"], "visit_id": a["visit_id"], "centre": s["centre"], "sponsor": s["sponsor"],
                     "case_type": s["case_type"], "net_billed": a["revenue"]["net_billed"],
                     "claim_amount": c["claim_amount"], "sponsor_received": c["sponsor_received"],
                     "deduction": c["deduction"], "outstanding_ar": c["outstanding_ar"],
                     "days": c["days_since_finalized"], "ageing": c["ageing_bucket"],
                     "claim_id": cl.get("claim_id"), "claim_state": cl.get("workflow_state") or "NO CLAIM",
                     "preauth_requested": cl.get("preauth_requested"), "preauth_approved": cl.get("preauth_approved"),
                     "final_approval": cl.get("final_approval"), "claim_approved": cl.get("claim_approved"),
                     "received": cl.get("received"), "tds": cl.get("tds"), "disallowance": cl.get("disallowance"),
                     "settlement_date": cl.get("settlement_date"),
                     "package": bool(a["package"]), "fully_loaded": a["margins"]["fully_loaded"],
                     "fully_loaded_pct": a["margins"]["fully_loaded_pct"],
                     "warnings": [w["code"] for w in c["warnings"]]})
    return {"rows": rows, "warning_counts": [{"code": k, "count": v} for k, v in warn.most_common()],
            "totals": {"visits": len(rows), "claim_amount": sum((r["claim_amount"] for r in rows), ZERO),
                       "received": sum((r["sponsor_received"] for r in rows), ZERO),
                       "deduction": sum((r["deduction"] for r in rows), ZERO),
                       "outstanding_ar": sum((r["outstanding_ar"] for r in rows), ZERO),
                       "no_claim": sum(1 for r in rows if r["claim_state"] == "NO CLAIM")}}


def flags(kind, date_from, date_to, user, f) -> dict:
    if kind == "onbed":
        b = run_batch("onbed", None, None, user)
    else:
        check_range(date_from, date_to)
        b = run_batch("discharged", date_from, date_to, user)
    ids = {r["visit_id"] for r in apply_filters(b["rows"], user, f)}
    out = []
    for a in b["analyses"]:
        if a["visit_id"] not in ids:
            continue
        s = a["summary"]
        for fl in a["flags"]:
            if f.get("severity") and fl["severity"] not in f["severity"]:
                continue
            if f.get("code") and fl["code"] not in f["code"]:
                continue
            out.append({"mr_no": s["mr_no"], "visit_id": a["visit_id"], "centre": s["centre"],
                        "department": s["department"], "classification": a["classification"], **fl})
    return {"flags": out, "by_code": [{"code": c, "count": n} for c, n in Counter(x["code"] for x in out).most_common()],
            "by_severity": [{"severity": s, "count": n} for s, n in Counter(x["severity"] for x in out).most_common()]}


def reconciliation(date_from, date_to, user) -> dict:
    """A6.4 batch tie-out: engine totals vs independent SQL totals, tolerance ₹1."""
    check_range(date_from, date_to)
    b = run_batch("discharged", date_from, date_to, user)
    src = ctx.source()
    tol = Decimal(str(ctx.rules()["tolerance_rupees"]))
    sql = src.sql_totals(b["visit_ids"], b["leg_ids"]) if hasattr(src, "sql_totals") else None
    an = b["analyses"]
    eng = {
        "visits": Decimal(len(an)),
        "net_billed": sum((a["revenue"]["net_billed"] for a in an), ZERO),
        "direct_cost": sum((a["direct"]["total"] for a in an), ZERO),
        "bed_day": sum((a["bed_day"]["total"] for a in an), ZERO),
        "referral_incl_group_level": sum((a["acquisition"]["referral"] + a["referral"]["group_level_incentive_removed"] for a in an), ZERO),
        "collected_bills_total_paid": sum((a["collections"]["tie_out"]["bills_total_paid"] for a in an), ZERO),
    }
    checks = []
    for k, v in eng.items():
        s = (sql or {}).get(k)
        diff = (v - s) if s is not None else None
        checks.append({"measure": k, "engine": v, "sql": s, "difference": diff,
                       "ok": diff is not None and abs(diff) <= tol, "tolerance": tol})
    per_visit = [{"visit_id": a["visit_id"], "mr_no": a["summary"]["mr_no"], "failed": [c["check"] for c in a["reconciliation"] if not c["ok"]]}
                 for a in an if a["validation_status"] != "VALIDATED"]
    return {"period": {"from": date_from, "to": date_to}, "checks": checks, "visits_requiring_review": per_visit,
            "errors": b["errors"], "all_ok": all(c["ok"] for c in checks) and not b["errors"],
            "note": "SQL totals are an independent aggregate over the same visit set (incl. merged cash legs). "
                    "Referral is compared before removing group-level incentives."}
