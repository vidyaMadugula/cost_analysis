"""DEMO data source – SYNTHETIC records for development, UI review and automated tests.

Nothing here is hospital data. The four documented reference cases (WHB0010239, WHB0009463,
WHB0011252, WHB0010722) are rebuilt so that the engine reproduces their documented 15-Dec-2026
figures; every other visit is randomly generated (fixed seed) to exercise the screens. The UI shows a
permanent DEMO banner whenever this source is active.

Switches for testing failure paths (environment variables):
  DEMO_NO_CORE_GRANT=1     core table SELECT lost  -> single-patient fallback, batch refused
  DEMO_NO_INSIDER_GRANT=1  Insider SELECT lost     -> claim status unavailable
  DEMO_REFRESH_FAILED=1    HIMS refresh stale (> 3 h)
"""
from __future__ import annotations

import os
import random
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional

from ..engine.models import (BillStatusRow, ChargeLine, Claim, CostRow, Receipt, ReferralLine, SalesLine)
from .assemble import CORE, DEID, INSIDER, Assembler
from .base import clean_id
from .postgres import OPTIONAL, REQUIRED, norm_visit

Q = Decimal("0.01")
CENTRES = {  # firm only where documented (Begumpet=SWHPL, Lalbungalow=SMA)
    "Begumpet": "SWHPL", "Lalbungalow": "SMA", "Nizamabad": None, "Kompally": None,
    "Hastinapuram": None, "Sangareddy": None,
}
CENTRE_WEIGHT = [30, 18, 16, 12, 12, 12]
DEPTS = {
    "Neurosurgery": (14310.58, 2282.80), "Vascular Surgery": (20013.70, 7985.92), "CVTS": (38319.01, 26291.23),
    "Cardiology": (13824.00, 4200.00), "General Medicine": (11200.00, 1800.00), "Orthopaedics": (12900.00, 2600.00),
    "Paediatrics": (12400.00, 2900.00), "Urology": (13100.00, 2500.00), "OBGYN": (11800.00, 2400.00),
    "Gastroenterology": (12600.00, 2300.00),
}
PAYERS = [("CASH", "Cash", 46), ("AAROGYASRI", "Govt", 18), ("STAR HEALTH INSURANCE", "Insurance", 14),
          ("ICICI LOMBARD GENERAL INSURANCE", "Insurance", 8), ("ESI", "Govt", 6), ("TATA STEEL LTD", "Corporate", 8)]
DOCTORS = ["Dr A. Rao", "Dr S. Reddy", "Dr K. Varma", "Dr P. Iyer", "Dr M. Khan", "Dr R. Naidu", "Dr L. Menon",
           "Dr V. Sharma", "Dr H. Gupta", "Dr N. Prasad"]


def d(x) -> Decimal:
    return Decimal(str(x)).quantize(Q)


class DemoSource(Assembler):
    name = "demo"
    is_demo = True

    def __init__(self, today: Optional[date] = None, seed: int = 42):
        self.today = today or date.today()
        self.rng = random.Random(seed)
        self.core: list[CostRow] = []
        self.status_rows: list[BillStatusRow] = []
        self.charges = defaultdict(list)
        self.sales = defaultdict(list)
        self.refs = defaultdict(list)
        self.receipts = defaultdict(list)
        self.claims = defaultdict(list)
        self.private = {}  # visit -> (mobile, gender, age): matching only, never returned
        self.rates = {"des stent 3.0x28": d(21500), "ptca balloon 2.5": d(6200), "guide wire bmw": d(2100)}
        self._seq = 0
        self._build_reference_cases()
        self._build_random()
        self._build_conversions()

    # ------------------------------------------------------------------ builders
    def _bill(self, visit_id, mr, centre, dept, sponsor, case_type, adm, dis, status, primary, bill_no, *, gross,
              discount=0, copay=0, pharma_billed=0, direct=(0, 0, 0, 0, 0), bed=None, referral=0, amb=0,
              doctor=None, visit_type="IP", paid=None, sponsor_paid=0, finalized=None, bill_type=None):
        gross, discount = d(gross), d(discount)
        net = gross - discount
        rate, dd_rate = DEPTS.get(dept, (12000, 2000))
        bd = dict(cost_doctor_department=d(0), cost_other_doctor=d(0), cost_non_clinical_admin_salaries=d(0),
                  cost_other_indirect_expenses=d(0), cost_rental=d(0), cost_bed_day_total=d(0),
                  bed_day_cost_los=d(0), bed_day_cost_rate_total=d(0))
        if bed is not None:
            days = Decimal(bed)
            total = (days * d(rate)).quantize(Q)
            dd = (days * d(dd_rate)).quantize(Q)
            rest = total - dd
            od, adm_s, ind = (rest * Decimal("0.14")).quantize(Q), (rest * Decimal("0.31")).quantize(Q), (rest * Decimal("0.37")).quantize(Q)
            bd = dict(cost_doctor_department=dd, cost_other_doctor=od, cost_non_clinical_admin_salaries=adm_s,
                      cost_other_indirect_expenses=ind, cost_rental=total - dd - od - adm_s - ind,
                      cost_bed_day_total=total, bed_day_cost_los=days, bed_day_cost_rate_total=d(rate))
        ph, lab, rad, blood, ret = (d(x) for x in direct)
        cost_ip = (bd["cost_other_indirect_expenses"] * Decimal("0.1")).quantize(Q)
        row = CostRow(visit_id=visit_id, bill_no=bill_no, mr_no=mr, visit_type=visit_type, center_name=centre,
                      firm_name=CENTRES.get(centre), bill_status=status,
                      bill_type=bill_type or ("Bill Later" if primary else "Bill Now"), primary_bill=primary,
                      department=dept, ward="General Ward" if visit_type == "IP" else None, case_type=case_type,
                      admitting_doctor=doctor, sponsor=sponsor, cash_flow_type="Cash" if sponsor == "CASH" else "Credit",
                      visit_status="Discharged" if dis else "Active", adm_reg_date=adm, date_of_discharge=dis,
                      los_derived=Decimal(bed or 0), gross_amt=gross, discount_amt=discount, bill_amt=net,
                      copay_paid_amount=d(copay), pharma_billed=d(pharma_billed), cost_pharma=ph,
                      cost_pharma_return=ret, cost_lab=lab, cost_radiology=rad, cost_blood=blood,
                      cost_total_referral_paid_amount=d(referral), cost_amb_amount=d(amb), cost_ip=cost_ip,
                      bed_day_cost_department=dept if bed is not None else None,
                      bed_day_cost_status="OK" if bed is not None else None, **bd)
        row.cost_total = ph + ret + lab + rad + blood + bd["cost_bed_day_total"] + cost_ip
        self.core.append(row)
        is_credit = sponsor != "CASH"
        sponsor_amt = (net * Decimal("0.96")).quantize(Q) if (is_credit and primary) else d(0)
        patient_amt = net - sponsor_amt
        paid_pat = patient_amt if paid is None else d(paid)
        sp_paid = d(sponsor_paid)
        st = BillStatusRow(visit_id=visit_id, bill_no=bill_no, mr_no=mr, visit_type=visit_type, center_name=centre,
                           bill_status=status, bill_type=row.bill_type, primary_bill=primary,
                           ins_bill="Yes" if is_credit else "No", sponsor=sponsor, cash_flow_type=row.cash_flow_type,
                           adm_reg_date=adm, date_of_discharge=dis, bill_finalized_date=finalized or (dis if status != "Open" else None),
                           bill_closed_date=dis if status == "Closed" else None, gross_amt=gross, discount_amt=discount,
                           bill_amt=net, total_sponsor_amt=sponsor_amt, total_sponsor_paid_amt=sp_paid,
                           total_sponsor_due_amt=max(d(0), sponsor_amt - sp_paid) if status != "Closed" else d(0),
                           patient_amt=patient_amt, patient_paid_amt=paid_pat,
                           patient_due_amt=max(d(0), patient_amt - paid_pat), total_paid=paid_pat + sp_paid,
                           total_due_amt=max(d(0), patient_amt - paid_pat) + (max(d(0), sponsor_amt - sp_paid) if status != "Closed" else d(0)))
        self.status_rows.append(st)
        return row, st

    def _receipt(self, visit_id, bill_no, when, amount, mode, ptype="Patient"):
        self._seq += 1
        self.receipts[visit_id].append(Receipt(visit_id, f"RCP{self._seq:06d}", bill_no, when, d(amount), ptype, None, mode))

    def _pay(self, st: BillStatusRow, adm: date, dis: Optional[date], modes=("Cash", "UPI", "Card")):
        remaining = st.patient_paid_amt
        n = 1 if remaining < 30000 else self.rng.randint(2, 3)
        for i in range(n):
            amt = remaining if i == n - 1 else (remaining / n).quantize(Decimal("1"))
            remaining -= amt
            when = adm + timedelta(days=i) if not dis else min(dis, adm + timedelta(days=i))
            if amt:
                mode = self.rng.choice(modes) if amt < 50000 else self.rng.choice(("UPI", "Card", "NEFT"))
                self._receipt(st.visit_id, st.bill_no, when, amt, mode)
        if st.total_sponsor_paid_amt:
            self._receipt(st.visit_id, st.bill_no, (dis or adm) + timedelta(days=25), st.total_sponsor_paid_amt,
                          "NEFT", "Sponsor Receipt")

    def _stay_charges(self, visit_id, bill_no, days, rev, ratio):
        stay = (Decimal(str(rev)) * Decimal(str(ratio))).quantize(Decimal("1"))
        parts = [("Bed Charge", 0.45), ("Nurse Charge", 0.25), ("Duty Doctor Charge", 0.12), ("IP Doctor Visit", 0.18)]
        for head, w in parts:
            self.charges[visit_id].append(ChargeLine(visit_id, bill_no, head, int(days), Decimal(days),
                                                     (stay * Decimal(str(w))).quantize(Q), d(0), (stay * Decimal(str(w))).quantize(Q)))

    # ------------------------------------------------------------------ reference cases (documented values)
    def _build_reference_cases(self):
        # 1. WHB0010239 – closed, Neurosurgery, cash, HVC, 6 days
        v, mr = "WHB-IP275126", "WHB0010239"
        adm, dis = date(2026, 11, 25), date(2026, 12, 1)
        _, st = self._bill(v, mr, "Begumpet", "Neurosurgery", "CASH", "HVC", adm, dis, "Closed", True, "BLB-2611-0412",
                           gross=398438, pharma_billed=98198, direct=(18499.51, 6587.50, 32500, 4000, 0), bed=6,
                           referral=32000, amb=5000, doctor="Dr A. Rao")
        self._receipt(v, st.bill_no, adm, 95000, "Cash")
        self._receipt(v, st.bill_no, date(2026, 11, 28), 103438, "UPI")
        self._receipt(v, st.bill_no, dis, 200000, "NEFT")
        self.refs[v].append(ReferralLine("LEAD-2026-11-24-0311", "Paid", v, d(0), "HVC", True, d(20), d(60048),
                                         d(32000), d(3200), d(28800), "20% of bill excl. pharmacy", "Approved at 32,000", None))
        self.sales[v].append(SalesLine(v, st.bill_no, "Begumpet IP Pharmacy", "SWHPL", "Drugs & Consumables", 38,
                                       d(98198), d(18499.51)))
        self._stay_charges(v, st.bill_no, 6, 398438, 0.18)
        self.charges[v] += [ChargeLine(v, st.bill_no, "Surgeon/Doctor", 1, d(1), d(85000), d(0), d(85000)),
                            ChargeLine(v, st.bill_no, "Anesthetist", 1, d(1), d(22000), d(0), d(22000)),
                            ChargeLine(v, st.bill_no, "Package Charges", 2, d(2), d(0), d(0), d(0))]
        # OP memo for the same MR (follow-up visit)
        self._bill("WHB-OP551201", mr, "Begumpet", "Neurosurgery", "CASH", "Walk-in", date(2026, 12, 12), None,
                   "Closed", True, "BOP-2612-1180", gross=1200, direct=(0, 350, 0, 0, 0), visit_type="OP",
                   bill_type="Bill Now", finalized=date(2026, 12, 12))
        self._receipt("WHB-OP551201", "BOP-2612-1180", date(2026, 12, 12), 1200, "UPI")
        self.private[v] = ("9000000001", "M", 54)

        # 2. WHB0009463 – CVTS Aarogyasri package, 8 days, claim unpaid, no Insider claim, SMA consumables
        v, mr = "WHB-IP274732", "WHB0009463"
        adm, dis = date(2026, 11, 9), date(2026, 11, 17)
        _, st = self._bill(v, mr, "Begumpet", "CVTS", "AAROGYASRI", "Package", adm, dis, "Finalized", True,
                           "BLB-2611-0102", gross=217751, direct=(203000, 6754, 2000, 0, 0), bed=8, referral=18000,
                           doctor="Dr K. Varma", paid=3751, finalized=date(2026, 11, 18))
        self._receipt(v, st.bill_no, dis, 3751, "Cash")
        self.refs[v].append(ReferralLine("LEAD-2026-11-20-0042", "Paid", v, d(0), "Doctor Referral", True, None,
                                         d(18000), d(18000), d(1800), d(16200), "MVR 5,000 + Copay 13,000", None, None))
        self.sales[v] += [SalesLine(v, st.bill_no, "SMA Cath Lab Store", "SMA", "Cardiac Consumables", 14, d(260000), d(140000)),
                          SalesLine(v, st.bill_no, "Begumpet IP Pharmacy", "SWHPL", "Drugs & Consumables", 51, d(98000), d(63000))]
        self.charges[v] += [ChargeLine(v, st.bill_no, "Surgeon/Doctor", 1, d(1), d(150000), d(0), d(150000)),
                            ChargeLine(v, st.bill_no, "Consumables", 65, d(65), d(325000), d(0), d(325000)),
                            ChargeLine(v, st.bill_no, "Package Margin", 1, d(1), d(-261000), d(0), d(-261000)),
                            ChargeLine(v, st.bill_no, "Registration & Other", 1, d(1), d(3751), d(0), d(3751))]
        self.private[v] = ("9000000002", "F", 61)

        # 3. WHB0011252 – interim, day 1, Neurosurgery, cash walk-in
        v, mr = "WHB-IP275665", "WHB0011252"
        adm = self.today
        _, st = self._bill(v, mr, "Begumpet", "Neurosurgery", "CASH", "Walk-in", adm, None, "Open", True,
                           "BLB-OPEN-5665", gross=161980.50, pharma_billed=30000, direct=(28952.92, 6000, 5000, 0, 0),
                           bed=1, doctor="Dr A. Rao", paid=100000)
        self._receipt(v, st.bill_no, adm, 100000, "Card")
        self._stay_charges(v, st.bill_no, 1, 161980.50, 0.12)
        self.private[v] = ("9000000003", "M", 38)

        # 4. WHB0010722 – interim, day 11, Vascular Surgery, cash HVC, lead pending, cash ₹1,26,220
        v, mr = "WHB-IP275397", "WHB0010722"
        adm = self.today - timedelta(days=11)
        _, st = self._bill(v, mr, "Begumpet", "Vascular Surgery", "CASH", "HVC", adm, None, "Open", True,
                           "BLB-OPEN-5397", gross=369348, pharma_billed=60000, direct=(40000, 6385, 2000, 0, 0),
                           bed=11, doctor="Dr S. Reddy", paid=126220)
        self._receipt(v, st.bill_no, adm, 100000, "Cash")
        self._receipt(v, st.bill_no, adm + timedelta(days=6), 26220, "Cash")
        self.refs[v].append(ReferralLine("LEAD-" + adm.isoformat() + "-0100", "Admitted", v, d(0), "HVC", None, None,
                                         d(0), d(0), d(0), d(0), None, None, None, has_line=False))
        for head, amt in (("Bed Charge", 44000), ("Nurse Charge", 22000), ("Duty Doctor Charge", 11000), ("IP Doctor Visit", 12650)):
            self.charges[v].append(ChargeLine(v, st.bill_no, head, 11, d(11), d(amt), d(0), d(amt)))
        # OP visit opened before admission, pharmacy bill of ₹820 posted to it during the stay
        self._bill("WHB-OP550950", mr, "Begumpet", "Vascular Surgery", "CASH", "Walk-in", adm - timedelta(days=3), None,
                   "Closed", True, "BOP-PH-0820", gross=820, direct=(510, 0, 0, 0, 0), visit_type="OP",
                   bill_type="Bill Now", finalized=adm + timedelta(days=4))
        self._receipt("WHB-OP550950", "BOP-PH-0820", adm + timedelta(days=4), 820, "UPI")
        self.private[v] = ("9000000004", "F", 67)

    # ------------------------------------------------------------------ synthetic population
    def _build_random(self):
        rng = self.rng
        start = date(2026, 9, 1)
        n_done = 620
        for i in range(n_done + 46 + 3):
            centre = rng.choices(list(CENTRES), CENTRE_WEIGHT)[0]
            dept = rng.choice(list(DEPTS)) if centre != "Nizamabad" else rng.choice(["Cardiology", "Cardiology", "General Medicine", "Orthopaedics", "Paediatrics", "Urology"])
            if dept == "CVTS" and centre != "Begumpet":
                dept = "Cardiology"
            sponsor, _, _ = rng.choices(PAYERS, [p[2] for p in PAYERS])[0]
            case_type = rng.choice(["HVC", "Doctor Referral", "Walk-in", "Walk-in", "Corp/Govt"] if sponsor == "CASH"
                                   else ["Package", "Corp/Govt", "Doctor Referral", "Walk-in"])
            los = max(1, int(rng.gammavariate(2.0, 1.8)))
            if i < n_done:
                dis = start + timedelta(days=rng.randint(0, (self.today - start).days - 1))
                adm = dis - timedelta(days=los)
                status = rng.choices(["Closed", "Finalized", "Open"], [70, 25, 5])[0]
            elif i < n_done + 46:  # on bed
                los = rng.randint(1, 20)
                adm, dis, status = self.today - timedelta(days=los), None, "Open"
            else:  # stale admissions (> 60 days, never discharged in HIMS)
                los = rng.randint(61, 120)
                adm, dis, status = self.today - timedelta(days=los), None, "Open"
            mr = f"WHB{20000 + i:07d}"
            v = f"WHB-IP{280000 + i}"
            rate = DEPTS[dept][0]
            price_factor = rng.uniform(0.75, 2.6) * (0.8 if sponsor in ("AAROGYASRI", "ESI") else 1.0)
            if centre == "Kompally":
                price_factor *= 0.85
            rev = round(rate * los * price_factor + rng.uniform(5000, 60000), 2)
            disc = round(rev * rng.choice([0, 0, 0, 0.03, 0.05, 0.1]), 2)
            net = rev - disc
            direct_share = rng.uniform(0.10, 0.34) + (0.12 if dept == "Cardiology" else 0)
            ph = round(net * direct_share * 0.62, 2)
            lab = round(net * direct_share * 0.18, 2)
            rad = round(net * direct_share * 0.16, 2)
            blood = round(net * direct_share * 0.04 * rng.choice([0, 1]), 2)
            ret = -round(ph * rng.choice([0, 0, 0.04]), 2)
            pharma_billed = round(ph * 1.45, 2)
            lead = case_type in ("HVC", "Doctor Referral", "Corp/Govt")
            ref_paid = 0
            ref_rate = rng.uniform(0.06, 0.16)
            pending = lead and (dis is None or (self.today - dis).days < 12) and rng.random() < 0.6
            if lead and not pending:
                ref_paid = round(net * ref_rate, -2)
            amb = rng.choice([0, 0, 0, 2500, 5000]) if lead else 0
            copay = round(net * 0.1, 0) if sponsor.endswith("INSURANCE") and rng.random() < 0.25 else 0
            is_credit = sponsor != "CASH"
            finalized = (dis + timedelta(days=rng.randint(0, 3))) if dis and status != "Open" else None
            sp_paid = 0
            if is_credit and dis and status != "Open":
                age_days = (self.today - dis).days
                if age_days > rng.randint(25, 90):
                    sp_paid = round(net * 0.96 * rng.uniform(0.85, 1.0), 2)
                    status = "Closed" if rng.random() < 0.7 else status
            doctor = rng.choice(DOCTORS)
            pat_part = net if not is_credit else net - round(net * 0.96, 2)
            paid = None if (dis and status != "Open") else round(pat_part * rng.uniform(0.2, 0.9), 0)
            row, st = self._bill(v, mr, centre, dept, sponsor, case_type, adm, dis, status, True, f"BL{300000 + i}",
                                 gross=rev, discount=disc, copay=copay, pharma_billed=pharma_billed,
                                 direct=(ph, lab, rad, blood, 0), bed=los, referral=ref_paid, amb=amb, doctor=doctor,
                                 paid=paid, sponsor_paid=sp_paid, finalized=finalized)
            if ret:
                _, rst = self._bill(v, mr, centre, dept, sponsor, case_type, adm, dis, "Closed", False, f"RT{300000 + i}",
                                    gross=round(ret * 1.45, 2), direct=(0, 0, 0, 0, ret), paid=round(ret * 1.45, 2))
                if rst.total_paid:  # refund paid out on the return bill
                    self._receipt(v, rst.bill_no, dis or adm, rst.total_paid, "Cash", "Refund")
                self.sales[v].append(SalesLine(v, f"RT{300000 + i}", f"{centre} IP Pharmacy", CENTRES[centre], "Returns", 2,
                                               d(round(ret * 1.45, 2)), d(ret)))
            if rng.random() < 0.15:  # extra Bill Now pharmacy bill
                extra = round(rng.uniform(500, 6000), 2)
                _, bst = self._bill(v, mr, centre, dept, sponsor, case_type, adm, dis, "Closed", False, f"BN{300000 + i}",
                                    gross=extra, direct=(round(extra * 0.68, 2), 0, 0, 0, 0))
                if bst.total_paid:
                    self._receipt(v, bst.bill_no, dis or adm, bst.total_paid, "UPI")
                self.sales[v].append(SalesLine(v, f"BN{300000 + i}", f"{centre} IP Pharmacy", CENTRES[centre],
                                               "Drugs & Consumables", 3, d(extra), d(round(extra * 0.68, 2))))
            if rng.random() < 0.02:  # cancelled bill – must be excluded everywhere
                self._bill(v, mr, centre, dept, sponsor, case_type, adm, dis, "Cancelled", False, f"CX{300000 + i}",
                           gross=12345, paid=0)
            issuing = CENTRES[centre]
            store = f"{centre} IP Pharmacy"
            if centre == "Begumpet" and rng.random() < 0.05:
                issuing, store = "SMA", "SMA Central Store"
            self.sales[v].append(SalesLine(v, st.bill_no, store, issuing, "Drugs & Consumables", 20, d(pharma_billed), d(ph)))
            self._stay_charges(v, st.bill_no, los, net, rng.uniform(0.10, 0.35))
            self.charges[v].append(ChargeLine(v, st.bill_no, "Surgeon/Doctor", 1, d(1), d(round(net * 0.12, 0)), d(0), d(round(net * 0.12, 0))))
            if centre == "Nizamabad" and dept == "Cardiology" and rng.random() < 0.55:
                items = [("DES Stent 3.0x28", 1, 42000), ("PTCA Balloon 2.5", 1, 14000), ("Guide Wire BMW", 2, 9000),
                         ("Contrast Omnipaque 350", 2, 5200)]
                for name, qty, amt in items[: rng.randint(1, 4)]:
                    self.charges[v].append(ChargeLine(v, st.bill_no, "Inventory Item", qty, d(qty), d(amt), d(0), d(amt), name))
            if case_type == "Package" and rng.random() < 0.6:
                rate_card = round(net * rng.uniform(1.2, 1.8), 0)
                self.charges[v] += [ChargeLine(v, st.bill_no, "Package Items (rate card)", 30, d(30), d(rate_card), d(0), d(rate_card)),
                                    ChargeLine(v, st.bill_no, "Package Margin", 1, d(1), d(net - rate_card), d(0), d(net - rate_card))]
            if centre == "Begumpet":
                self.charges[v].append(ChargeLine(v, st.bill_no, "Package Charges", 2, d(2), d(0), d(0), d(0)))
            self._pay(st, adm, dis)
            if lead:
                lead_date = adm - timedelta(days=rng.randint(0, 2))
                if rng.random() < 0.02 and dis:
                    lead_date = dis + timedelta(days=2)
                lname = f"LEAD-{lead_date.isoformat()}-{i:04d}"
                lstate = "Admitted" if dis is None else ("Discharged" if pending else "Paid")
                rtype = {"HVC": "HVC", "Doctor Referral": "Doctor Referral", "Corp/Govt": "Corp/Govt"}[case_type]
                if pending:
                    self.refs[v].append(ReferralLine(lname, lstate, v, d(amb), rtype, True, d(20), d(0), d(0), d(0), d(0),
                                                     None, None, None, has_line=rng.random() < 0.5))
                else:
                    proposed = round(net * 0.2, 0)
                    remarks = rng.choice([None, None, "As per agreement", "Copay 5,000 included", "Diwali offer 6 cases achieved"])
                    main = ref_paid
                    if remarks == "Diwali offer 6 cases achieved":
                        incentive = 5000.0
                        row.cost_total_referral_paid_amount = d(ref_paid + incentive)
                        self.refs[v].append(ReferralLine(lname, lstate, v, d(amb), rtype, False, None, d(incentive), d(incentive),
                                                         d(500), d(4500), remarks, "Target incentive", None))
                        remarks = None
                    if rng.random() < 0.1:
                        split = round(main * 0.5, -2)
                        self.refs[v].append(ReferralLine(lname, lstate, v, d(amb), rtype, False, d(0.5), d(split), d(split),
                                                         d(split * 0.1), d(split * 0.9), "Second referrer split", None,
                                                         rng.choice([None, "No Ref Case"])))
                        main -= split
                    self.refs[v].append(ReferralLine(lname, lstate, v, d(amb), rtype, True, d(20), d(proposed), d(main),
                                                     d(main * 0.1), d(main * 0.9), remarks, None, None))
            if is_credit and rng.random() < 0.88:
                pre_req = round(net * rng.uniform(0.7, 1.15), 0)
                pre_ok = round(pre_req * rng.uniform(0.8, 1.0), 0)
                settled = sp_paid > 0
                state = "Settled" if settled else rng.choice(["Pre-Auth Approved", "Submitted", "Awaiting Approval",
                                                               "Query Raised", "Rejected" if rng.random() < 0.05 else "Submitted"])
                self.claims[v].append(Claim(f"CLM-{v[-6:]}", state, adm, dis, sponsor, sponsor if "LTD" in sponsor else None,
                                            sponsor if "INSURANCE" in sponsor else None, d(pre_req), d(pre_ok),
                                            d(pre_ok if dis else 0), d(round(net * 0.96, 2) if settled else 0), d(sp_paid),
                                            d(round(sp_paid * 0.1, 2) if settled else 0),
                                            d(round(net * 0.96 - sp_paid, 2) if settled else 0), d(0),
                                            (dis + timedelta(days=40)) if settled else None,
                                            "Policy exclusion" if state == "Rejected" else None))
            self.private[v] = (f"98{rng.randint(10000000, 99999999)}", rng.choice("MF"), rng.randint(1, 88))

    def _build_conversions(self):
        """Two synthetic cash->credit conversions: one strong (auto-merged), one probable (needs review)."""
        for k, (gender_known, cross) in enumerate([(True, False), (False, True)]):
            cash_v, credit_v = f"WHB-IP29900{k}", f"WHB-IP29910{k}"
            cash_mr, credit_mr = f"WHB00299{k:02d}0", f"WHB00299{k:02d}1"
            cash_dis = self.today - timedelta(days=20 + k * 9)
            cash_adm = cash_dis - timedelta(days=2)
            centre = "Hastinapuram"
            _, st = self._bill(cash_v, cash_mr, centre, "General Medicine", "CASH", "Walk-in", cash_adm, cash_dis,
                               "Closed", True, f"BLC-99{k}0", gross=42000, direct=(9800, 2400, 1500, 0, 0), bed=2,
                               doctor="Dr N. Prasad", paid=38000)
            self._receipt(cash_v, st.bill_no, cash_adm, 38000, "Cash")
            cr_dis = cash_dis + timedelta(days=4)
            _, st2 = self._bill(credit_v, credit_mr, "Begumpet" if cross else centre, "General Medicine", "AAROGYASRI",
                                "Package", cash_dis, cr_dis, "Finalized", True, f"BLA-99{k}1", gross=96000,
                                direct=(21000, 5200, 3000, 0, 0), bed=4, doctor="Dr N. Prasad", paid=0,
                                finalized=cr_dis + timedelta(days=1))
            self.claims[credit_v].append(Claim(f"CLM-CONV-{k}", "Submitted", cash_dis, cr_dis, "AAROGYASRI", None, None,
                                               d(92000), d(92000), d(92000)))
            mob = f"97000000{k}{k}"
            self.private[cash_v] = (mob, "M", 45)
            self.private[credit_v] = (mob, "M" if gender_known else None, 46)

    # ------------------------------------------------------------------ fetchers
    def _flag(self, env):
        return os.getenv(env, "0") == "1"

    def _privileges(self):
        p = {t: True for t in REQUIRED}
        p[DEID] = True
        p["staging.purchase_items_batch_wise"] = True
        if self._flag("DEMO_NO_CORE_GRANT"):
            p[CORE] = False
        if self._flag("DEMO_NO_INSIDER_GRANT"):
            p[INSIDER] = False
        return p

    def status(self):
        now = datetime.now()
        lag = timedelta(hours=3, minutes=40) if self._flag("DEMO_REFRESH_FAILED") else timedelta(minutes=23)
        priv = self._privileges()
        return {"source": "demo", "database": "DEMO (synthetic)", "ok": True, "checked_at": now.isoformat(),
                "access": priv, "grants_needed": [f"GRANT SELECT ON {t} TO read_analytics_user;"
                                                  for t, v in priv.items() if v is False],
                "freshness": {"bills": {"updated_at": now - lag, "run_id": "demo-run"},
                              "collections": {"updated_at": now - lag - timedelta(minutes=2), "run_id": "demo-run"}},
                "db_time_ist": now}

    def schema_report(self):
        return {"required": [{"table": t, "exists": True, "missing": [], "checked": len(c)} for t, c in REQUIRED.items()],
                "optional": [{"table": t, "field": f, "resolved_column": c[0], "candidates": c,
                              "status": "demo – synthetic"} for (t, f), c in OPTIONAL.items()]}

    def freshness_token(self):
        return f"demo-{int(datetime.now().timestamp() // 900)}"

    def resolve(self, query):
        q = clean_id(query)
        nv = norm_visit(q)
        hits = {}
        for s in self.status_rows:
            if s.mr_no == q or norm_visit(s.visit_id) == nv or s.bill_no.upper() == q:
                hits[s.visit_id] = {"mr_no": s.mr_no, "visit_id": s.visit_id, "visit_type": s.visit_type,
                                    "centre": s.center_name, "adm_reg_date": s.adm_reg_date,
                                    "date_of_discharge": s.date_of_discharge}
        return sorted(hits.values(), key=lambda h: h["adm_reg_date"] or date.min, reverse=True)

    def _status_rows_mr(self, mr):
        return [s for s in self.status_rows if s.mr_no == mr]

    def _status_rows_visits(self, ids):
        ids = set(ids)
        return [s for s in self.status_rows if s.visit_id in ids]

    def _core_rows_mr(self, mr):
        return [r for r in self.core if r.mr_no == mr and (r.bill_status or "") != "Cancelled"]

    def _core_rows_visits(self, ids):
        ids = set(ids)
        return [r for r in self.core if r.visit_id in ids and (r.bill_status or "") != "Cancelled"]

    def _deidentified_rows(self, status):
        mr = status[0].mr_no
        rows = []
        for r in self._core_rows_mr(mr):
            c = CostRow(**{**r.__dict__, "admitting_doctor": None})
            rows.append(c)
        return rows

    def _by(self, store, ids):
        return {v: list(store.get(v, [])) for v in ids}

    def _charges(self, ids):
        return self._by(self.charges, ids)

    def _sales(self, ids):
        return self._by(self.sales, ids)

    def _referrals(self, ids, mr=None):
        return self._by(self.refs, ids), []

    def _receipts(self, ids):
        return self._by(self.receipts, ids)

    def _claims_raw(self, ids, mr=None):
        return self._by(self.claims, ids)

    def _purchase_rates(self, names):
        return dict(self.rates)

    def _conversion_pairs(self, credit_visit_ids=None, cash_mr=None, date_from=None, date_to=None):
        prim = {r.visit_id: r for r in self.core if r.primary_bill and r.visit_type == "IP" and r.bill_status != "Cancelled"}
        credit = [r for r in prim.values() if (r.sponsor or "CASH") != "CASH"]
        cash = [r for r in prim.values() if (r.sponsor or "CASH") == "CASH" and r.date_of_discharge]
        if credit_visit_ids is not None:
            ids = set(credit_visit_ids)
            credit = [c for c in credit if c.visit_id in ids]
        if cash_mr:
            cash = [x for x in cash if x.mr_no == cash_mr]
        if date_from:
            credit = [c for c in credit if c.adm_reg_date and date_from <= c.adm_reg_date <= date_to]
        by_key = defaultdict(list)
        for x in cash:
            by_key[(self.private.get(x.visit_id, ("",))[0], x.date_of_discharge)].append(x)
        out = []
        for c in credit:
            mob, g, age = self.private.get(c.visit_id, ("", None, None))
            if len(mob) != 10:
                continue
            for x in by_key.get((mob, c.adm_reg_date), []):
                if x.mr_no == c.mr_no:
                    continue
                _, xg, xage = self.private[x.visit_id]
                out.append({"cash_visit_id": x.visit_id, "cash_mr": x.mr_no, "credit_visit_id": c.visit_id,
                            "credit_mr": c.mr_no, "cash_centre": x.center_name, "credit_centre": c.center_name,
                            "gender_match": None if (g is None or xg is None) else g == xg,
                            "age_diff": (xage - age) if (xage is not None and age is not None) else None})
        return out

    def sql_totals(self, visit_ids, leg_ids):
        v, a = set(visit_ids), set(visit_ids) | set(leg_ids)
        rows = [r for r in self.core if r.visit_id in a and r.bill_status != "Cancelled"]
        own = [r for r in rows if r.visit_id in v]
        z = Decimal(0)
        return {"visits": Decimal(len({r.visit_id for r in own})), "net_billed": sum((r.bill_amt for r in own), z),
                "direct_cost": sum((r.cost_pharma + r.cost_pharma_return + r.cost_lab + r.cost_radiology + r.cost_blood for r in rows), z),
                "bed_day": sum((r.cost_doctor_department + r.cost_other_doctor + r.cost_non_clinical_admin_salaries
                                + r.cost_other_indirect_expenses + r.cost_rental for r in rows), z),
                "referral_incl_group_level": sum((r.cost_total_referral_paid_amount for r in rows), z),
                "collected_bills_total_paid": sum((s.total_paid for s in self.status_rows
                                                   if s.visit_id in v and s.bill_status != "Cancelled"), z)}

    def _discharged_ids(self, date_from, date_to):
        return sorted({s.visit_id for s in self.status_rows if s.visit_type == "IP" and s.date_of_discharge
                       and date_from <= s.date_of_discharge <= date_to and s.bill_status != "Cancelled"})

    def _onbed_rows(self):
        out = {}
        for s in self.status_rows:
            if s.visit_type == "IP" and s.primary_bill and s.bill_status == "Open" and s.date_of_discharge is None:
                out[s.visit_id] = {"visit_id": s.visit_id, "adm": s.adm_reg_date, "centre": s.center_name, "mr_no": s.mr_no}
        return list(out.values())
