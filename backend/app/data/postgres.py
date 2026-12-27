"""Read-only PostgreSQL data source for prodify_analytics (hospital HIMS analytics copy).

* Every session is opened with default_transaction_read_only=on and a statement timeout.
* Every value is a bound parameter; identifiers come only from the whitelists below and are quoted
  with psycopg.sql.Identifier.
* SELECT privilege is checked before each use of the core table and Insider (their grants drop on
  rebuild / hourly) and an actionable error naming the GRANT is raised.
* No name, phone, DOB, address, PAN, policy or member column is ever selected. The mobile number is
  used only inside the conversion-matching SQL and never returned.
* SQL follows Case_PnL_Prompts_v1.md A9.1–A9.10.
"""
from __future__ import annotations

import logging
import re
import time
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional

from ..engine.models import (D, BillStatusRow, ChargeLine, Claim, ConversionLeg, CostRow, Receipt,
                             ReferralLine, SalesLine, VisitInputs)
from .assemble import Assembler
from .base import AccessDenied, SchemaMismatch, Unavailable, clean_id

log = logging.getLogger("costing.pg")

CORE = "core.final_table_bill_level"
DEID = "deidentified.final_deidentified"
INSIDER = "staging.tab_cashless_claims"
GRANT = "GRANT SELECT ON {t} TO read_analytics_user;"

REQUIRED = {
    CORE: ["visit_id", "mr_no", "bill_no", "visit_type", "center_name", "bill_status", "bill_type", "primary_bill",
           "department_derived", "ward", "patient_case_type", "admitting_doctor", "pri_sponsor_derived",
           "cash_flow_type", "visit_status", "adm_reg_date", "date_of_discharge", "los_derived", "gross_amt",
           "discount_amt", "bill_amt", "package_cost", "copay_paid_amount", "cost_pharma", "cost_pharma_return",
           "cost_lab", "cost_radiology", "cost_blood", "cost_doctor_department", "cost_other_doctor",
           "cost_non_clinical_admin_salaries", "cost_other_indirect_expenses", "cost_rental",
           "cost_bed_day_total", "bed_day_cost_los", "bed_day_cost_rate_total", "bed_day_cost_department",
           "bed_day_cost_status", "cost_total_referral_paid_amount", "cost_amb_amount", "cost_ip", "cost_total"],
    "staging.bills": ["visit_id", "mr_no", "visit_type", "center_name", "bill_no", "bill_status", "bill_type",
                      "primary_bill", "ins_bill", "pri_sponsor_derived", "cash_flow_type", "adm_reg_date",
                      "date_of_discharge", "bill_finalized_date", "bill_closed_date", "gross_amt", "discount_amt",
                      "bill_amt", "total_sponsor_amt", "total_sponsor_paid_amt", "total_sponsor_due_amt",
                      "patient_amt", "patient_paid_amt", "patient_due_amt", "total_paid", "total_due_amt"],
    "staging.bill_charge": ["visit_id", "bill_no", "charge_head", "qty", "gross_amount", "discount_amt",
                            "net_amt_w_taxes"],
    "staging.sales_item": ["visit_id", "hospital_bill_no", "store_name", "firm_name", "item_category", "net_amt",
                           "cost_value_derived"],
    "staging.tab_leads": ["name", "workflow_state", "insta_visit_ip_number", "insta_mr_number", "amb_amount"],
    "staging.tab_referral_calculation": ["parent", "referral_type", "is_primary", "percentage",
                                         "proposed_referral_amount", "approved_referral_amount", "tds_amount",
                                         "net_pay_amount", "remarks", "vp_remarks", "management_remarks"],
    "landing.collections": ["visit_id", "receipt_no", "bill_no", "receipt_dt", "amount", "payment_type",
                            "payment_type_detailed", "payment_mode"],
    INSIDER: ["name", "workflow_state", "admitted_date", "patient_discharge_date", "patient_sponsor",
              "corporate_name", "primary_insurance_company", "preauth_requested_amount", "preauth_approved_amount",
              "final_approval_amount", "claim_approved_amount", "received_amount", "tds_amount",
              "disallowance_amount", "claim_deduction_amount", "claim_settlement_date", "rejection_category",
              "insta_visit_number", "insta_mr_number"],
    "etl.v_freshness": ["table_name", "updated_at", "run_id"],
}
# Columns the documents name but whose exact source name is not documented. The first candidate
# present in information_schema is used and shown on the Data Health page for confirmation.
OPTIONAL = {
    (CORE, "pharma_billed"): ["pharma"],
    (CORE, "pharma_return_billed"): ["pharma_return"],
    (CORE, "firm"): ["firm_name", "hospital_firm", "firm"],
    (CORE, "mobile"): ["mobile_number", "patient_mobile", "phone_no"],  # matching only – never returned
    (CORE, "gender"): ["gender", "patient_gender"],
    (CORE, "age"): ["age", "patient_age"],
    ("staging.bill_charge", "item_name"): ["item_name", "charge_name", "description"],
    ("staging.sales_item", "item_name"): ["item_name", "medicine_name"],
    ("staging.sales_item", "qty"): ["qty", "quantity"],
    ("staging.purchase_items_batch_wise", "item_name"): ["item_name", "medicine_name"],
    ("staging.purchase_items_batch_wise", "rate"): ["purchase_rate", "cost_price", "unit_rate", "rate"],
}
DEID_RENAMES = {"cost_pharma": "pharma_cost", "cost_pharma_return": "pharma_return_cost",
                "cost_total_referral_paid_amount": "total_referral_paid_amount", "cost_amb_amount": "amb_amount",
                "cost_ip": "ip_cost"}
CLEAN_VISIT_SQL = "upper(regexp_replace(coalesce({c},''),'[\\s-]','','g'))"


def norm_visit(v: str) -> str:
    return re.sub(r"[\s-]", "", (v or "").upper())


def parse_receipt_date(text) -> tuple[Optional[date], Optional[str]]:
    if text is None or isinstance(text, date):
        return text, None
    for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(str(text).strip(), fmt).date(), None
        except ValueError:
            continue
    return None, f"Unparseable receipt date '{text}'"


def parse_amount(text) -> tuple[Decimal, Optional[str]]:
    if text is None:
        return Decimal(0), "Missing amount"
    cleaned = re.sub(r"[^0-9.\-]", "", str(text))
    try:
        return Decimal(cleaned), None
    except Exception:  # noqa: BLE001
        return Decimal(0), f"Unparseable amount '{text}'"


class PostgresSource(Assembler):
    name = "postgres"
    is_demo = False

    def __init__(self, dsn: str, statement_timeout_ms: int = 60000, pool_size: int = 5):
        from psycopg_pool import ConnectionPool

        opts = f"-c default_transaction_read_only=on -c statement_timeout={statement_timeout_ms} -c TimeZone=Asia/Kolkata"
        self.pool = ConnectionPool(dsn, min_size=0, max_size=pool_size, kwargs={"options": opts},
                                   open=True, timeout=15)
        self._schema_cache: Optional[tuple[float, dict]] = None

    # ------------------------------------------------------------------ helpers
    def _q(self, query, params=None) -> list[dict]:
        from psycopg.rows import dict_row

        try:
            with self.pool.connection() as conn:
                with conn.cursor(row_factory=dict_row) as cur:
                    cur.execute(query, params or {})
                    return cur.fetchall()
        except Exception as e:  # noqa: BLE001
            import psycopg

            if isinstance(e, psycopg.errors.InsufficientPrivilege):
                raise AccessDenied("The database user lost SELECT access while querying.",
                                   "Ask the CFO/DBA to re-run the GRANT shown on the Data Health page.") from e
            if isinstance(e, psycopg.errors.QueryCanceled):
                raise Unavailable("The query took too long and was cancelled.",
                                  "Narrow the date range or filters and try again.") from e
            if isinstance(e, psycopg.errors.UndefinedColumn) or isinstance(e, psycopg.errors.UndefinedTable):
                raise SchemaMismatch(f"Source schema changed: {str(e).splitlines()[0]}",
                                     "Open Settings → Data Health and report the missing object to the data team.") from e
            log.error("database error: %s", type(e).__name__)
            raise Unavailable("The hospital analytics database could not be reached.",
                              "Check connectivity/VPN to prodify_analytics and retry.") from e

    def _privileges(self) -> dict:
        tables = [CORE, DEID, INSIDER, "staging.bills", "staging.bill_charge", "staging.sales_item",
                  "staging.purchase_items_batch_wise", "staging.tab_leads", "staging.tab_referral_calculation",
                  "landing.collections", "etl.v_freshness"]
        sel = ", ".join(f"has_table_privilege(%(t{i})s,'SELECT') AS p{i}" for i in range(len(tables)))
        try:
            row = self._q(f"SELECT {sel}", {f"t{i}": t for i, t in enumerate(tables)})[0]
        except Unavailable:
            raise
        except Exception:  # table missing makes has_table_privilege raise
            row = {}
            for i, t in enumerate(tables):
                try:
                    row[f"p{i}"] = self._q("SELECT has_table_privilege(%(t)s,'SELECT') AS ok", {"t": t})[0]["ok"]
                except Exception:  # noqa: BLE001
                    row[f"p{i}"] = None
        return {t: row.get(f"p{i}") for i, t in enumerate(tables)}

    def _require_visible(self, table: str, priv: Optional[dict] = None):
        priv = priv or self._privileges()
        if priv.get(table) is None:
            raise SchemaMismatch(f"Table {table} does not exist or is not visible.",
                                 "Report this to the data team.")
        if not priv.get(table):
            raise AccessDenied(f"SELECT permission on {table} is not available (grants drop when the table is rebuilt).",
                               f"Ask the CFO/DBA to run: {GRANT.format(t=table)}", {"grant": GRANT.format(t=table)})

    def _columns(self) -> dict:
        if self._schema_cache and time.time() - self._schema_cache[0] < 600:
            return self._schema_cache[1]
        rows = self._q("""SELECT table_schema||'.'||table_name AS t, column_name AS c, data_type
                          FROM information_schema.columns
                          WHERE table_schema IN ('core','staging','landing','etl','deidentified')""")
        cols = defaultdict(dict)
        for r in rows:
            cols[r["t"]][r["c"]] = r["data_type"]
        self._schema_cache = (time.time(), cols)
        return cols

    def _opt(self, table: str, key: str) -> Optional[str]:
        cols = self._columns().get(table, {})
        return next((c for c in OPTIONAL[(table, key)] if c in cols), None)

    # ------------------------------------------------------------------ status / schema
    def status(self) -> dict:
        out = {"source": "postgres", "database": "prodify_analytics", "checked_at": datetime.now().isoformat()}
        try:
            priv = self._privileges()
            out["access"] = {t: bool(v) for t, v in priv.items()}
            out["grants_needed"] = [GRANT.format(t=t) for t, v in priv.items() if v is False and t != DEID]
            fresh = self._q("SELECT table_name, updated_at, run_id FROM etl.v_freshness "
                            "WHERE table_name IN ('bills','collections')") if priv.get("etl.v_freshness") else []
            now = self._q("SELECT now() AT TIME ZONE 'Asia/Kolkata' AS ist")[0]["ist"]
            out["freshness"] = {r["table_name"]: {"updated_at": r["updated_at"], "run_id": r["run_id"]} for r in fresh}
            out["db_time_ist"] = now
            out["ok"] = True
        except Exception as e:  # noqa: BLE001
            out.update(ok=False, error=getattr(e, "message", "Database unreachable"),
                       action=getattr(e, "action", "Check connectivity."))
        return out

    def schema_report(self) -> dict:
        cols = self._columns()
        report = []
        for table, req in REQUIRED.items():
            have = cols.get(table, {})
            report.append({"table": table, "exists": bool(have), "missing": [c for c in req if c not in have],
                           "checked": len(req)})
        optional = []
        for (table, key), cands in OPTIONAL.items():
            found = next((c for c in cands if c in cols.get(table, {})), None)
            optional.append({"table": table, "field": key, "resolved_column": found, "candidates": cands,
                             "status": "found – please confirm" if found else "NOT FOUND – feature limited"})
        return {"required": report, "optional": optional}

    def freshness_token(self) -> str:
        try:
            rows = self._q("SELECT max(run_id::text) AS r, max(updated_at) AS u FROM etl.v_freshness "
                           "WHERE table_name IN ('bills','collections')")
            return f"{rows[0]['r']}|{rows[0]['u']}"
        except Exception:  # noqa: BLE001
            return f"t{int(time.time() // 900)}"

    # ------------------------------------------------------------------ search
    def resolve(self, query: str) -> list[dict]:
        q = clean_id(query)
        rows = self._q("""
            SELECT DISTINCT upper(trim(mr_no)) AS mr_no, visit_id, visit_type, center_name AS centre,
                   adm_reg_date, date_of_discharge
            FROM staging.bills
            WHERE upper(trim(mr_no)) = %(q)s
               OR upper(regexp_replace(coalesce(visit_id,''),'[\\s-]','','g')) = %(v)s
               OR upper(trim(bill_no)) = %(q)s
            ORDER BY adm_reg_date DESC NULLS LAST LIMIT 50""", {"q": q, "v": norm_visit(q)})
        return rows

    # ------------------------------------------------------------------ row mapping
    def _core_select(self, deid: bool):
        from psycopg import sql

        names = list(REQUIRED[CORE])
        parts = []
        for c in names:
            src = DEID_RENAMES.get(c, c) if deid else c
            if deid and c == "admitting_doctor":
                parts.append(sql.SQL("NULL::text AS admitting_doctor"))
                continue
            parts.append(sql.SQL("{} AS {}").format(sql.Identifier(src), sql.Identifier(c)))
        table = DEID if deid else CORE
        for key in ("pharma_billed", "pharma_return_billed", "firm"):
            col = self._opt(table, key) if not deid else self._opt_in(table, OPTIONAL[(CORE, key)])
            parts.append(sql.SQL("{} AS {}").format(sql.Identifier(col), sql.Identifier(key)) if col
                         else sql.SQL("NULL AS {}").format(sql.Identifier(key)))
        return sql.SQL(", ").join(parts)

    def _opt_in(self, table, cands):
        cols = self._columns().get(table, {})
        return next((c for c in cands if c in cols), None)

    @staticmethod
    def _cost_row(r: dict) -> CostRow:
        return CostRow(
            visit_id=r["visit_id"], bill_no=r["bill_no"], mr_no=(r["mr_no"] or "").strip().upper(),
            visit_type=r["visit_type"] or "", center_name=r["center_name"], firm_name=r.get("firm"),
            bill_status=r["bill_status"], bill_type=r["bill_type"], primary_bill=(r["primary_bill"] == "Yes"),
            department=r["department_derived"], ward=r["ward"], case_type=r["patient_case_type"],
            admitting_doctor=r["admitting_doctor"], sponsor=r["pri_sponsor_derived"],
            cash_flow_type=r["cash_flow_type"], visit_status=r["visit_status"], adm_reg_date=_d(r["adm_reg_date"]),
            date_of_discharge=_d(r["date_of_discharge"]), los_derived=D(r["los_derived"]),
            gross_amt=D(r["gross_amt"]), discount_amt=D(r["discount_amt"]), bill_amt=D(r["bill_amt"]),
            package_cost=D(r["package_cost"]), copay_paid_amount=D(r["copay_paid_amount"]),
            pharma_billed=D(r.get("pharma_billed")), pharma_return_billed=D(r.get("pharma_return_billed")),
            **{k: D(r[k]) for k in ("cost_pharma", "cost_pharma_return", "cost_lab", "cost_radiology", "cost_blood",
                                    "cost_doctor_department", "cost_other_doctor", "cost_non_clinical_admin_salaries",
                                    "cost_other_indirect_expenses", "cost_rental", "cost_bed_day_total",
                                    "bed_day_cost_los", "bed_day_cost_rate_total", "cost_total_referral_paid_amount",
                                    "cost_amb_amount", "cost_ip", "cost_total")},
            bed_day_cost_department=r["bed_day_cost_department"], bed_day_cost_status=r["bed_day_cost_status"])

    @staticmethod
    def _status_row(r: dict) -> BillStatusRow:
        return BillStatusRow(
            visit_id=r["visit_id"], bill_no=r["bill_no"], mr_no=(r["mr_no"] or "").strip().upper(),
            visit_type=r["visit_type"] or "", center_name=r["center_name"], bill_status=r["bill_status"],
            bill_type=r["bill_type"], primary_bill=(r["primary_bill"] == "Yes"), ins_bill=r["ins_bill"],
            sponsor=r["pri_sponsor_derived"], cash_flow_type=r["cash_flow_type"],
            adm_reg_date=_d(r["adm_reg_date"]), date_of_discharge=_d(r["date_of_discharge"]),
            bill_finalized_date=_d(r["bill_finalized_date"]), bill_closed_date=_d(r["bill_closed_date"]),
            **{k: D(r[k]) for k in ("gross_amt", "discount_amt", "bill_amt", "total_sponsor_amt",
                                    "total_sponsor_paid_amt", "total_sponsor_due_amt", "patient_amt",
                                    "patient_paid_amt", "patient_due_amt", "total_paid", "total_due_amt")})

    # ------------------------------------------------------------------ bulk fetchers (by visit ids)
    def _status_rows(self, where: str, params: dict) -> list[BillStatusRow]:
        rows = self._q(f"""SELECT {', '.join(REQUIRED['staging.bills'])} FROM staging.bills WHERE {where}
                           ORDER BY adm_reg_date, visit_id, bill_no""", params)
        return [self._status_row(r) for r in rows]

    def _core_rows(self, where, params: dict, deid=False) -> list[CostRow]:
        from psycopg import sql

        q = sql.SQL("SELECT {cols} FROM {t} WHERE ({w}) AND coalesce(bill_status,'') <> 'Cancelled' "
                    "ORDER BY adm_reg_date, visit_id, bill_no").format(
            cols=self._core_select(deid), t=sql.SQL(DEID if deid else CORE), w=sql.SQL(where))
        return [self._cost_row(r) for r in self._q(q, params)]

    def _charges(self, visit_ids: list[str]) -> dict[str, list[ChargeLine]]:
        if not visit_ids:
            return {}
        item = self._opt("staging.bill_charge", "item_name")
        item_sql = f", {item} AS item_name" if item else ", NULL::text AS item_name"
        group_item = f", {item}" if item else ""
        rows = self._q(f"""SELECT visit_id, bill_no, charge_head{item_sql}, count(*) AS lines, sum(qty) AS qty,
                                  round(sum(gross_amount),2) AS gross, round(sum(discount_amt),2) AS disc,
                                  round(sum(net_amt_w_taxes),2) AS net
                           FROM staging.bill_charge WHERE visit_id = ANY(%(v)s)
                           GROUP BY visit_id, bill_no, charge_head{group_item}""", {"v": visit_ids})
        out = defaultdict(list)
        for r in rows:
            out[r["visit_id"]].append(ChargeLine(r["visit_id"], r["bill_no"], r["charge_head"], int(r["lines"]),
                                                 D(r["qty"]), D(r["gross"]), D(r["disc"]), D(r["net"]), r["item_name"]))
        return out

    def _sales(self, visit_ids: list[str]) -> dict[str, list[SalesLine]]:
        item = self._opt("staging.sales_item", "item_name")
        qty = self._opt("staging.sales_item", "qty")
        rows = self._q(f"""SELECT visit_id, hospital_bill_no, store_name, firm_name, item_category,
                                  {item + ' AS item_name' if item else 'NULL::text AS item_name'},
                                  count(*) AS lines, round(sum(net_amt),2) AS net,
                                  round(sum(cost_value_derived),2) AS cost,
                                  {('sum(' + qty + ')') if qty else 'NULL'} AS qty
                           FROM staging.sales_item WHERE visit_id = ANY(%(v)s)
                           GROUP BY 1,2,3,4,5,6""", {"v": visit_ids})
        out = defaultdict(list)
        for r in rows:
            out[r["visit_id"]].append(SalesLine(r["visit_id"], r["hospital_bill_no"], r["store_name"], r["firm_name"],
                                                r["item_category"], int(r["lines"]), D(r["net"]), D(r["cost"]),
                                                D(r["qty"]), r["item_name"]))
        return out

    def _referrals(self, visit_ids: list[str], mr: Optional[str] = None) -> tuple[dict, list]:
        """A9.7. Phone fields (amb_paid_by, mobile_number) are never selected."""
        rows = self._q(f"""
            SELECT l.name AS lead, l.workflow_state, l.insta_visit_ip_number, l.insta_mr_number, l.amb_amount,
                   r.parent AS has_line, r.referral_type, r.is_primary, r.percentage, r.proposed_referral_amount,
                   r.approved_referral_amount, r.tds_amount, r.net_pay_amount, r.remarks, r.vp_remarks,
                   r.management_remarks
            FROM staging.tab_leads l LEFT JOIN staging.tab_referral_calculation r ON r.parent = l.name
            WHERE {CLEAN_VISIT_SQL.format(c='l.insta_visit_ip_number')} = ANY(%(v)s)
               {'OR upper(trim(l.insta_mr_number)) = %(mr)s' if mr else ''}""",
                       {"v": [norm_visit(v) for v in visit_ids], "mr": mr})
        by_norm = {norm_visit(v): v for v in visit_ids}
        out, unattributed = defaultdict(list), []
        for r in rows:
            line = ReferralLine(
                lead=r["lead"], workflow_state=r["workflow_state"], ip_number=r["insta_visit_ip_number"],
                lead_amb_amount=D(r["amb_amount"]), referral_type=r["referral_type"],
                is_primary=_bool(r["is_primary"]), percentage=D(r["percentage"]) if r["percentage"] is not None else None,
                proposed=D(r["proposed_referral_amount"]), approved=D(r["approved_referral_amount"]),
                tds=D(r["tds_amount"]), net_pay=D(r["net_pay_amount"]), remarks=r["remarks"],
                vp_remarks=r["vp_remarks"], management_remarks=r["management_remarks"], has_line=r["has_line"] is not None)
            v = by_norm.get(norm_visit(r["insta_visit_ip_number"] or ""))
            if v:
                out[v].append(line)
            elif len(visit_ids) == 1:
                out[visit_ids[0]].append(line)
            else:
                unattributed.append({"lead": line.lead, "workflow_state": line.workflow_state,
                                     "approved": line.approved, "ip_number": line.ip_number})
        return out, unattributed

    def _receipts(self, visit_ids: list[str]) -> dict[str, list[Receipt]]:
        rows = self._q("""SELECT visit_id, receipt_no, bill_no, receipt_dt, amount, payment_type,
                                 payment_type_detailed, payment_mode
                          FROM landing.collections WHERE visit_id = ANY(%(v)s)""", {"v": visit_ids})
        out = defaultdict(list)
        for r in rows:
            d, e1 = parse_receipt_date(r["receipt_dt"])
            amt, e2 = parse_amount(r["amount"])
            out[r["visit_id"]].append(Receipt(r["visit_id"], r["receipt_no"], r["bill_no"], d, amt, r["payment_type"],
                                              r["payment_type_detailed"], r["payment_mode"], e1 or e2))
        return out

    def _claims_raw(self, visit_ids: list[str], mr: Optional[str] = None) -> dict:
        rows = self._q(f"""
            SELECT name AS claim_id, workflow_state, admitted_date, patient_discharge_date, patient_sponsor,
                   corporate_name, primary_insurance_company, preauth_requested_amount, preauth_approved_amount,
                   final_approval_amount, claim_approved_amount, received_amount, tds_amount, disallowance_amount,
                   claim_deduction_amount, claim_settlement_date, rejection_category, insta_visit_number
            FROM {INSIDER}
            WHERE {CLEAN_VISIT_SQL.format(c='insta_visit_number')} = ANY(%(v)s)
               {'OR upper(trim(insta_mr_number)) = %(mr)s' if mr else ''}""",
                       {"v": [norm_visit(v) for v in visit_ids], "mr": mr})
        by_norm = {norm_visit(v): v for v in visit_ids}
        out = defaultdict(list)
        for r in rows:
            v = by_norm.get(norm_visit(r["insta_visit_number"] or "")) or (visit_ids[0] if len(visit_ids) == 1 else None)
            if not v:
                continue
            out[v].append(Claim(r["claim_id"], r["workflow_state"], _d(r["admitted_date"]), _d(r["patient_discharge_date"]),
                                r["patient_sponsor"], r["corporate_name"], r["primary_insurance_company"],
                                D(r["preauth_requested_amount"]), D(r["preauth_approved_amount"]),
                                D(r["final_approval_amount"]), D(r["claim_approved_amount"]), D(r["received_amount"]),
                                D(r["tds_amount"]), D(r["disallowance_amount"]), D(r["claim_deduction_amount"]),
                                _d(r["claim_settlement_date"]), r["rejection_category"]))
        return out

    def _purchase_rates(self, item_names: list[str]) -> dict:
        item = self._opt("staging.purchase_items_batch_wise", "item_name")
        rate = self._opt("staging.purchase_items_batch_wise", "rate")
        if not (item and rate and item_names):
            return {}
        rows = self._q(f"""SELECT lower(regexp_replace(trim({item}),'\\s+',' ','g')) AS k, avg({rate}) AS rate
                           FROM staging.purchase_items_batch_wise
                           WHERE lower(regexp_replace(trim({item}),'\\s+',' ','g')) = ANY(%(n)s) AND {rate} > 0
                           GROUP BY 1""", {"n": [" ".join(n.lower().split()) for n in item_names]})
        return {r["k"]: D(r["rate"]) for r in rows}

    # ------------------------------------------------------------------ conversions
    def _conversion_pairs(self, credit_visit_ids=None, cash_mr=None, date_from=None, date_to=None) -> list[dict]:
        mobile, gender, age = (self._opt(CORE, k) for k in ("mobile", "gender", "age"))
        if not mobile:
            return []  # matching columns not verified – reported on the Data Health page
        g = (f"CASE WHEN x.{gender} IS NULL OR c.{gender} IS NULL THEN NULL ELSE upper(x.{gender}) = upper(c.{gender}) END"
             if gender else "NULL::boolean")
        a = f"(x.{age}::numeric - c.{age}::numeric)" if age else "NULL::numeric"
        cond, params = [], {}
        if credit_visit_ids:
            cond.append("c.visit_id = ANY(%(cv)s)"); params["cv"] = credit_visit_ids
        if cash_mr:
            cond.append("upper(trim(x.mr_no)) = %(mr)s"); params["mr"] = cash_mr
        if date_from:
            cond.append("c.adm_reg_date BETWEEN %(f)s AND %(t)s"); params.update(f=date_from, t=date_to)
        # The mobile number is compared inside SQL only; the SELECT list never contains it.
        return self._q(f"""
            SELECT DISTINCT x.visit_id AS cash_visit_id, upper(trim(x.mr_no)) AS cash_mr,
                   c.visit_id AS credit_visit_id, upper(trim(c.mr_no)) AS credit_mr, c.center_name AS credit_centre,
                   x.center_name AS cash_centre, {g} AS gender_match, {a} AS age_diff
            FROM {CORE} c JOIN {CORE} x
              ON right(regexp_replace(coalesce(x.{mobile}::text,''),'\\D','','g'),10)
                 = right(regexp_replace(coalesce(c.{mobile}::text,''),'\\D','','g'),10)
             AND length(right(regexp_replace(coalesce(c.{mobile}::text,''),'\\D','','g'),10)) = 10
             AND x.date_of_discharge = c.adm_reg_date
            WHERE c.visit_type = 'IP' AND c.primary_bill = 'Yes' AND upper(coalesce(c.pri_sponsor_derived,'CASH')) <> 'CASH'
              AND x.visit_type = 'IP' AND x.primary_bill = 'Yes' AND upper(coalesce(x.pri_sponsor_derived,'CASH')) = 'CASH'
              AND x.mr_no <> c.mr_no AND coalesce(x.bill_status,'') <> 'Cancelled'
              {'AND ' + ' AND '.join(cond) if cond else ''}""", params)

    def sql_totals(self, visit_ids: list[str], leg_ids: list[str]) -> dict:
        """Independent aggregate for the A6.4 batch tie-out (no engine code involved)."""
        if not visit_ids:
            return {}
        r = self._q(f"""
            SELECT count(DISTINCT visit_id) FILTER (WHERE visit_id = ANY(%(v)s)) AS visits,
                   sum(bill_amt) FILTER (WHERE visit_id = ANY(%(v)s)) AS net_billed,
                   sum(coalesce(cost_pharma,0)+coalesce(cost_pharma_return,0)+coalesce(cost_lab,0)
                       +coalesce(cost_radiology,0)+coalesce(cost_blood,0)) AS direct_cost,
                   sum(coalesce(cost_doctor_department,0)+coalesce(cost_other_doctor,0)
                       +coalesce(cost_non_clinical_admin_salaries,0)+coalesce(cost_other_indirect_expenses,0)
                       +coalesce(cost_rental,0)) AS bed_day,
                   sum(coalesce(cost_total_referral_paid_amount,0)) AS referral_incl_group_level
            FROM {CORE} WHERE visit_id = ANY(%(a)s) AND coalesce(bill_status,'') <> 'Cancelled'""",
                    {"v": visit_ids, "a": list(set(visit_ids) | set(leg_ids))})[0]
        c = self._q("""SELECT sum(total_paid) AS t FROM staging.bills WHERE visit_id = ANY(%(v)s)
                       AND coalesce(bill_status,'') <> 'Cancelled'""", {"v": visit_ids})[0]
        return {**{k: D(v) for k, v in r.items()}, "collected_bills_total_paid": D(c["t"])}

    # ------------------------------------------------------------------ fetchers used by Assembler
    def _status_rows_mr(self, mr):
        return self._status_rows("upper(trim(mr_no)) = %(mr)s", {"mr": mr})

    def _status_rows_visits(self, ids):
        return self._status_rows("visit_id = ANY(%(v)s)", {"v": ids})

    def _core_rows_mr(self, mr):
        return self._core_rows("upper(trim(mr_no)) = %(mr)s", {"mr": mr})

    def _core_rows_visits(self, ids):
        return self._core_rows("visit_id = ANY(%(v)s)", {"v": ids})

    def _discharged_ids(self, date_from, date_to):
        return [r["visit_id"] for r in self._q(
            """SELECT DISTINCT visit_id FROM staging.bills WHERE visit_type = 'IP'
               AND date_of_discharge BETWEEN %(f)s AND %(t)s AND coalesce(bill_status,'') <> 'Cancelled'""",
            {"f": date_from, "t": date_to})]

    def _onbed_rows(self):
        rows = self._q("""SELECT visit_id, min(adm_reg_date) AS adm, max(center_name) AS centre,
                                 max(upper(trim(mr_no))) AS mr_no
                          FROM staging.bills WHERE visit_type = 'IP' AND primary_bill = 'Yes'
                          AND bill_status = 'Open' AND date_of_discharge IS NULL GROUP BY visit_id""")
        return [{**r, "adm": _d(r["adm"])} for r in rows]

    def _deidentified_rows(self, status):
        """A9.4: find the coded MR via a unique primary IP bill, then pull that MR's rows and map each
        back to exactly one staging.bills row by (visit type, admission date, status, gross amount)."""
        prim = next((r for r in status if r.visit_type == "IP" and r.primary_bill and r.bill_type == "Bill Later"), None)
        if not prim:
            raise AccessDenied("Core access is off and no IP primary bill exists to anchor the de-identified fallback.",
                               f"Ask the CFO to run: {GRANT.format(t=CORE)}")
        base = f"""SELECT DISTINCT mr_no FROM {DEID} WHERE center_name = %(c)s AND visit_type = 'IP'
                   AND adm_reg_date = %(d)s AND bill_type = 'Bill Later' AND primary_bill = 'Yes'"""
        hits = self._q(base + " AND gross_amt = %(g)s", {"c": prim.center_name, "d": prim.adm_reg_date, "g": prim.gross_amt})
        if len(hits) != 1:
            hits = self._q(base + " AND bill_status = 'Open'", {"c": prim.center_name, "d": prim.adm_reg_date})
        if len(hits) != 1:
            raise AccessDenied("The de-identified fallback could not match this patient uniquely – stopping.",
                               f"Ask the CFO to run: {GRANT.format(t=CORE)}")
        rows = self._core_rows("mr_no = %(h)s", {"h": hits[0]["mr_no"]}, deid=True)
        for r in rows:
            cand = [s for s in status if s.visit_type == r.visit_type and s.adm_reg_date == r.adm_reg_date
                    and s.bill_status == r.bill_status and abs(s.gross_amt - r.gross_amt) <= 1]
            if len(cand) != 1:
                raise AccessDenied("A de-identified row could not be matched to exactly one bill – stopping.",
                                   f"Ask the CFO to run: {GRANT.format(t=CORE)}")
            r.visit_id, r.bill_no, r.mr_no = cand[0].visit_id, cand[0].bill_no, cand[0].mr_no
        return rows


def _d(v):
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _bool(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "yes", "true", "y", "primary")
