"""Missing consumable cost – documented gap 1 (context doc section 4, prompts A7.10).

Nizamabad cath-lab consumables are billed as "Inventory Item" lines in staging.bill_charge with no
cost in the final table. Estimate = purchase rate (staging.purchase_items_batch_wise) x qty where the
item matches, else 40% of the billed value. Estimates are ALWAYS labelled and kept out of the
recorded (actual) P&L; they only appear in the "incl. estimates" view.
"""
from __future__ import annotations

from decimal import Decimal

from .models import ZERO, ChargeLine, SalesLine


def norm(name: str | None) -> str:
    return " ".join((name or "").lower().split())


def analyse_consumables(centre: str | None, charges: list[ChargeLine], sales: list[SalesLine],
                        purchase_rates: dict, rules: dict) -> dict:
    cfg = rules["consumables"]
    heads = {h.lower() for h in cfg["charge_heads"]}
    estimate_centre = (centre or "") in cfg["estimate_centres"]
    fallback = Decimal(str(cfg["fallback_pct_of_billed"]))
    costed_items = {norm(s.item_name) for s in sales if s.item_name and s.cost and s.cost != 0}

    lines, est_total, uncosted_billed = [], ZERO, ZERO
    for c in charges:
        if (c.charge_head or "").lower() not in heads or c.net == 0:
            continue
        costed = bool(c.item_name) and norm(c.item_name) in costed_items
        if costed:
            continue
        uncosted_billed += c.net
        rate = purchase_rates.get(norm(c.item_name)) if c.item_name else None
        if not estimate_centre:
            method, est = "review only – centre issues consumables through pharmacy", ZERO
        elif rate is not None and c.qty:
            method, est = "purchase rate x qty", (Decimal(str(rate)) * c.qty).quantize(Decimal("0.01"))
        else:
            method = "40% of billed value" + ("" if c.item_name else " (item name not available)")
            est = (c.net * fallback).quantize(Decimal("0.01"))
        est_total += est
        lines.append({"bill_no": c.bill_no, "charge_head": c.charge_head, "item": c.item_name,
                      "qty": c.qty, "billed": c.net, "estimated_cost": est, "method": method,
                      "label": "ESTIMATE"})
    return {"estimate_applies": estimate_centre and est_total > 0, "estimated_cost": est_total,
            "uncosted_billed": uncosted_billed, "lines": lines}
