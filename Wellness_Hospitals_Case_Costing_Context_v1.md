# Wellness Hospitals – Case Costing (Cost Analysis): Context and Results

> **Version:** v1, 17-Dec-2026.
> **Owner:** Vivek (CFO, Wellness Hospitals).
> **Built from:** cost-analysis working sessions held 09–15 Dec 2026.
> **Companion files** (keep all three in the Claude project):
> - `Wellness_Hospitals_RCM_Data_Context.md`: organisation, firms, data sources, RCM rules.
> - `Case_PnL_Prompts_v1.md`: ready-to-use prompts and SQL for single-patient, discharge and on-bed P&Ls.
> - this file: cost definitions, decision metrics and the results so far.
>
> **About the figures.** All figures are reference points for sense-checking. The HIMS copy refreshes hourly and the cost table is rebuilt periodically, so live numbers drift.

---

## 1. What this covers

Case costing answers **"what did each IP case earn after all its costs?"** It is done for:
- one patient;
- a department;
- a centre;
- a payer.

It also answers **"how much discount can this case still carry?"**

The method is a **visit-level P&L**. Revenue from HIMS bills is set against:
- direct costs;
- acquisition costs (referral and ambulance);
- bed-day overheads allocated by the costing model.

---

## 2. Data sources and access

| Source (hospital Postgres `prodify_analytics`, user `read_analytics_user`) | Use |
|---|---|
| `core.final_table_bill_level` | **Main costing table.** One row per bill, ~1.1M rows, 173 columns. Holds revenue, cost and bed-day columns, copay, referral paid and ambulance. **Holds PII:** never export names, phones or DOB. |
| `deidentified.final_deidentified` | Same rows, with MR, visit, bill and doctor names hashed with a salted SHA-256 and no doctor-payout columns. **Fallback for a single patient only:** match a unique primary bill, then pull by the same coded `mr_no`. Never read `pii_config` or try to reverse the hashes. |
| `staging.bills` | Bill status, sponsor and patient amounts, AR. Fresher than the cost table, so use it to tie out. |
| `staging.bill_charge` | Revenue by charge head: bed, ICU, nursing, doctor visit, surgeon, OT, package margin, and so on. |
| `staging.sales_item` | Pharmacy and OT issues: `cost_value_derived`, `item_category`, `store_name`, and `firm_name` (the issuing entity). |
| `staging.purchase_items_batch_wise` | Purchase rates, used to estimate missing consumable cost. |
| `staging.tab_leads` → `staging.tab_referral_calculation` | Referral lines (`parent` = lead `name`). The lead links to the visit through the cleaned `insta_visit_ip_number`. |
| `landing.collections` | Receipts by mode. `receipt_dt` and `amount` are TEXT. |
| `staging.tab_cashless_claims` | Insider claim status for credit cases. |

**Access rules:**

1. **The cost table's grant is lost whenever the table is rebuilt.**
   - Check `has_table_privilege('core.final_table_bill_level','SELECT')` first.
   - If it is false, ask the CFO to run `GRANT SELECT ON core.final_table_bill_level TO read_analytics_user;`.
   - The permanent fix, still pending with IT, is to add the GRANT to the rebuild step.
2. **Batch work needs the core table.** The de-identified view is only for looking up one patient.
3. **Insider loses its grant every hour.** The same check-then-ask rule applies.

---

## 3. Unit of analysis and scope

- **Case = one IP visit.** It includes all the visit's bills:
  - the primary "Bill Later" bill;
  - "Bill Now" pharmacy bills;
  - pharmacy returns.
- **Excluded:** cancelled bills.
- **Period** = discharge month (`date_of_discharge`).
- **Payers:** all, cash and credit.
- **Patients still admitted:** the primary bill is Open and there is no discharge date. They are costed **interim**, to date.
- **OP visits:** shown as a memo only. The model gives OP no overheads, so OP contribution is not comparable with IP margin.
- **Cash → credit conversions** (agreed 15-Dec-2026). Scheme patients, mostly Aarogyasri, are often admitted as cash for a day or two. They are then re-registered under the scheme with a **new MR number**.
  - **Link rule:**
    - same 10-digit mobile number;
    - credit admission date = cash discharge date (same-day conversions only);
    - same gender;
    - age within 2 years.
  - The rule applies to all credit sponsors, across centres.
  - **Treatment:** the cash leg is merged into the credit episode.
    - Cash paid on the cash leg is added to income as **"Pre-conversion pay"**.
    - Its costs and length of stay are added to the credit visit.
  - The mobile number is used only for matching and never appears in output.

---

## 4. The P&L (cost definitions agreed 09-Dec-2026, extended 10–15 Dec)

| Line | Definition (core-table columns) |
|---|---|
| **Revenue / total income** | Σ `bill_amt` (net of discount), plus Σ `copay_paid_amount`, plus pre-conversion pay for merged episodes. |
| Direct cost | `cost_pharma + cost_pharma_return + cost_lab + cost_radiology + cost_blood` |
| **Margin after direct cost** | |
| Acquisition | `cost_total_referral_paid_amount` + `cost_amb_amount` |
| **Margin after acquisition** | Acquisition comes **before** bed-day overheads. |
| Bed-day overheads | `cost_doctor_department + cost_other_doctor + cost_non_clinical_admin_salaries + cost_other_indirect_expenses + cost_rental` (= `cost_bed_day_total`) |
| **Fully loaded margin** | Revenue − direct − acquisition − bed-day. Percentages are on total income. |

**Never use these columns:**
- `cost_ip` (already inside `cost_other_indirect_expenses`);
- the stored `cost_total` (it adds `cost_ip` and double counts);
- `cost_bd_salary` (part of admin salaries);
- `cost_lab_cost`;
- `cost_doctor_payout_*`;
- `cost_total_approved_referral_amount`;
- `cost_total_referral_count`.

**Income rules:**
- **Copay** (added 10-Dec-2026):
  - use `copay_paid_amount`, which equals received less refunds;
  - `copay_payment_status` is unreliable: it shows "Unpaid" on paid rows, so ignore it.
  - November 2026: 76 IP visits were billed ₹32.76 L of copay. ₹1.49 L was written off, so **₹31.27 L** was added to income across 71 cases.
- **Pre-conversion pay:** see section 3.

**Acquisition rules:**
- **Referral target incentives.** These are referral lines whose remarks or VP remarks describe a target or offer, for example "Achieved 20 cases – incentive" or "Diwali offer 6 cases achieved".
  - They are **removed from the case** and shown **once at group level**.
  - Second-referrer / split (0.5) lines stay in the case.
- **Pending referral estimate** (agreed 15-Dec-2026):
  - applies where a referral lead is still pending (`leads_worklfow_state` in Admitted, Discharged, Submitted for Approval, Submitted for VP Approval) and nothing has been paid yet;
  - referral is estimated at **20% of revenue excluding pharmacy billed**, where pharmacy billed = `pharma − pharma_return`;
  - it applies to HVC, Doctor Referral and Corp/Govt leads;
  - walk-ins have no lead.

**Bed-day model:**
- Each department and centre has a daily rate (`bed_day_cost_rate_total`), multiplied by LOS (`bed_day_cost_los`).
- The rate is the discharge-month reference rate.
- Short-stay, low-ticket cases absorb a full day of overhead.
- A department with few bed-days carries a very high rate. For example, Begumpet CVTS doctor cost is about ₹26,291 per day.

**Known cost gaps:**
1. **Nizamabad cath-lab consumables.** Stents, balloons, wires, catheters and contrast are billed as "Inventory Item" lines in `staging.bill_charge`, with **no cost in the final table**.
   - The gap is Nizamabad-only. Begumpet and Lalbungalow issue these through pharmacy, which carries the cost.
   - **Estimate method:** purchase rate from `purchase_items_batch_wise` where the item matches, else 40% of the billed value.
   - Since inception (Aug-2025 to Nov-2026) the estimate is about ₹156 L. An earlier pull estimated about ₹170 L on ₹471 L billed across 727 visits.
   - The permanent fix is for the data team to cost inventory items in the final table.
2. **Doctor fees billed to the patient are not costed per case.** These are the surgeon, anaesthetist, cross-consultation and IP visit charge heads. Doctors are costed only through bed-day overheads. If a doctor is paid per case, the true margin is lower.

---

## 5. Decision metrics (agreed 15-Dec-2026 for discount decisions)

| Metric | Definition |
|---|---|
| **ARPOB** | Total IP net revenue ÷ occupied bed-days (at least 1 day per visit). |
| **Targets** | A target fully loaded margin % and a target ARPOB, for the group with optional centre overrides. **Placeholders until the CFO confirms them: 20% and ₹27,500 per bed-day**, close to the November actuals of 19.7–20.0% and ₹27,269. |
| **Green** | Margin ≥ target **and** ARPOB ≥ target. |
| **Amber** | Margin up to **5 points** below target, or ARPOB below target. |
| **Red** | Margin more than 5 points below target, **or** margin after acquisition < 0 (the case does not cover its direct cost and referral). |
| **Max further discount at target** | The largest discount D for which (R − D − direct − acquisition(D) − bed-day) ÷ (R − D) ≥ target margin **and** (R − D) ÷ bed-days ≥ target ARPOB. A pending referral estimate falls with D. |
| **Cash floor** | The largest discount before R − D − direct − acquisition(D) < 0. |
| **Daily run-rate** (on-bed) | Daily stay billing (bed, ICU, nursing, duty-doctor and IP doctor-visit charges ÷ bed-days) compared with the bed-day rate. If the rate is higher, the case loses that gap on every extra day. Days to zero margin = margin ÷ gap. |
| **Deposit coverage** | Collected ÷ running bill. |
| **Cash limit (s.269ST)** | Cash from one person for one event must stay **below ₹2 lakh**, and a hospital stay is usually treated as one event. Show the headroom and confirm with the tax team. |

The standard tie-outs and the full flag list are in `Case_PnL_Prompts_v1.md`, Part A, sections A6–A7.

---

## 6. Results

### 6.1 All IP discharges, November 2026: version history

**v1** (10-Dec-2026, data as of 10-Dec 22:27; 2,091 visits; before copay):
- **Cost shares:** bed-day overheads 54% of net billed (₹1,180 L), direct cost 18%, acquisition 10%.
- **Margin overall:** fully loaded **18.7%**; after group-level referral items, 18.5%.
- **Loss cases:** 901 of 2,091 (43%).
- **Begumpet** earned ₹328 L of the ₹411 L group fully loaded margin.
- **Kompally** was the only loss-making centre; its bed-day overheads were 76% of its net billed.
- **Cash vs credit:** cash 24.4% fully loaded, credit 14.2%.
- **Departments:**
  - weakest (10+ cases): Paediatrics −1% (139 cases), Urology 4%, OBGYN 4%;
  - largest: Cardiology 26%, General Medicine 9%, Neurosurgery 33%, Orthopaedics 19%.
- **Group-level referral items:** ₹4.42 L.
  - ₹4.00 L of explicit target incentives (4 referrers).
  - Two items moved and still awaiting confirmation: a ₹15,000 freelancer "3 cases" payment and a ₹26,531 batch payment for ESI P1 forms.

**v2** (10-Dec, copay added): fully loaded **19.8%**. Copay added by centre:

| Centre | Copay (₹ L) |
|---|---|
| Lalbungalow | 12.76 |
| Begumpet | 7.50 |
| Nizamabad | 5.33 |
| Kompally | 4.05 |
| Hastinapuram | 1.63 |
| Sangareddy | – |

**v3** (15-Dec-2026, data as of 15-Dec 23:33; cash → credit conversions merged). File: `IP_Cost_Analysis_by_Centre_Nov2026_v3.xlsx`.
- **Cases:** 2,030 (from 2,090 visits).
- **Total income:** ₹2,223.90 L.
- **Margins:** after direct 82.6%; after acquisition 73.0%; **fully loaded 20.0%**; after group-level referral items **19.8%**.
- **Loss cases:** 837.
- **Conversions:**
  - 56 credit episodes absorbed 56 cash visits (48 strong matches, 8 probable; 6 cross-centre).
  - Pre-conversion pay was ₹27.80 L, mostly Begumpet ₹13.15 L and Hastinapuram ₹7.99 L.
  - Merged episodes earn **31.5%** on ₹136.19 L. On their own, 40 of those cash legs would have shown as losses.
  - 17 November cash visits are held back until their credit visit is discharged.

| Centre (Nov-2026) | Fully loaded, v3 | ARPOB ₹/bed-day* | Net billed ₹ L* | Bed-days* |
|---|---|---|---|---|
| Begumpet | 32% | 36,782 | 1,039.11 | 2,825 |
| Lalbungalow | 15% | 22,755 | 307.88 | 1,353 |
| Sangareddy | 13% | 21,582 | 158.41 | 734 |
| Nizamabad | 12% | 19,294 | 303.88 | 1,575 |
| Hastinapuram | 9% | 23,107 | 137.03 | 593 |
| Kompally | −3% | 25,636 | 245.33 | 957 |
| **Group** | **20.0%** | **27,269** | **2,191.63** | **8,037** |

\*ARPOB, net billed and bed-days come from a 15-Dec query on unmerged visits, without the pending-referral estimate. On that basis the group was 19.7% fully loaded.

### 6.2 Orthopaedics, November 2026 (v3 definitions, ₹ lakhs)

| Line | Amount | % of net |
|---|---|---|
| Net billed | 228.69 | 100% |
| Direct cost | 46.54 | 20.3% |
| Bed-day overheads | 105.56 | 46.2% |
| Margin after direct + bed-day | 76.60 | 33.5% |
| Referral (per case) + ambulance | 33.02 | 14.4% |
| **Fully loaded, case level** | **43.57** | **19.1%** |
| Less target incentives (group level) | 2.00 | 0.9% |
| **Fully loaded after incentives** | **41.57** | **18.2%** |

The fully loaded result is the same whichever order the lines are shown in; the standard order now puts acquisition first.

- **Loss cases:** 93.
- **Fully loaded by centre:**

| Centre | Margin |
|---|---|
| Begumpet | 33% |
| Nizamabad | 20% |
| Kompally | 4% |
| Hastinapuram | 1% |
| Sangareddy | −1% |
| Lalbungalow | −18% |

- **Flag:** visit WHB-IP274844 carries a management remark "No Ref Case", yet ₹20,500 was paid to a second referrer.

### 6.3 Nizamabad Cardiology

**November 2026:**
- **Correction:** adding the estimated cath-consumable cost takes Nizamabad's centre margin from 10.9% to about 5.9%.
- **Stents:** 18 of the 23 stent cases are Aarogyasri, earning 22%; walk-in stent cases earn 28%.
- **Bed-day overheads:** a flat ₹13,824 per day.
- **OP memo:** 446 visits, ₹8.05 L net billed, ₹3.97 L contribution.

**Since inception, Aug-2025 to Nov-2026.** Deliverables: `Cardiology_Nizamabad_vs_Hyd_Cluster_Since_Inception_v1.xlsx` and a 9-slide deck for the doctor discussion.

| | Nizamabad | Hyd cluster | Begumpet | Lalbungalow |
|---|---|---|---|---|
| IP cases | 889 | 2,304 | 777 | 1,527 |
| Total income (₹ L) | 582.4 | 2,700.2 | 869.3 | 1,830.9 |
| Income per case (₹) | 65,516 | 1,17,196 | 1,11,882 | 1,19,899 |
| Direct cost % | 33.7% | 19.9% | 21.0% | 19.4% |
| Acquisition % | 9.8% | 9.1% | 10.5% | 8.5% |
| Bed-day overheads % | 44.8% | 42.3% | 43.3% | 41.8% |
| **Fully loaded (₹ L)** | **67.9** | **773.7** | **218.5** | **555.1** |
| **Fully loaded %** | **11.7%** | **28.7%** | **25.1%** | **30.3%** |
| Loss-making cases | 473 (53%) | 713 (31%) | 270 (35%) | 443 (29%) |

Begumpet cardiology started in Jun-2026. Nizamabad direct cost includes ₹156.4 L of estimated cath-lab consumables.

Findings:
- **Volume:** 889 cases and 327 stents. Cases rose from about 32 a month (Aug–Nov 2025) to about 69 a month (Jun–Nov 2026).
- **The gap is price per case, not efficiency.** Nizamabad is better than Hyderabad on:
  - stay: 2.1 vs 3.2 days;
  - overhead per bed-day: ₹13,787 vs ₹15,384;
  - stent conversion: 35% vs 28% of cath cases.
- **Angiograms without a stent lose money:** 431 cases, losing ₹22.4 L in total. A typical cash angiogram bills about ₹17,000, against about ₹33,000 needed to cover all costs.
- **PTCA income per case, Nizamabad vs Hyderabad:**
  - Aarogyasri PTCA: ₹1.25 L vs ₹1.86 L, even though Nizamabad consumables cost about ₹13,000 more per case.
  - Cash PTCA: ₹1.92 L vs ₹2.88 L.
- **Referral on loss cases:** 289 loss-making cases still paid ₹20.4 L in referral.
- **Payer mix:** insurance and corporate patients are 3.5% of cases at Nizamabad, against 14.0% in Hyderabad.
- **Discussion points for the doctor:**
  - angiogram pricing and same-day discharge;
  - referral rules on angiograms;
  - a standard PTCA kit and group purchase rates;
  - the cash PTCA price;
  - Aarogyasri package selection;
  - growing insurance and corporate volume.
- **Open:** the deck still uses the older conversion matching (83 Nizamabad cash visits on a looser rule). It should be re-run on the v3 rule.

### 6.4 Patients on bed, snapshot 15-Dec-2026 22:31

| Measure | Value |
|---|---|
| Patients | 324 (Begumpet 127, Lalbungalow 66, Nizamabad 51, Kompally 28, Hastinapuram 26, Sangareddy 26) |
| Admitted 0–3 days | 228 |
| Admitted 4–7 days | 59 |
| Admitted 8–14 days | 29 |
| Admitted 15–30 days | 7 |
| Admitted 31–60 days | 1 |
| Admitted over 60 days | none |
| Running bills | ₹339.03 L |
| Fully loaded margin to date | ₹91.61 L (27.0%) |
| Pending referrals estimated | 119 |

### 6.5 Case P&Ls (15-Dec-2026, ₹)

| MR / visit | Case | Revenue | After direct | Fully loaded |
|---|---|---|---|---|
| WHB0010239 / WHB-IP275126 | Begumpet Neurosurgery, cash, HVC (referral); 6 days; discharged 01-Dec; fully paid | 3,98,438 | 84.5% | **53.7%** |
| WHB0009463 / WHB-IP274732 | Begumpet CVTS, **Aarogyasri package ₹2,14,000**; 8 days; claim unpaid | 2,17,751 | 2.8% | **(146.3%)** |
| WHB0011252 / WHB-IP275665 | Begumpet Neurosurgery, cash walk-in; interim, day 1 | 1,61,980.50 | 75.3% | **66.5%** |
| WHB0010722 / WHB-IP275397 | Begumpet Vascular Surgery, cash, HVC; interim, day 11 | 3,69,348 | 86.9% | **27.3%** |

The WHB0010722 figure has no referral estimate. With a 20% referral estimate on the later running bill of ₹3,60,848, it is 11.7% (red).

**WHB0010239 detail:**

| Line | ₹ |
|---|---|
| Direct cost | 61,587 |
| Referral (proposed ₹60,048 under the 20%-of-bill-excluding-pharmacy rule; approved) | 32,000 |
| Ambulance | 5,000 |
| Bed-day overheads (6 days × 14,310.58) | 85,863 |
| Fully loaded margin | 2,13,988 |
| Largest further discount at a 20% target | 1,67,875 |

**WHB0009463 (CVTS Aarogyasri):**
- **Package vs rate card:** the rate-card value was ₹4.75 L; a "Package Margin" line of −₹2.61 L brings it to the ₹2.14 L package.
- **Consumables:** ₹2.03 L at cost (cardiac consumables ₹1.40 L), which is 95% of the package.
- **Before overheads:** the case loses ₹12,003 after referral.
- **Overheads:** the CVTS rate is ₹38,319 per day, of which ₹26,291 is department doctors.
- **Flags:**
  - the referral of ₹18,000 is recorded as "MVR 5,000 + Copay 13,000", while HIMS shows no copay;
  - the lead ID is dated after discharge;
  - no Insider claim was found;
  - consumables were issued from **SMA (Lalbungalow) stores** for a **SWHPL (Begumpet)** patient, so an inter-company charge needs checking.

**WHB0010722:**
- **Daily loss:** each extra ward day loses about ₹12,000 (stay billing about ₹8,150 a day against overheads of ₹20,014).
- **Cash received:** ₹1,26,220 for the episode, so less than ₹73,780 of the balance can be taken in cash under s.269ST.
- **Billing housekeeping:** ₹820 of pharmacy was billed to a closed OP visit while the patient was an inpatient.

### 6.6 Bed-day rates seen (Begumpet, Dec-2026 reference month, ₹ per day)

| Department | Total | Of which department doctors |
|---|---|---|
| Neurosurgery | 14,310.58 | 2,282.80 |
| Vascular Surgery | 20,013.70 | 7,985.92 |
| CVTS | 38,319.01 | 26,291.23 |

For comparison, Nizamabad Cardiology in Nov-2026 was a flat ₹13,824 per day.

---

## 7. Known issues and open items

1. **Permanent GRANT** on `core.final_table_bill_level` (and Insider) in the ETL rebuild step. Pending with IT.
2. **Nizamabad inventory-item consumables need costing in the final table.** Until then, use the estimate method in section 4. Still to do: a v3 all-centre workbook with Nizamabad cath consumables added, and the cardiology deck re-run on the v3 conversion rule.
3. **Targets:** confirm the group and centre target margin and ARPOB. 20% and ₹27,500 are placeholders.
4. **Referral items to confirm** (group level or in case): the ₹15,000 freelancer payment and the ₹26,531 ESI batch payment.
5. **Doctor fees:** decide whether per-case doctor payouts should be costed. They are excluded today.
6. **`copay_payment_status` is wrong at source:** it shows "Unpaid" on paid rows.
7. **Discount approval integration:** to be looked at later. The approval trail columns exist in the cost table.
8. **Live dashboard: attempted 15-Dec-2026 and deleted.**
   - A shared dashboard reading the local `hospital-postgres` connector (named `host:hospital-postgres`) could not be switched on for the page, so it was deleted.
   - **Lesson for any rebuild:**
     - each viewer needs the local connector plus the desktop app, and must allow it for the page;
     - otherwise use a scheduled refresh into the dashboard instead of live queries;
     - keep answers small: return compact JSON arrays (November's 2,090 visits ≈ 0.86 MB) and cap date ranges at about 31 days.

---

## 8. Deliverables so far (saved in the CFO's RCM folder unless stated)

| File | Content |
|---|---|
| Orthopaedics cost analysis v1–v3 | November 2026 Ortho case costing; v3 uses the 09-Dec definitions and group-level incentives. |
| `IP_Cost_Analysis_by_Centre_Nov2026_v2.xlsx` | All IP, November 2026, copay added. |
| `IP_Cost_Analysis_by_Centre_Nov2026_v3.xlsx` | All IP, November 2026, cash → credit conversions merged. Includes Linked_Conversions and Loss_Cases tabs. |
| `Cardiology_Nizamabad_vs_Hyd_Cluster_Since_Inception_v1.xlsx` + 9-slide deck | Nizamabad Cardiology vs the Hyderabad cluster, since inception. |
| `specs/Case_PnL_Prompts_v1.md` (project doc) | Prompts and SQL for single-MR, discharge and on-bed P&Ls. |
| This file, `specs/Wellness_Hospitals_Case_Costing_Context_v1.md` (project doc) | Definitions and results. |
