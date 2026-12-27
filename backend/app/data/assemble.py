"""Shared assembly of engine inputs from low-level fetchers.

Both the Postgres source and the demo source implement only the fetchers; visit identification,
OP memo, related-OP cash, billing housekeeping, conversion legs and batch visit sets are built here once.
"""
from __future__ import annotations

from abc import abstractmethod
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from ..engine.conversion import classify_candidate, review_status
from ..engine.models import ConversionLeg, VisitInputs
from .base import AccessDenied, DataSource, OpVisit, PatientBundle, clean_id

CORE = "core.final_table_bill_level"
DEID = "deidentified.final_deidentified"
INSIDER = "staging.tab_cashless_claims"
GRANT = "GRANT SELECT ON {t} TO read_analytics_user;"
ZERO = Decimal(0)


class Assembler(DataSource):
    related_op_window_days = 7
    stale_days = 60

    # ---- fetchers every source implements ----
    @abstractmethod
    def _privileges(self) -> dict: ...
    @abstractmethod
    def _status_rows_mr(self, mr: str) -> list: ...
    @abstractmethod
    def _status_rows_visits(self, ids: list[str]) -> list: ...
    @abstractmethod
    def _core_rows_mr(self, mr: str) -> list: ...
    @abstractmethod
    def _core_rows_visits(self, ids: list[str]) -> list: ...
    @abstractmethod
    def _deidentified_rows(self, status: list) -> list: ...
    @abstractmethod
    def _charges(self, ids: list[str]) -> dict: ...
    @abstractmethod
    def _sales(self, ids: list[str]) -> dict: ...
    @abstractmethod
    def _referrals(self, ids: list[str], mr: Optional[str] = None) -> tuple[dict, list]: ...
    @abstractmethod
    def _receipts(self, ids: list[str]) -> dict: ...
    @abstractmethod
    def _claims_raw(self, ids: list[str], mr: Optional[str] = None) -> dict: ...
    @abstractmethod
    def _purchase_rates(self, names: list[str]) -> dict: ...
    @abstractmethod
    def _conversion_pairs(self, credit_visit_ids=None, cash_mr=None, date_from=None, date_to=None) -> list[dict]: ...
    @abstractmethod
    def _discharged_ids(self, date_from: date, date_to: date) -> list[str]: ...
    @abstractmethod
    def _onbed_rows(self) -> list[dict]: ...

    # ---- shared logic ----
    def _require(self, table: str, priv: Optional[dict] = None):
        priv = priv if priv is not None else self._privileges()
        if not priv.get(table):
            raise AccessDenied(f"SELECT permission on {table} is not available (grants drop when the table is rebuilt).",
                               f"Ask the CFO/DBA to run: {GRANT.format(t=table)}", {"grant": GRANT.format(t=table)})

    def _claims(self, ids, mr=None):
        if not ids:
            return {}, None
        if not self._privileges().get(INSIDER):
            return {}, GRANT.format(t=INSIDER)
        return self._claims_raw(ids, mr), None

    @staticmethod
    def _age(p):
        return float(p["age_diff"]) if p.get("age_diff") is not None else None

    def _legs_for(self, credit_ids: list[str], decisions: dict) -> dict:
        legs, cash_ids = defaultdict(list), []
        for p in self._conversion_pairs(credit_visit_ids=credit_ids):
            conf = classify_candidate(True, True, p["gender_match"], self._age(p))
            if not conf:
                continue
            st = review_status(conf, decisions.get((p["cash_visit_id"], p["credit_visit_id"])))
            legs[p["credit_visit_id"]].append(ConversionLeg(
                p["cash_mr"], p["cash_visit_id"], conf, st,
                {"mobile": True, "date": True, "gender": p["gender_match"], "age_diff": self._age(p),
                 "cross_centre": p.get("cash_centre") != p.get("credit_centre")}))
            cash_ids.append(p["cash_visit_id"])
        if cash_ids:
            core, st_rows = defaultdict(list), defaultdict(list)
            for r in self._core_rows_visits(cash_ids):
                core[r.visit_id].append(r)
            for r in self._status_rows_visits(cash_ids):
                st_rows[r.visit_id].append(r)
            for ls in legs.values():
                for l in ls:
                    l.cost_rows, l.status_rows = core[l.cash_visit_id], st_rows[l.cash_visit_id]
        return legs

    def conversion_candidates(self, date_from: date, date_to: date) -> list[dict]:
        self._require(CORE)
        out = []
        for p in self._conversion_pairs(date_from=date_from, date_to=date_to):
            conf = classify_candidate(True, True, p["gender_match"], self._age(p))
            if conf:
                out.append({k: p.get(k) for k in ("cash_visit_id", "cash_mr", "credit_visit_id", "credit_mr",
                                                  "cash_centre", "credit_centre", "gender_match")}
                           | {"age_diff": self._age(p), "confidence": conf})
        return out

    def _assemble(self, ip_ids, core_rows, status_rows, as_of, decisions, mr, source_table,
                  related_op_cash=None, housekeeping=None):
        core_by, st_by = defaultdict(list), defaultdict(list)
        for r in core_rows:
            core_by[r.visit_id].append(r)
        for r in status_rows:
            st_by[r.visit_id].append(r)
        charges, sales = self._charges(ip_ids), self._sales(ip_ids)
        refs, unattributed = self._referrals(ip_ids, mr)
        receipts = self._receipts(ip_ids)
        credit_ids = [v for v in ip_ids
                      if any(r.primary_bill and (r.sponsor or "CASH").strip().upper() != "CASH" for r in core_by[v])]
        claims, insider_grant = self._claims(credit_ids, mr)
        legs = self._legs_for(credit_ids, decisions) if credit_ids and source_table == CORE else {}
        names = [c.item_name for cs in charges.values() for c in cs if c.item_name]
        rates = self._purchase_rates(names) if names else {}
        out = []
        for v in ip_ids:
            if not core_by[v]:
                continue
            out.append(VisitInputs(visit_id=v, cost_rows=core_by[v], status_rows=st_by[v], charges=charges.get(v, []),
                                   sales=sales.get(v, []), referrals=refs.get(v, []), receipts=receipts.get(v, []),
                                   claims=claims.get(v, []), purchase_rates=rates, conversion_legs=legs.get(v, []),
                                   related_op_cash=(related_op_cash or {}).get(v, ZERO),
                                   closed_op_bills_during_stay=(housekeeping or {}).get(v, []),
                                   as_of=as_of, source_table=source_table))
        missing_core = [v for v in ip_ids if not core_by[v]]
        return out, unattributed, insider_grant, missing_core

    def patient(self, mr_no: str, as_of: date, conversion_decisions: dict) -> PatientBundle:
        mr = clean_id(mr_no)
        priv = self._privileges()
        self._require("staging.bills", priv)
        status = self._status_rows_mr(mr)
        if not status:
            return PatientBundle(mr_no=mr, ip_visits=[], op_visits=[], notes=["No bills found for this MR number."])
        notes = []
        if priv.get(CORE):
            core, source = self._core_rows_mr(mr), CORE
        elif priv.get(DEID):
            core = self._deidentified_rows(status)
            source = DEID + " (single-patient fallback)"
            notes.append(f"Core cost table access is off – using the de-identified fallback (doctor names hidden, "
                         f"conversions not checked). Ask the CFO to run: {GRANT.format(t=CORE)}")
        else:
            raise AccessDenied("Neither the core cost table nor the de-identified fallback is readable.",
                               f"Ask the CFO/DBA to run: {GRANT.format(t=CORE)}")
        ip_ids = sorted({r.visit_id for r in status if r.visit_type == "IP"})
        op_ids = sorted({r.visit_id for r in status if r.visit_type != "IP"})
        op_receipts = self._receipts(op_ids) if op_ids else {}
        rel_cash, housekeeping = {}, defaultdict(list)
        w = timedelta(days=self.related_op_window_days)
        for v in ip_ids:
            vs = [r for r in status if r.visit_id == v]
            adm = min((r.adm_reg_date for r in vs if r.adm_reg_date), default=None)
            dis = max((r.date_of_discharge for r in vs if r.date_of_discharge), default=None) or as_of
            if not adm:
                continue
            cash = ZERO
            for o in op_ids:
                ob = [r for r in status if r.visit_id == o]
                od = min((r.adm_reg_date for r in ob if r.adm_reg_date), default=None)
                if od and adm - w <= od <= dis + w:
                    cash += sum((x.amount for x in op_receipts.get(o, []) if "cash" in (x.payment_mode or "").lower()), ZERO)
                for b in ob:
                    bd = b.bill_finalized_date
                    if od and od < adm and bd and adm <= bd <= dis and (b.bill_status or "").lower() != "cancelled":
                        housekeeping[v].append({"bill_no": b.bill_no, "visit_id": o, "amount": b.bill_amt})
            rel_cash[v] = cash
        visits, unattributed, insider_grant, missing = self._assemble(
            ip_ids, core, status, as_of, conversion_decisions, mr, source, rel_cash, housekeeping)
        if insider_grant:
            notes.append(f"Insider claim access is off – claim status unavailable. Ask the CFO to run: {insider_grant}")
        if missing:
            notes.append(f"IP visit(s) {', '.join(missing)} are in staging.bills but not yet in the cost table "
                         "(cost table built before the latest bills refresh).")
        op_visits = []
        for o in op_ids:
            rows = [r for r in core if r.visit_id == o]
            st = [r for r in status if r.visit_id == o and (r.bill_status or "").lower() != "cancelled"]
            rev = sum((r.bill_amt + r.copay_paid_amount for r in rows), ZERO)
            direct = sum((r.cost_pharma + r.cost_pharma_return + r.cost_lab + r.cost_radiology + r.cost_blood for r in rows), ZERO)
            acq = sum((r.cost_total_referral_paid_amount + r.cost_amb_amount for r in rows), ZERO)
            centre = (rows[0].center_name if rows else st[0].center_name if st else None)
            op_visits.append(OpVisit(o, centre, min((r.adm_reg_date for r in st if r.adm_reg_date), default=None),
                                     len(st), rev, direct, acq, rev - direct - acq,
                                     sum((x.amount for x in op_receipts.get(o, [])), ZERO),
                                     sum((r.total_due_amt for r in st), ZERO)))
        merged_into = []
        if priv.get(CORE):
            for p in self._conversion_pairs(cash_mr=mr):
                conf = classify_candidate(True, True, p["gender_match"], self._age(p))
                if conf:
                    merged_into.append({"cash_visit_id": p["cash_visit_id"], "credit_mr": p["credit_mr"],
                                        "credit_visit_id": p["credit_visit_id"], "confidence": conf,
                                        "review_status": review_status(conf, conversion_decisions.get(
                                            (p["cash_visit_id"], p["credit_visit_id"])))})
        return PatientBundle(mr, visits, op_visits, merged_into, unattributed, source, notes)

    def batch(self, kind, date_from, date_to, as_of, conversion_decisions):
        priv = self._privileges()
        self._require(CORE, priv)  # batch work never uses the de-identified view
        stale = []
        if kind == "discharged":
            ids = self._discharged_ids(date_from, date_to)
        else:
            rows = self._onbed_rows()
            cutoff = as_of - timedelta(days=self.stale_days)
            ids = [r["visit_id"] for r in rows if r["adm"] and r["adm"] >= cutoff]
            stale = [{"visit_id": r["visit_id"], "mr_no": r["mr_no"], "centre": r["centre"], "admitted": r["adm"],
                      "days": (as_of - r["adm"]).days if r["adm"] else None}
                     for r in rows if not r["adm"] or r["adm"] < cutoff]
        if not ids:
            return [], stale
        core = self._core_rows_visits(ids)
        status = self._status_rows_visits(ids)
        visits, _, _, _ = self._assemble(ids, core, status, as_of, conversion_decisions, None, CORE)
        merged_cash = {l.cash_visit_id for v in visits for l in v.conversion_legs if l.merged}
        return [v for v in visits if v.visit_id not in merged_cash], stale
