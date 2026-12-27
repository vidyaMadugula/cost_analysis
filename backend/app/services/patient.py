"""Patient lookup -> one P&L per IP visit + OP memo + patient total (no double counting)."""
from __future__ import annotations

from decimal import Decimal

from ..data.base import DataSourceError
from ..engine.case import analyse_visit
from . import context as ctx

ZERO = Decimal(0)


class Forbidden(Exception):
    pass


def allowed(user: dict, centre) -> bool:
    return not user.get("centres") or (centre or "") in user["centres"]


def search(query: str, user: dict) -> list[dict]:
    hits = ctx.source().resolve(query)
    return [h for h in hits if allowed(user, h.get("centre"))]


def patient_view(mr_no: str, user: dict) -> dict:
    src = ctx.source()
    rules = ctx.rules()
    bundle = src.patient(mr_no, ctx.today(), ctx.store().conversion_decisions())
    visits = []
    hidden = 0
    for v in bundle.ip_visits:
        a = analyse_visit(v, rules, ctx.today())
        if not allowed(user, a["summary"]["centre"]):
            hidden += 1
            continue
        visits.append(a)
    op = [o for o in bundle.op_visits if allowed(user, o.centre)]
    if (bundle.ip_visits or bundle.op_visits) and not visits and not op:
        raise Forbidden("This patient's visits belong to centres outside your access.")
    visits.sort(key=lambda a: (a["summary"]["admitted"] or ctx.today()), reverse=True)

    # Patient total = Σ IP visits + OP memo. Each visit is computed independently; merged cash legs
    # are counted only inside their credit episode, never twice.
    ip_rev = sum((a["revenue"]["total"] for a in visits), ZERO)
    ip_cost = sum((a["direct"]["total"] + a["acquisition"]["total"] + a["bed_day"]["total"] for a in visits), ZERO)
    ip_coll = sum((a["collections"]["total_received"] for a in visits), ZERO)
    ip_due = sum((a["collections"]["still_due"] for a in visits), ZERO)
    op_rev = sum((o.net_billed for o in op), ZERO)
    op_cost = sum((o.direct + o.acquisition for o in op), ZERO)
    total = {
        "ip_visits": len(visits), "op_visits": len(op),
        "revenue": ip_rev + op_rev, "ip_revenue": ip_rev, "op_revenue": op_rev,
        "cost": ip_cost + op_cost, "margin": ip_rev + op_rev - ip_cost - op_cost,
        "ip_fully_loaded": ip_rev - ip_cost, "op_contribution": op_rev - op_cost,
        "collected": ip_coll + sum((o.collected for o in op), ZERO),
        "due": ip_due + sum((o.due for o in op), ZERO),
        "note": "OP contribution carries no bed-day overheads, so it is not comparable with IP fully loaded margin.",
    }
    return {"mr_no": bundle.mr_no, "visits": visits, "op_memo": op, "patient_total": total,
            "merged_into": bundle.merged_into, "unattributed_leads": bundle.unattributed_leads,
            "source_table": bundle.source_table, "notes": bundle.notes + (
                [f"{hidden} visit(s) at centres outside your access are hidden."] if hidden else []),
            "freshness": ctx.freshness_view()}


__all__ = ["patient_view", "search", "Forbidden", "DataSourceError"]
