"""Unit tests for the financial calculation engine against the documented reference cases."""
from copy import deepcopy
from datetime import date
from decimal import Decimal as D

import pytest

from app.engine.case import analyse_visit
from app.engine.conversion import classify_candidate, review_status
from app.engine.models import (BillStatusRow, ChargeLine, ConversionLeg, CostRow, Receipt, ReferralLine,
                               SalesLine, VisitInputs)
from app.engine.rules import DEFAULT_RULES, merged_rules
from tests import fixtures as fx

RULES = merged_rules(None)


def codes(a):
    return {f["code"] for f in a["flags"]}


# ---------------- Reference case 1: WHB0010239 (primary closed-case validation) ----------------
class TestWHB0010239:
    a = analyse_visit(fx.whb0010239(), RULES)

    def test_revenue(self):
        assert self.a["revenue"]["total"] == D("398438")

    def test_direct_cost_components(self):
        d = self.a["direct"]
        assert d["pharmacy"] == D("18499.51") and d["radiology"] == D("32500")
        assert d["lab"] == D("6587.50") and d["blood"] == D("4000")
        assert d["total"] == D("61587.01")

    def test_acquisition(self):
        assert self.a["acquisition"]["referral"] == D("32000")
        assert self.a["acquisition"]["ambulance"] == D("5000")

    def test_bed_day(self):
        b = self.a["bed_day"]
        assert b["days"] == 6 and b["rate"] == D("14310.58")
        assert b["total"] == D("85863.48")
        assert b["components"]["doctor_department"] == D("13696.80")
        assert b["components_match_stored"] and b["days_x_rate_match"]

    def test_fully_loaded(self):
        m = self.a["margins"]
        assert m["fully_loaded"] == D("213987.51")
        assert m["fully_loaded_pct"] == D("53.71")  # documented 53.7%
        assert m["after_direct_pct"] == D("84.54")  # documented 84.5%
        assert self.a["result"] == "PROFIT" and self.a["classification"] == "FINAL"

    def test_max_discount_at_20pct(self):
        # documented: largest further discount at a 20% target = ₹1,67,875
        assert self.a["decision"]["max_further_discount"] == D("167874")
        assert self.a["decision"]["binding_constraint"] == "target margin"

    def test_referral_proposed_vs_approved_is_memo_not_cost(self):
        ref = self.a["referral"]
        assert ref["proposed_case"] == D("60048") and ref["case_paid"] == D("32000")
        assert not ref["pending_estimate"]["applies"]
        assert "REF_PROPOSED_APPROVED_GAP" in codes(self.a)

    def test_collections_separate_from_revenue(self):
        c = self.a["collections"]
        assert c["total_received"] == D("398438") and c["still_due"] == 0
        assert c["tie_out"]["ok"]
        assert c["cash_less_total_cost"] == D("398438") - (D("61587.01") + D("37000") + D("85863.48"))

    def test_reconciliation_passes(self):
        assert self.a["validation_status"] == "VALIDATED", self.a["reconciliation"]

    def test_prohibited_fields_ignored(self):
        inp = fx.whb0010239()
        inp.cost_rows[0].cost_ip = D("99999")  # must not change the P&L
        b = analyse_visit(inp, RULES)
        assert b["margins"]["fully_loaded"] == D("213987.51")
        # but the stored cost_total consistency check must now fail and be reported
        assert b["validation_status"] == "REQUIRES REVIEW"


# ---------------- Reference case 2: WHB0009463 (package, credit, anomalies, loss) ----------------
class TestWHB0009463:
    a = analyse_visit(fx.whb0009463(), RULES)

    def test_margins(self):
        m = self.a["margins"]
        assert self.a["revenue"]["total"] == D("217751")
        assert m["after_direct_pct"] == D("2.75")  # documented 2.8%
        assert m["after_acquisition"] == D("-12003")  # documented: loses ₹12,003 after referral
        assert m["fully_loaded_pct"] == D("-146.29")  # documented (146.3%)
        assert self.a["result"] == "LOSS"

    def test_package(self):
        p = self.a["package"]
        assert p["rate_card_value"] == D("475000") and p["package_amount"] == D("214000")
        assert p["consumable_pct_of_package"] == D("94.86")  # documented ~95%

    def test_flags(self):
        c = codes(self.a)
        for code in ("PACKAGE_ECONOMICS", "REF_NON_REFERRAL_ITEMS", "REF_LEAD_AFTER_DISCHARGE",
                     "COPAY_MISMATCH", "CREDIT_NO_CLAIM", "INTER_COMPANY", "DOCTOR_FEES_NOT_COSTED"):
            assert code in c, code
        assert "MISSING_CONSUMABLE_COST" not in c  # ₹0 Package Charges placeholder is not a flag

    def test_red(self):
        assert self.a["decision"]["rag"] == "RED"


# ---------------- Reference case 4: WHB0010722 (on-bed run-rate, cash limit, pending referral) ---------
class TestWHB0010722:
    a = analyse_visit(fx.whb0010722(), RULES)

    def test_interim(self):
        assert self.a["classification"] == "INTERIM"
        assert abs(self.a["margins"]["fully_loaded_pct"] - D("27.3")) <= D("0.05")  # documented 27.3% without estimate

    def test_daily_loss(self):
        r = self.a["run_rate"]
        assert r["daily_stay_billing"] == D("8150")
        assert r["daily_gap"] == D("11863.70")  # documented "about ₹12,000"
        assert "ONBED_DAILY_LOSS" in codes(self.a)

    def test_cash_limit(self):
        cl = self.a["collections"]["cash_limit"]
        assert cl["cash_received_episode"] == D("126220") and cl["headroom"] == D("73780")
        assert cl["level"] == "ok"

    def test_pending_referral_estimate_separate(self):
        p = self.a["estimates"]["pending_referral"]
        assert p["applies"] and p["amount"] == (D("0.20") * (D("369348") - D("60000"))).quantize(D("0.01"))
        assert self.a["acquisition"]["referral"] == 0  # never deducted from the actual P&L
        assert self.a["estimates"]["fully_loaded_incl_estimates"] < self.a["margins"]["fully_loaded"]
        assert self.a["decision"]["pending_referral_falls_with_discount"]

    def test_housekeeping(self):
        assert "BILLING_HOUSEKEEPING" in codes(self.a)


# ---------------- Reference case 3 shape: WHB0011252 (interim day 1, walk-in) ----------------
def test_interim_day_one_overhead():
    inp = fx.whb0010239()
    r = inp.cost_rows[0]
    r.bill_status, r.date_of_discharge = "Open", None
    for k, v in fx.bed_split(1, "14310.58", "2282.80").items():
        setattr(r, k, v)
    r.cost_total_referral_paid_amount = r.cost_amb_amount = D(0)
    inp.referrals = []
    a = analyse_visit(inp, RULES)
    assert a["classification"] == "INTERIM"
    assert a["bed_day"]["total"] == D("14310.58")  # a full day of overhead on day 1
    assert a["referral"]["pending_estimate"]["applies"] is False  # walk-in: no lead


# ---------------- Edge cases ----------------
def test_zero_revenue_no_division_error():
    inp = fx.whb0010239()
    r = inp.cost_rows[0]
    r.bill_amt = r.gross_amt = D(0)
    inp.receipts = []
    inp.status_rows[0].total_paid = D(0)
    a = analyse_visit(inp, RULES)
    assert a["margins"]["fully_loaded_pct"] is None
    assert a["decision"]["rag"] == "N/A"
    assert "ZERO_REVENUE" in codes(a)


def test_cancelled_bills_excluded_and_multiple_bills_summed():
    inp = fx.whb0010239()
    extra = deepcopy(inp.cost_rows[0])
    extra.bill_no, extra.primary_bill, extra.bill_type = "BN-2", False, "Bill Now"
    for f in ("cost_doctor_department", "cost_other_doctor", "cost_non_clinical_admin_salaries",
              "cost_other_indirect_expenses", "cost_rental", "cost_bed_day_total", "cost_lab", "cost_radiology",
              "cost_blood", "cost_total_referral_paid_amount", "cost_amb_amount", "cost_total"):
        setattr(extra, f, D(0))
    extra.bill_amt = extra.gross_amt = D("1000")
    extra.cost_pharma, extra.cost_total = D("500"), D("500")
    cancelled = deepcopy(extra)
    cancelled.bill_no, cancelled.bill_status, cancelled.bill_amt = "BN-3", "Cancelled", D("777777")
    ret = deepcopy(extra)
    ret.bill_no, ret.bill_amt, ret.gross_amt, ret.cost_pharma, ret.cost_pharma_return, ret.cost_total = \
        "RET-1", D("-200"), D("-200"), D(0), D("-120"), D("-120")
    inp.cost_rows += [extra, cancelled, ret]
    a = analyse_visit(inp, RULES)
    assert a["revenue"]["net_billed"] == D("398438") + D("1000") - D("200")
    assert a["direct"]["pharmacy_return"] == D("-120")  # signed source value, not double counted
    assert a["direct"]["total"] == D("61587.01") + D("500") - D("120")
    assert a["summary"]["bills"] == 3


def test_target_incentive_removed_from_case():
    inp = fx.whb0010239()
    inp.cost_rows[0].cost_total_referral_paid_amount = D("42000")
    inp.referrals.append(ReferralLine(lead="LEAD-2026-11-24-0001", workflow_state="Paid", referral_type="HVC",
                                      is_primary=False, approved=D("10000"),
                                      remarks="Achieved 20 cases - incentive"))
    a = analyse_visit(inp, RULES)
    assert a["acquisition"]["referral"] == D("32000")
    assert a["referral"]["group_level_incentive_removed"] == D("10000")
    assert "REF_TARGET_INCENTIVE" in codes(a)


def test_second_referrer_split_stays_in_case():
    inp = fx.whb0010239()
    inp.cost_rows[0].cost_total_referral_paid_amount = D("52500")
    inp.referrals.append(ReferralLine(lead="LEAD-2026-11-24-0001", workflow_state="Paid", is_primary=False,
                                      approved=D("20500"), management_remarks="No Ref Case"))
    a = analyse_visit(inp, RULES)
    assert a["acquisition"]["referral"] == D("52500")
    assert "REF_NO_REF_CASE_PAID" in codes(a)


def test_duplicate_receipts_counted_once():
    inp = fx.whb0010239()
    inp.receipts.append(deepcopy(inp.receipts[0]))
    a = analyse_visit(inp, RULES)
    assert a["collections"]["total_received"] == D("398438")
    assert "DUPLICATE_RECEIPTS" in codes(a)


def test_collection_tie_out_failure_is_reported():
    inp = fx.whb0010239()
    inp.receipts.pop()
    a = analyse_visit(inp, RULES)
    assert not a["collections"]["tie_out"]["ok"]
    assert "TIEOUT_COLLECTIONS" in codes(a)


def test_cash_limit_warning_and_breach():
    inp = fx.whb0010722()
    inp.receipts.append(Receipt(inp.visit_id, "R22", "BLB-3", date(2026, 12, 12), D("30000"), "Patient", None, "Cash"))
    a = analyse_visit(inp, RULES)
    assert a["collections"]["cash_limit"]["level"] == "warning"
    inp.related_op_cash = D("50000")
    a = analyse_visit(inp, RULES)
    assert a["collections"]["cash_limit"]["level"] == "breach"
    assert any(f["code"] == "CASH_LIMIT" and f["severity"] == "critical" for f in a["flags"])


def test_nizamabad_consumable_estimate_purchase_rate_then_40pct():
    inp = fx.whb0010239()
    inp.cost_rows[0].center_name = "Nizamabad"
    inp.charges = [ChargeLine(inp.visit_id, "BLB-1", "Inventory Item", qty=D(1), net=D("30000"), item_name="DES Stent 3.0"),
                   ChargeLine(inp.visit_id, "BLB-1", "Inventory Item", qty=D(2), net=D("5000"), item_name="Guide Wire")]
    inp.purchase_rates = {"des stent 3.0": D("9000")}
    a = analyse_visit(inp, RULES)
    c = a["estimates"]["consumables"]
    assert c["estimated_cost"] == D("9000") + D("2000")  # purchase rate, then 40% of billed
    assert a["direct"]["total"] == D("61587.01")  # estimate never enters recorded direct cost
    assert a["estimates"]["fully_loaded_incl_estimates"] == D("213987.51") - D("11000")
    assert "MISSING_CONSUMABLE_COST" in codes(a)


def test_begumpet_inventory_item_review_only():
    inp = fx.whb0010239()
    inp.charges = [ChargeLine(inp.visit_id, "BLB-1", "Inventory Item", qty=D(1), net=D("30000"))]
    a = analyse_visit(inp, RULES)
    assert a["estimates"]["consumables"]["estimated_cost"] == 0


def test_cash_to_credit_conversion_merge():
    credit = fx.whb0009463()
    leg_row = CostRow(visit_id="WHB-IP274700", bill_no="CASH-1", mr_no="WHB0009400", center_name="Begumpet",
                      bill_status="Closed", primary_bill=True, sponsor="CASH", bill_amt=D("20000"),
                      cost_pharma=D("3000"), cost_doctor_department=D("5000"), cost_bed_day_total=D("5000"),
                      bed_day_cost_los=D(1), bed_day_cost_rate_total=D("5000"), cost_total=D("8000"))
    leg_status = BillStatusRow(visit_id="WHB-IP274700", bill_no="CASH-1", bill_status="Closed", total_paid=D("15000"))
    credit.conversion_legs = [ConversionLeg("WHB0009400", "WHB-IP274700", "strong", "auto",
                                            {"mobile": True, "date": True, "gender": True, "age_diff": 0},
                                            [leg_row], [leg_status])]
    base = analyse_visit(fx.whb0009463(), RULES)
    a = analyse_visit(credit, RULES)
    assert a["revenue"]["pre_conversion"] == D("15000")  # cash actually paid, not the cash leg's bill
    assert a["revenue"]["total"] == base["revenue"]["total"] + D("15000")
    assert a["direct"]["total"] == base["direct"]["total"] + D("3000")
    assert a["bed_day"]["days"] == base["bed_day"]["days"] + 1
    # pending (probable, unconfirmed) legs are NOT merged
    credit.conversion_legs[0].review_status = "pending"
    assert analyse_visit(credit, RULES)["revenue"]["pre_conversion"] == 0


@pytest.mark.parametrize("args,expected", [
    ((True, True, True, 1.0), "strong"), ((True, True, None, 1.0), "probable"),
    ((True, True, True, None), "probable"), ((True, True, False, 0), None),
    ((True, True, True, 3), None), ((True, False, True, 0), None), ((False, True, True, 0), None)])
def test_conversion_classification(args, expected):
    assert classify_candidate(*args) == expected


def test_conversion_review_status():
    assert review_status("strong", None) == "auto"
    assert review_status("probable", None) == "pending"
    assert review_status("probable", "confirmed") == "confirmed"


def test_targets_configurable_with_centre_override():
    rules = merged_rules({"targets": {"centres": {"Begumpet": {"fully_loaded_margin_pct": 60}}}})
    a = analyse_visit(fx.whb0010239(), rules)
    assert a["decision"]["targets"]["margin_pct"] == 60 and a["decision"]["targets"]["source"] == "centre override"
    assert a["decision"]["rag"] == "RED" or a["decision"]["rag"] == "AMBER"
    assert DEFAULT_RULES["targets"]["group"]["fully_loaded_margin_pct"] == 20.0  # defaults untouched


def test_credit_ageing_and_preauth():
    from app.engine.credit import ageing_bucket
    assert [ageing_bucket(d) for d in (0, 30, 31, 61, 91, 181, 366)] == \
        ["0–30", "0–30", "31–60", "61–90", "91–180", "181–365", ">365"]
    inp = fx.whb0009463()
    from app.engine.models import Claim
    inp.claims = [Claim("CLM-1", workflow_state="Pre-Auth Approved", preauth_approved=D("200000"))]
    a = analyse_visit(inp, RULES, as_of=date(2026, 12, 15))  # finalized 18-Nov: 27 days, not yet aged
    assert "CREDIT_AR_AGED" not in codes(a)
    a = analyse_visit(inp, RULES, as_of=date(2026, 12, 23))  # 35 days
    c = codes(a)
    assert "CREDIT_BILL_ABOVE_PREAUTH" in c and "CREDIT_NO_CLAIM" not in c and "CREDIT_AR_AGED" in c
