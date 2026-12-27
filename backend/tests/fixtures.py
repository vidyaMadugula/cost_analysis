"""Engine test inputs built from the documented 15-Dec-2026 reference results.

Only the documented figures are asserted. Values the documents do not give (e.g. the four non-doctor
bed-day components) are split so that their total equals the documented total; tests do not assert
those individual splits.
"""
from datetime import date
from decimal import Decimal as D

from app.engine.models import (BillStatusRow, ChargeLine, Claim, CostRow, Receipt, ReferralLine,
                               SalesLine, VisitInputs)


def bed_split(days, rate, dept_doctor_per_day):
    total = (D(days) * D(rate)).quantize(D("0.01"))
    dd = (D(days) * D(dept_doctor_per_day)).quantize(D("0.01"))
    rest = total - dd
    od, adm, ind = (rest * D("0.15")).quantize(D("0.01")), (rest * D("0.30")).quantize(D("0.01")), (rest * D("0.35")).quantize(D("0.01"))
    rent = rest - od - adm - ind
    return dict(cost_doctor_department=dd, cost_other_doctor=od, cost_non_clinical_admin_salaries=adm,
                cost_other_indirect_expenses=ind, cost_rental=rent, cost_bed_day_total=total,
                bed_day_cost_los=D(days), bed_day_cost_rate_total=D(rate))


def whb0010239() -> VisitInputs:
    """Closed case: Begumpet Neurosurgery, cash, HVC referral, 6 days, fully paid."""
    bd = bed_split(6, "14310.58", "2282.80")
    direct = dict(cost_pharma=D("18499.51"), cost_pharma_return=D("0"), cost_lab=D("6587.50"),
                  cost_radiology=D("32500"), cost_blood=D("4000"))
    prim = CostRow(visit_id="WHB-IP275126", bill_no="BLB-1", mr_no="WHB0010239", center_name="Begumpet",
                   bill_status="Closed", bill_type="Bill Later", primary_bill=True, department="Neurosurgery",
                   case_type="HVC", admitting_doctor="Dr Reference", sponsor="CASH", visit_status="Discharged",
                   adm_reg_date=date(2026, 11, 25), date_of_discharge=date(2026, 12, 1),
                   gross_amt=D("398438"), bill_amt=D("398438"), pharma_billed=D("98198"),
                   cost_total_referral_paid_amount=D("32000"), cost_amb_amount=D("5000"),
                   cost_ip=D("0"), **direct, **bd)
    prim.cost_total = D("61587.01") + bd["cost_bed_day_total"] + prim.cost_ip
    status = [BillStatusRow(visit_id="WHB-IP275126", bill_no="BLB-1", bill_status="Closed", primary_bill=True,
                            sponsor="CASH", bill_amt=D("398438"), total_paid=D("398438"), total_due_amt=D("0"))]
    receipts = [Receipt("WHB-IP275126", "R1", "BLB-1", date(2026, 11, 25), D("150000"), "Patient", None, "Cash"),
                Receipt("WHB-IP275126", "R2", "BLB-1", date(2026, 12, 1), D("248438"), "Patient", None, "NEFT")]
    refs = [ReferralLine(lead="LEAD-2026-11-24-0001", workflow_state="Paid", referral_type="HVC",
                         is_primary=True, percentage=D("20"), proposed=D("60048"), approved=D("32000"),
                         net_pay=D("28800"), tds=D("3200"))]
    sales = [SalesLine("WHB-IP275126", "BLB-1", "Begumpet IP Pharmacy", "SWHPL", "Drugs", cost=D("18499.51"))]
    return VisitInputs(visit_id="WHB-IP275126", cost_rows=[prim], status_rows=status, receipts=receipts,
                       referrals=refs, sales=sales, as_of=date(2026, 12, 15))


def whb0009463() -> VisitInputs:
    """Credit Aarogyasri CVTS package, 8 days, claim not in Insider, SMA-issued consumables."""
    bd = bed_split(8, "38319.01", "26291.23")
    prim = CostRow(visit_id="WHB-IP274732", bill_no="BLB-2", mr_no="WHB0009463", center_name="Begumpet",
                   bill_status="Finalized", bill_type="Bill Later", primary_bill=True, department="CVTS",
                   case_type="Package", sponsor="AAROGYASRI", visit_status="Discharged",
                   adm_reg_date=date(2026, 11, 9), date_of_discharge=date(2026, 11, 17),
                   gross_amt=D("217751"), bill_amt=D("217751"), cost_pharma=D("203000"),
                   cost_lab=D("6754"), cost_radiology=D("2000"),
                   cost_total_referral_paid_amount=D("18000"), **bd)
    prim.cost_total = D("211754") + bd["cost_bed_day_total"]
    status = [BillStatusRow(visit_id="WHB-IP274732", bill_no="BLB-2", bill_status="Finalized", primary_bill=True,
                            sponsor="AAROGYASRI", bill_amt=D("217751"), total_sponsor_amt=D("214000"),
                            total_sponsor_due_amt=D("214000"), patient_amt=D("3751"), patient_paid_amt=D("3751"),
                            total_paid=D("3751"), total_due_amt=D("214000"), bill_finalized_date=date(2026, 11, 18))]
    receipts = [Receipt("WHB-IP274732", "R9", "BLB-2", date(2026, 11, 17), D("3751"), "Patient", None, "Cash")]
    refs = [ReferralLine(lead="LEAD-2026-11-20-0042", workflow_state="Paid", referral_type="Doctor Referral",
                         is_primary=True, approved=D("18000"), proposed=D("18000"),
                         remarks="MVR 5,000 + Copay 13,000")]
    charges = [ChargeLine("WHB-IP274732", "BLB-2", "Surgeon/Doctor", net=D("150000")),
               ChargeLine("WHB-IP274732", "BLB-2", "Consumables", net=D("325000")),
               ChargeLine("WHB-IP274732", "BLB-2", "Package Margin", net=D("-261000")),
               ChargeLine("WHB-IP274732", "BLB-2", "Package Charges", net=D("0"))]
    sales = [SalesLine("WHB-IP274732", "BLB-2", "SMA Cath Store", "SMA", "Cardiac Consumables", cost=D("140000")),
             SalesLine("WHB-IP274732", "BLB-2", "Begumpet IP Pharmacy", "SWHPL", "Drugs", cost=D("63000"))]
    return VisitInputs(visit_id="WHB-IP274732", cost_rows=[prim], status_rows=status, receipts=receipts,
                       referrals=refs, charges=charges, sales=sales, claims=[], as_of=date(2026, 12, 15))


def whb0010722() -> VisitInputs:
    """Interim, day 11, Vascular Surgery, cash, HVC lead pending, cash ₹1,26,220."""
    bd = bed_split(11, "20013.70", "7985.92")
    prim = CostRow(visit_id="WHB-IP275397", bill_no="BLB-3", mr_no="WHB0010722", center_name="Begumpet",
                   bill_status="Open", bill_type="Bill Later", primary_bill=True, department="Vascular Surgery",
                   case_type="HVC", sponsor="CASH", visit_status="Active", adm_reg_date=date(2026, 12, 4),
                   gross_amt=D("369348"), bill_amt=D("369348"), pharma_billed=D("60000"),
                   cost_pharma=D("40000"), cost_lab=D("6385"), cost_radiology=D("2000"), **bd)
    prim.cost_total = D("48385") + bd["cost_bed_day_total"]
    status = [BillStatusRow(visit_id="WHB-IP275397", bill_no="BLB-3", bill_status="Open", primary_bill=True,
                            sponsor="CASH", bill_amt=D("369348"), total_paid=D("126220"), total_due_amt=D("243128"))]
    receipts = [Receipt("WHB-IP275397", "R20", "BLB-3", date(2026, 12, 4), D("100000"), "Patient", None, "Cash"),
                Receipt("WHB-IP275397", "R21", "BLB-3", date(2026, 12, 10), D("26220"), "Patient", None, "Cash")]
    refs = [ReferralLine(lead="LEAD-2026-12-04-0100", workflow_state="Admitted", referral_type="HVC", has_line=False)]
    charges = [ChargeLine("WHB-IP275397", "BLB-3", "Bed Charge", net=D("44000")),
               ChargeLine("WHB-IP275397", "BLB-3", "Nurse Charge", net=D("22000")),
               ChargeLine("WHB-IP275397", "BLB-3", "Duty Doctor Charge", net=D("11000")),
               ChargeLine("WHB-IP275397", "BLB-3", "IP Doctor Visit", net=D("12650"))]
    return VisitInputs(visit_id="WHB-IP275397", cost_rows=[prim], status_rows=status, receipts=receipts,
                       referrals=refs, charges=charges, as_of=date(2026, 12, 15),
                       closed_op_bills_during_stay=[{"bill_no": "BOP-77", "visit_id": "WHB-OP1", "amount": D("820")}])
