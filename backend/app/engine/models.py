"""Input records for the financial calculation engine.

These mirror the columns documented in Case_PnL_Prompts_v1.md (A9.x SQL templates).
The engine never talks to a database: the data layer (app.data.*) maps source rows into
these dataclasses and the engine works only on them, so every calculation can be unit-tested.

All money is Decimal. Missing source values are 0 (the SQL templates use coalesce(x,0)).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Optional

ZERO = Decimal("0")


def D(value) -> Decimal:
    """Convert a source value (None, int, float, str, Decimal) to Decimal safely."""
    if value is None or value == "":
        return ZERO
    if isinstance(value, Decimal):
        return value
    if isinstance(value, float):
        return Decimal(repr(value))
    try:
        return Decimal(str(value).replace(",", "").strip())
    except Exception:  # noqa: BLE001 - an unparseable amount is treated as missing, never guessed
        return ZERO


@dataclass
class CostRow:
    """One bill row of core.final_table_bill_level (A9.3), cancelled bills already removed."""

    visit_id: str
    bill_no: str
    mr_no: str = ""
    visit_type: str = "IP"
    center_name: Optional[str] = None
    firm_name: Optional[str] = None  # optional column; verified against the schema before use
    bill_status: Optional[str] = None
    bill_type: Optional[str] = None
    primary_bill: bool = False
    department: Optional[str] = None
    ward: Optional[str] = None
    case_type: Optional[str] = None
    admitting_doctor: Optional[str] = None
    sponsor: Optional[str] = None
    cash_flow_type: Optional[str] = None
    visit_status: Optional[str] = None
    adm_reg_date: Optional[date] = None
    date_of_discharge: Optional[date] = None
    los_derived: Optional[Decimal] = None
    gross_amt: Decimal = ZERO
    discount_amt: Decimal = ZERO
    bill_amt: Decimal = ZERO
    package_cost: Decimal = ZERO
    copay_paid_amount: Decimal = ZERO
    pharma_billed: Decimal = ZERO          # core `pharma` (billed, not cost) – pending-referral basis
    pharma_return_billed: Decimal = ZERO   # core `pharma_return` (billed)
    cost_pharma: Decimal = ZERO
    cost_pharma_return: Decimal = ZERO
    cost_lab: Decimal = ZERO
    cost_radiology: Decimal = ZERO
    cost_blood: Decimal = ZERO
    cost_doctor_department: Decimal = ZERO
    cost_other_doctor: Decimal = ZERO
    cost_non_clinical_admin_salaries: Decimal = ZERO
    cost_other_indirect_expenses: Decimal = ZERO
    cost_rental: Decimal = ZERO
    cost_bed_day_total: Decimal = ZERO
    bed_day_cost_los: Decimal = ZERO
    bed_day_cost_rate_total: Decimal = ZERO
    bed_day_cost_department: Optional[str] = None
    bed_day_cost_status: Optional[str] = None
    cost_total_referral_paid_amount: Decimal = ZERO
    cost_amb_amount: Decimal = ZERO
    # The two columns below are read ONLY for the A6.3 consistency check. Never used in the P&L.
    cost_ip: Decimal = ZERO
    cost_total: Decimal = ZERO


@dataclass
class BillStatusRow:
    """One row of staging.bills (A9.2). Fresher than the cost table: used for AR, collections, tie-out."""

    visit_id: str
    bill_no: str
    mr_no: str = ""
    visit_type: str = "IP"
    center_name: Optional[str] = None
    bill_status: Optional[str] = None
    bill_type: Optional[str] = None
    primary_bill: bool = False
    ins_bill: Optional[str] = None
    sponsor: Optional[str] = None
    cash_flow_type: Optional[str] = None
    adm_reg_date: Optional[date] = None
    date_of_discharge: Optional[date] = None
    bill_finalized_date: Optional[date] = None
    bill_closed_date: Optional[date] = None
    gross_amt: Decimal = ZERO
    discount_amt: Decimal = ZERO
    bill_amt: Decimal = ZERO
    total_sponsor_amt: Decimal = ZERO
    total_sponsor_paid_amt: Decimal = ZERO
    total_sponsor_due_amt: Decimal = ZERO
    patient_amt: Decimal = ZERO
    patient_paid_amt: Decimal = ZERO
    patient_due_amt: Decimal = ZERO
    total_paid: Decimal = ZERO
    total_due_amt: Decimal = ZERO


@dataclass
class ChargeLine:
    """Aggregated staging.bill_charge lines (A9.5)."""

    visit_id: str
    bill_no: str
    charge_head: str
    lines: int = 1
    qty: Decimal = ZERO
    gross: Decimal = ZERO
    discount: Decimal = ZERO
    net: Decimal = ZERO
    item_name: Optional[str] = None  # optional column; only used if verified in the schema


@dataclass
class SalesLine:
    """Aggregated staging.sales_item issues (A9.6)."""

    visit_id: str
    hospital_bill_no: Optional[str]
    store_name: Optional[str]
    firm_name: Optional[str]
    item_category: Optional[str]
    lines: int = 1
    net: Decimal = ZERO
    cost: Decimal = ZERO
    qty: Decimal = ZERO
    item_name: Optional[str] = None


@dataclass
class ReferralLine:
    """staging.tab_leads LEFT JOIN staging.tab_referral_calculation (A9.7). No phone fields."""

    lead: str
    workflow_state: Optional[str] = None
    ip_number: Optional[str] = None
    lead_amb_amount: Decimal = ZERO
    referral_type: Optional[str] = None
    is_primary: Optional[bool] = None
    percentage: Optional[Decimal] = None
    proposed: Decimal = ZERO
    approved: Decimal = ZERO
    tds: Decimal = ZERO
    net_pay: Decimal = ZERO
    remarks: Optional[str] = None
    vp_remarks: Optional[str] = None
    management_remarks: Optional[str] = None
    has_line: bool = True  # False when the lead has no referral-calculation line yet


@dataclass
class Receipt:
    """landing.collections (A9.8). receipt_dt and amount are TEXT at source; parsed by the data layer."""

    visit_id: str
    receipt_no: str
    bill_no: Optional[str]
    receipt_date: Optional[date]
    amount: Decimal
    payment_type: Optional[str] = None
    payment_type_detailed: Optional[str] = None
    payment_mode: Optional[str] = None
    parse_error: Optional[str] = None


@dataclass
class Claim:
    """staging.tab_cashless_claims (A9.9)."""

    claim_id: str
    workflow_state: Optional[str] = None
    admitted_date: Optional[date] = None
    discharge_date: Optional[date] = None
    patient_sponsor: Optional[str] = None
    corporate_name: Optional[str] = None
    insurer: Optional[str] = None
    preauth_requested: Decimal = ZERO
    preauth_approved: Decimal = ZERO
    final_approval: Decimal = ZERO
    claim_approved: Decimal = ZERO
    received: Decimal = ZERO
    tds: Decimal = ZERO
    disallowance: Decimal = ZERO
    deduction: Decimal = ZERO
    settlement_date: Optional[date] = None
    rejection_category: Optional[str] = None


@dataclass
class ConversionLeg:
    """A cash visit matched to this credit episode under the agreed 15-Dec-2026 link rule."""

    cash_mr: str
    cash_visit_id: str
    confidence: str  # "strong" | "probable"
    review_status: str  # "auto" (strong) | "confirmed" | "pending" | "rejected"
    match_detail: dict = field(default_factory=dict)  # booleans only – never the mobile number
    cost_rows: list = field(default_factory=list)  # CostRow of the cash leg
    status_rows: list = field(default_factory=list)  # BillStatusRow of the cash leg

    @property
    def merged(self) -> bool:
        return self.review_status in ("auto", "confirmed")


@dataclass
class VisitInputs:
    """Everything the engine needs for ONE IP visit (the unit of analysis)."""

    visit_id: str
    cost_rows: list  # CostRow, cancelled already excluded
    status_rows: list = field(default_factory=list)  # BillStatusRow (staging.bills) incl. all statuses
    charges: list = field(default_factory=list)
    sales: list = field(default_factory=list)
    referrals: list = field(default_factory=list)
    receipts: list = field(default_factory=list)
    claims: list = field(default_factory=list)
    purchase_rates: dict = field(default_factory=dict)  # normalised item name -> purchase rate
    conversion_legs: list = field(default_factory=list)
    related_op_cash: Decimal = ZERO  # cash received on related OP visits (for s.269ST episode total)
    closed_op_bills_during_stay: list = field(default_factory=list)  # billing housekeeping evidence
    as_of: Optional[date] = None
    source_table: str = "core.final_table_bill_level"
