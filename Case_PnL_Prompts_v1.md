# Wellness Hospitals – Case P&L prompts (v1)

> **Version:** v1, 15-Dec-2026. Written from the case P&L runs of 15-Dec-2026 (patients WHB0011252, WHB0010239, WHB0009463, WHB0010722).
> **Owner:** Vivek (CFO, Wellness Hospitals).
> **Companion file:** `Wellness_Hospitals_RCM_Data_Context.md` (sections 1–3 and 9). Both files should be in the Claude project.

## How to use

1. **Set up once.**
   - Add this file and `Wellness_Hospitals_RCM_Data_Context.md` to your Claude project's knowledge.
   - You need the same `hospital-postgres` connector (database `prodify_analytics`, read-only user `read_analytics_user`), with the Claude desktop app open on the computer that has it.
2. **Run a prompt.**
   - Copy one prompt from Part B.
   - Fill in anything in `<angle brackets>`.
   - Send it.
3. **If this file is not in the project,** paste Part A below the prompt.
4. **Test first** with prompt B1 on **WHB0010239**. It is a closed case, so it should reproduce Part C: revenue ₹3,98,438, fully loaded margin 53.7%.

---

## PART A – Shared rules (apply to all three prompts)

### A1. Access and freshness

- **Freshness:** run A9.1 first. Print the `bills` / `collections` refresh time on every output. Data refreshes hourly and drifts.
- **Cost table access:**
  - The cost table is `core.final_table_bill_level`.
  - Its SELECT grant is lost every time the table is rebuilt, so check `has_table_privilege` first.
  - If access is off, ask the user to run: `GRANT SELECT ON core.final_table_bill_level TO read_analytics_user;`
- **Single-patient fallback (B1 only):** if the grant cannot be restored, use `deidentified.final_deidentified` with the method in A9.4.
  - This view holds the same rows, with MR, visit, bill and doctor names hashed.
  - **Never read `pii_config` or try to reverse the hashes.**
- **Batch prompts (B2, B3):** these need the core table. Stop and ask for the grant. Do not use the fallback.
- **Insider (`staging.tab_cashless_claims`):**
  - The grant drops every hour. If access is denied, ask the user to run `GRANT SELECT ON staging.tab_cashless_claims TO read_analytics_user;`.
  - Never use a de-identified Insider view.

### A2. Grain and scope

- **Grain:** one P&L per **IP visit**. It covers **every bill** of the visit:
  - the primary "Bill Later" bill;
  - "Bill Now" pharmacy bills;
  - pharmacy returns, as negative bills.
- **Exclusions:** leave out bills with status `Cancelled`.
- **Patients still admitted:** the primary bill is `Open` and there is no discharge date. Include the Open bill and label the P&L **interim**.
- **OP visits** of the same patient around the stay:
  - show them as a **memo** below the IP P&L;
  - the costing model gives OP no overheads;
  - patient total = IP visit(s) + OP memo.
- **Payers:** cash and credit are both in scope.
- **Firm mapping** and visit-number prefixes are in the data context file, section 1.1.

### A3. P&L lines (cost definitions agreed 09-Dec-2026)

Column names are from the core table. The de-identified view renames some columns, as shown in brackets.

| Line | Definition |
|---|---|
| **Revenue** | Σ `bill_amt` (net of discount) + Σ `copay_paid_amount`. Copay is income at patient level. |
| Direct cost – pharmacy and consumables | `cost_pharma` [`pharma_cost`] + `cost_pharma_return` [`pharma_return_cost`] |
| Direct cost – lab / radiology / blood | `cost_lab`, `cost_radiology`, `cost_blood` |
| **Margin after direct cost** | revenue − direct cost |
| Acquisition – referral | `cost_total_referral_paid_amount` [`total_referral_paid_amount`]. Move **target-incentive** lines out of the case and show them once at group level. These are referral lines whose remarks or VP remarks describe a target or offer, e.g. "Achieved 20 cases – incentive". Second-referrer / split lines stay in the case. |
| Acquisition – ambulance | `cost_amb_amount` [`amb_amount`] |
| **Margin after acquisition** | Acquisition comes **before** bed-day overheads. |
| Bed-day overheads | `cost_doctor_department + cost_other_doctor + cost_non_clinical_admin_salaries + cost_other_indirect_expenses + cost_rental` (= `cost_bed_day_total`). Show days (`bed_day_cost_los`) × daily rate (`bed_day_cost_rate_total`) and the five-way split. |
| **Fully loaded margin** | margin after acquisition − bed-day overheads |

Show every line with its **% of revenue**.

**Never use these columns:**
- `cost_ip` – it is already inside `cost_other_indirect_expenses`.
- The stored `cost_total` – it adds `cost_ip` and double counts.
- `cost_bd_salary` – it is part of admin salaries.
- `cost_lab_cost` – it equals lab + radiology + blood.
- `cost_doctor_payout_*`.
- `cost_total_approved_referral_amount` and `cost_total_referral_count`.

**Referral not yet paid** (common for in-house cases): if a lead exists with no approved amount, show the referral as **pending**. If the lead carries a percentage, show the proposed amount as a memo line. Do not deduct it.

### A4. Collections block (at the bottom of every P&L)

- **Receipts to date** from `landing.collections` (A9.8):
  - total, split by mode (cash, card / EDC, UPI, NEFT, sponsor receipt);
  - for a single case, add a dated receipt schedule.
- **Still due** = Σ `total_due_amt` on the visit's bills. For an interim P&L, this is the running bill less receipts.
- **Cash received less total cost so far** = receipts − (direct cost + acquisition + bed-day overheads). This shows whether the margin is already in hand or still sitting in the unpaid balance.
- **Patient total line:** revenue, collected, due (IP + OP).
- **Tie-out:** receipts for the IP visit must equal Σ `total_paid` on its bills in `staging.bills`. Sponsor receipts exist in `landing.collections` only from Aug-2026.

### A5. Credit cases (sponsor = anything other than CASH)

- Show sponsor claim, sponsor received, deduction (Closed bills only), outstanding AR, days since `bill_finalized_date` and the ageing bucket (0–30, 31–60, 61–90, 91–180, 181–365, > 365).
- Look up the Insider claim (A9.9) for its workflow state, pre-auth approved, final approval, received, TDS and settlement date.
- **Flag a credit visit that has no Insider claim.**
- For package cases (e.g. Aarogyasri):
  - show the rate-card value of the items (Σ of item charges before the "Package Margin" line);
  - show the package amount;
  - show consumable cost as a % of the package.

### A6. Tie-outs (run every time; state them in the "How I got the data" note)

1. Bill count, statuses and amounts in the cost table match `staging.bills`. Open bills may differ if the cost table was built before the latest bills refresh; state any difference.
2. Pharmacy cost (direct cost – pharmacy) = Σ `cost_value_derived` in `staging.sales_item` for the same bills, within ₹1.
3. Stored `cost_total` = direct cost + `cost_bed_day_total` + `cost_ip`. If not, flag it as a data issue.
4. Batch prompts only: visits, net billed, direct cost, bed-day, referral and collected tie to SQL totals within ₹1. Recalculate the workbook and confirm zero formula errors.

### A7. Standard flags (check every case; report only those that apply, most important first, with the numbers)

1. **Still admitted:**
   - daily stay billing = room + ICU + nursing + duty doctor + IP doctor visit charges ÷ bed days;
   - compare it with the bed-day rate;
   - if the rate is higher, state the loss per extra day and how many more days would use up the margin.
2. **Doctor fees billed but not costed:** the "Surgeon/Doctor", "Anesthetist", "Cross Consultation" and "IP Doctor Visit" charge heads. The model costs doctors only through the bed-day allocation. If any doctor is paid per case, the true margin is lower.
3. **Package economics:** consumable cost as a % of the package, and the margin after direct cost and acquisition. A case that does not cover its consumables and referral is a loss whatever the overhead allocation says.
4. **Referral anomalies:**
   - remarks that include non-referral items (e.g. "Copay ₹13,000" inside a referral payout);
   - a lead ID dated after discharge (lead IDs carry the creation date, `LEAD-YYYY-MM-DD-…`);
   - an approved amount far from the proposed amount;
   - target-incentive lines.
5. **Copay mismatch:** copay mentioned in referral remarks or receipts while the HIMS copay columns are zero.
6. **Inter-company:** `sales_item.firm_name` is a hospital firm different from the visit's firm, e.g. SMA (Lalbungalow) stores issuing to a SWHPL (Begumpet) patient. Check that an inter-company charge is raised. WHCP (the pharmacy entity) on OP pharmacy counter sales is normal.
7. **Credit:** no Insider claim; AR > 30 days; pre-auth approved amount below the running bill.
8. **Cash limit (section 269ST):** cash from one person for one event must stay **below ₹2 lakh**, and a hospital stay is usually treated as one event.
   - Show cash received for the episode (IP + related OP) and the headroom left.
   - Add "confirm with the tax team".
9. **Billing housekeeping:** bills posted to an already-closed OP visit while the patient was an inpatient.
10. **Missing consumable cost:** "Inventory Item" lines in `staging.bill_charge` with no costed issue in `sales_item`. This is a known gap for **Nizamabad** cath consumables, which carry no cost in the final table. Cardiology margins there are overstated.
11. **Not a flag:** two "Package Charges" lines at ₹0 are a standard placeholder on Begumpet bills.

### A8. Privacy and presentation

- **No patient name, phone, DOB, address, PAN, policy or member number** in any output.
- **No phone numbers of referrers, drivers or staff.** For example, `tab_leads.amb_paid_by` contains a phone number.
- MR, visit, bill and claim numbers are allowed, and so are doctor names.
- **Amounts:**
  - ₹ for a single case;
  - ₹ lakhs on summary tabs and tables in batch workbooks;
  - ₹ on detail rows.
- **Disclose:** scope, exclusions, interim vs final, data refresh time, and which source table was used.
- **Excel conventions** follow the data context file, section 4.4:
  - Arial 10, navy headers;
  - blue hard-codes, black formulas;
  - SUMIFS on the data tab, never pasted results;
  - freeze panes and filters;
  - save a new version each time, never overwrite.

### A9. SQL templates (tested 15-Dec-2026)

**A9.1 Access and freshness**
```sql
SELECT has_table_privilege('core.final_table_bill_level','SELECT')  AS core_ok,
       has_table_privilege('staging.tab_cashless_claims','SELECT')  AS insider_ok,
       now() AT TIME ZONE 'Asia/Kolkata' AS ist;
SELECT table_name, updated_at, run_id FROM etl.v_freshness WHERE table_name IN ('bills','collections');
```

**A9.2 All bills of a patient**
```sql
SELECT visit_id, visit_type, center_name, bill_no, bill_status, bill_type, primary_bill, ins_bill,
       pri_sponsor_derived, cash_flow_type, adm_reg_date, date_of_discharge, bill_finalized_date, bill_closed_date,
       gross_amt, discount_amt, bill_amt, total_sponsor_amt, total_sponsor_paid_amt, total_sponsor_due_amt,
       patient_amt, patient_paid_amt, patient_due_amt, total_paid, total_due_amt
FROM staging.bills
WHERE upper(trim(mr_no)) = '<MR>'
ORDER BY adm_reg_date, visit_id, bill_no;
```

**A9.3 Cost rows (core table)**
```sql
SELECT visit_id, bill_no, visit_type, center_name, bill_status, bill_type, primary_bill,
       department_derived, ward, patient_case_type, admitting_doctor, los_derived,
       gross_amt, discount_amt, bill_amt, package_cost, copay_paid_amount,
       cost_pharma, cost_pharma_return, cost_lab, cost_radiology, cost_blood,
       cost_doctor_department, cost_other_doctor, cost_non_clinical_admin_salaries,
       cost_other_indirect_expenses, cost_rental, cost_bed_day_total,
       bed_day_cost_los, bed_day_cost_rate_total, bed_day_cost_department, bed_day_cost_status,
       cost_total_referral_paid_amount, cost_amb_amount,
       cost_ip, cost_total            -- for the A6 consistency check only
FROM core.final_table_bill_level
WHERE upper(trim(mr_no)) = '<MR>' AND coalesce(bill_status,'') <> 'Cancelled'
ORDER BY adm_reg_date, visit_id, bill_no;
```

**A9.4 Single-patient fallback when `core_ok` is false**
```sql
-- Step 1: find the coded MR from the patient's IP primary bill (values from A9.2).
SELECT DISTINCT mr_no FROM deidentified.final_deidentified
WHERE center_name = '<centre>' AND visit_type = 'IP' AND adm_reg_date = '<YYYY-MM-DD>'
  AND bill_type = 'Bill Later' AND primary_bill = 'Yes' AND gross_amt = <primary bill gross_amt>;
-- It must return exactly ONE row. If it returns 0 rows (an open bill changed after the cost table was built),
-- match on centre + admission date + bill_status='Open' + Bill Later + primary and check the department.
-- If it is still not unique, stop and ask for the GRANT.

-- Step 2: pull every row for that coded MR (same columns as A9.3, using the view's names:
-- pharma_cost, pharma_return_cost, total_referral_paid_amount, amb_amount, ip_cost; no doctor names).
SELECT * FROM deidentified.final_deidentified WHERE mr_no = '<hash from step 1>'
ORDER BY adm_reg_date, visit_type, gross_amt DESC;
-- Then confirm that every row matches a bill in A9.2 (amount, status, date).
```

**A9.5 Revenue by charge head**
```sql
SELECT bill_no, charge_head, count(*) lines, sum(qty) qty, round(sum(gross_amount),2) gross,
       round(sum(discount_amt),2) disc, round(sum(net_amt_w_taxes),2) net
FROM staging.bill_charge WHERE visit_id IN (<visit ids>)
GROUP BY ROLLUP(bill_no, charge_head) ORDER BY 1,2;
```

**A9.6 Pharmacy issues, cost and issuing firm**
```sql
SELECT hospital_bill_no, store_name, firm_name, item_category, count(*) lines,
       round(sum(net_amt),2) net, round(sum(cost_value_derived),2) cost
FROM staging.sales_item WHERE visit_id IN (<visit ids>)
GROUP BY ROLLUP(hospital_bill_no, (store_name, firm_name), item_category) ORDER BY 1,2,4;
```

**A9.7 Referral lead and lines**
```sql
SELECT l.name AS lead, l.workflow_state, l.insta_visit_ip_number, l.amb_amount,
       r.referral_type, r.is_primary, r.percentage, r.proposed_referral_amount,
       r.approved_referral_amount, r.tds_amount, r.net_pay_amount,
       r.remarks, r.vp_remarks, r.management_remarks
FROM staging.tab_leads l
LEFT JOIN staging.tab_referral_calculation r ON r.parent = l.name
WHERE upper(regexp_replace(coalesce(l.insta_visit_ip_number,''),'[\s-]','','g'))
      = upper(regexp_replace('<IP visit id>','[\s-]','','g'))
   OR upper(trim(l.insta_mr_number)) = '<MR>';
-- Do not select phone fields (e.g. amb_paid_by, mobile_number).
```

**A9.8 Receipts**
```sql
SELECT visit_id, receipt_no, bill_no, to_date(receipt_dt,'DD-MM-YYYY') AS receipt_date,
       regexp_replace(amount,'[^0-9.\-]','','g')::numeric AS amount,
       payment_type, payment_type_detailed, payment_mode
FROM landing.collections WHERE visit_id IN (<visit ids>)
ORDER BY visit_id, receipt_date, receipt_no;
```

**A9.9 Insider claim (credit visits)**
```sql
SELECT name AS claim_id, workflow_state, admitted_date, patient_discharge_date, patient_sponsor,
       corporate_name, primary_insurance_company, preauth_requested_amount, preauth_approved_amount,
       final_approval_amount, claim_approved_amount, received_amount, tds_amount,
       disallowance_amount, claim_deduction_amount, claim_settlement_date, bank_trans_id, rejection_category
FROM staging.tab_cashless_claims
WHERE upper(regexp_replace(coalesce(insta_visit_number,''),'[\s-]','','g'))
      = upper(regexp_replace('<IP visit id>','[\s-]','','g'))
   OR upper(trim(insta_mr_number)) = '<MR>';
```

**A9.10 Batch – one P&L row per visit (core table only)**
```sql
-- Visit set for B2 (yesterday's discharges):
--   SELECT DISTINCT visit_id FROM staging.bills
--   WHERE visit_type = 'IP' AND date_of_discharge = (now() AT TIME ZONE 'Asia/Kolkata')::date - 1
-- Visit set for B3 (on-bed):
--   SELECT visit_id FROM staging.bills
--   WHERE visit_type = 'IP' AND primary_bill = 'Yes' AND bill_status = 'Open' AND date_of_discharge IS NULL
--   GROUP BY visit_id
WITH v AS ( <visit set> ),
b AS (
  SELECT f.*, (f.primary_bill = 'Yes') AS is_primary
  FROM core.final_table_bill_level f JOIN v USING (visit_id)
  WHERE coalesce(f.bill_status,'') <> 'Cancelled')
SELECT visit_id,
  max(mr_no) AS mr_no, max(center_name) AS centre,
  max(department_derived) FILTER (WHERE is_primary) AS department,
  max(admitting_doctor)   FILTER (WHERE is_primary) AS doctor,
  max(pri_sponsor_derived) FILTER (WHERE is_primary) AS sponsor,
  max(cash_flow_type)     FILTER (WHERE is_primary) AS cash_flow_type,
  max(patient_case_type)  FILTER (WHERE is_primary) AS case_type,
  max(visit_status)       FILTER (WHERE is_primary) AS visit_status,
  min(adm_reg_date) AS admitted, max(date_of_discharge) AS discharged,
  max(bed_day_cost_los) AS bed_days, max(bed_day_cost_rate_total) AS bed_day_rate,
  count(*) AS bills, string_agg(DISTINCT bill_status, ',') AS bill_statuses,
  sum(gross_amt) AS gross, sum(discount_amt) AS discount, sum(bill_amt) AS net_billed,
  sum(coalesce(copay_paid_amount,0)) AS copay_paid,
  sum(coalesce(cost_pharma,0) + coalesce(cost_pharma_return,0)) AS pharmacy_cost,
  sum(coalesce(cost_lab,0)) AS lab_cost, sum(coalesce(cost_radiology,0)) AS radiology_cost,
  sum(coalesce(cost_blood,0)) AS blood_cost,
  sum(coalesce(cost_total_referral_paid_amount,0)) AS referral,
  sum(coalesce(cost_amb_amount,0)) AS ambulance,
  sum(coalesce(cost_doctor_department,0)) AS bd_doctor_department,
  sum(coalesce(cost_other_doctor,0)) AS bd_other_doctor,
  sum(coalesce(cost_non_clinical_admin_salaries,0)) AS bd_admin_salaries,
  sum(coalesce(cost_other_indirect_expenses,0)) AS bd_indirect,
  sum(coalesce(cost_rental,0)) AS bd_rental,
  sum(coalesce(cost_bed_day_total,0)) AS bed_day_total,
  sum(total_sponsor_amt) AS sponsor_claim, sum(total_sponsor_paid_amt) AS sponsor_received,
  sum(total_paid) AS collected, sum(total_due_amt) AS due
FROM b GROUP BY visit_id ORDER BY centre, department, visit_id;
```
- Daily stay billing for B3 comes from `staging.bill_charge`. Sum these charge heads per visit and divide by bed days:
  - `Bed Charge`, `Bed Charge (ICU)`;
  - `Nurse Charge`, `Nurse Charge (ICU)`;
  - `Duty Doctor Charge`, `Duty Doctor Charge (ICU)`;
  - `IP Doctor Visit`.
- For large row-level pulls, use the `string_agg(concat_ws('|', coalesce(x::text,'') …), E'\n')` method in the data context file, section 3.

---

## PART B – The prompts

### B1. Case P&L for a single MR number

```text
Task: prepare a case P&L for one patient.
MR number: <MR NUMBER>

Before you start, read the project docs "Case_PnL_Prompts_v1.md" (Part A) and
"Wellness_Hospitals_RCM_Data_Context.md" (sections 3 and 9), and follow them exactly.

Steps:
1. Check access and data freshness (A9.1) and note the bills refresh time.
2. Pull every bill for this MR (A9.2). Identify the IP visit(s) and any OP visits. If the
   primary IP bill is Open with no discharge date, the patient is still admitted and the
   P&L is interim.
3. Pull the cost rows (A9.3). If core access is off, ask me to run the GRANT; if that is not
   possible, use the single-patient fallback (A9.4).
4. Pull revenue by charge head (A9.5), pharmacy issues with cost and issuing firm (A9.6),
   the referral lead (A9.7), receipts (A9.8) and, for credit visits, the Insider claim (A9.9).
5. Build the P&L per IP visit (A3), the collections block (A4) and, for credit, the credit
   block (A5). Run the tie-outs (A6) and check every flag in A7.

Reply in the chat (no file), amounts in ₹, in this order:
- One line: department, centre, case type, payer, admission and discharge dates, final or interim.
- P&L table with % of revenue: revenue -> direct cost by component -> margin after direct cost
  -> acquisition (referral, ambulance) -> margin after acquisition -> bed-day overheads
  (days x daily rate) -> fully loaded margin; then the collections block at the bottom
  (receipts to date by mode, still due, cash received less total cost), followed by a dated
  receipt schedule.
- Bed-day overhead split, revenue by charge head, referral details.
- OP visits as a memo, then the patient total (revenue, cost, margin, collected, due).
- "Points to note": only the A7 flags that apply, most important first, with the numbers.
- "How I got the data": source table used, refresh time, tie-outs passed.
If the patient has more than one IP visit, give a P&L for each and a patient total.
```

### B2. Case P&L for yesterday's discharges

```text
Task: prepare a case P&L for every IP patient discharged yesterday.
Scope: discharge date = yesterday in IST (state the actual date); all centres; all payers
(cash and credit); IP visits only; cancelled bills excluded.

Before you start, read the project docs "Case_PnL_Prompts_v1.md" (Part A) and
"Wellness_Hospitals_RCM_Data_Context.md" (sections 3, 4.4 and 9), and follow them exactly.

Steps:
1. Check access and freshness (A9.1). This needs the core table: if access is off, stop and
   ask me to run the GRANT. Do not use the de-identified fallback for batch work.
2. Build the visit set with A9.10 (yesterday's discharges). Compare visits and net billed by
   centre between staging.bills and the core table, and list any visit missing from the core
   table or with a different amount.
3. Before building anything, show me: the date, visits by centre, net billed, how many primary
   bills are still Open (draft), and the definitions you will use. Wait for my OK.
4. Build one P&L row per visit with A9.10. Add referral lines (A9.7 for all visits; move
   target-incentive lines to group level per A3), receipts (A9.8: received by mode and still
   due), the Insider status for credit visits (A9.9) and the A7 flags for each visit.
5. Build the Excel workbook "Case_PnL_Discharges_<DDMonYYYY>_v1.xlsx" with these tabs:
   - Summary: KPI tiles (visits, net billed, direct cost %, margin after direct %,
     acquisition %, bed-day %, fully loaded margin %, collected %, loss cases); tables by
     centre (firm order), department, payer category (Cash, Govt, Insurance, Corporate,
     Other) and case type. All figures are SUMIFS/COUNTIFS on Case_PnL, in ₹ lakhs.
   - Case_PnL: one row per IP visit, in ₹: MR, visit, centre, firm, department, doctor,
     payer category, sponsor, case type, admitted, discharged, bed days, bill status, gross,
     discount, net billed, copay, revenue, pharmacy / lab / radiology / blood cost, direct
     cost, margin after direct, referral, ambulance, margin after acquisition, the five
     bed-day components, bed-day total, fully loaded margin, % columns as formulas,
     collected, due, sponsor claim, sponsor received, Insider claim status, flags.
     Put a total row above the data.
   - Loss_Cases: visits with a fully loaded margin below zero, sorted by loss, showing the
     margin at each stage.
   - Flags: one row per visit per flag, with the numbers.
   - Referrals: lead lines with remarks; group-level target incentives listed separately.
   - Notes: scope, definitions, exclusions, refresh times, caveats (doctor fees not costed,
     bed-day rates by department, Nizamabad consumable gap).
   - Tie_Out: visits, net billed, direct cost, bed-day, referral and collected against SQL
     totals (difference within ₹1). Recalculate and confirm zero formula errors.
6. Reply with: headline numbers (visits, net billed, margin after direct, fully loaded margin,
   loss cases), the centre table, the top 5 loss cases with the reason for each, and a count
   of flags by type.
```

### B3. Interim P&L for all on-bed (currently admitted) cases

```text
Task: prepare an interim P&L for every patient currently admitted (on bed), as at the latest
data refresh.
Scope: all centres; all payers; IP visits whose primary bill is Open and that have no
discharge date; cancelled bills excluded.

Before you start, read the project docs "Case_PnL_Prompts_v1.md" (Part A) and
"Wellness_Hospitals_RCM_Data_Context.md" (sections 3, 4.4 and 9), and follow them exactly.

Steps:
1. Check access and freshness (A9.1). This needs the core table: if access is off, stop and
   ask me to run the GRANT. Also check Insider access (needed for pre-auth amounts).
2. Build the visit set with A9.10 (on-bed). Show the count by centre and by days since
   admission (0-3, 4-7, 8-14, 15-30, 31-60, over 60). Visits admitted more than 60 days ago
   go on a separate Check_Stale list (they may not have been discharged in HIMS) and stay
   out of the P&L unless I say otherwise.
3. Before building anything, show me the counts, running-bill total by centre and the
   definitions you will use. Wait for my OK.
4. For each visit, build the interim P&L to date (A3) and add:
   - Daily run-rate: daily stay billing (A9.10 note) against the bed-day rate, the daily gap,
     and the days until the fully loaded margin is used up if each day loses money.
   - Deposit coverage = collected / running bill; still due.
   - Cash received for this episode (IP + related OP) and the headroom under ₹2 lakh
     (section 269ST).
   - Referral: lead status; "pending" if there is no approved amount yet (do not deduct it).
   - Credit visits: Insider claim present?, pre-auth approved and final approval against the
     running bill (flag a running bill above the approved amount).
   - The A7 flags.
5. Build the Excel workbook "Case_PnL_OnBed_<DDMonYYYY_HHMM>_v1.xlsx" with these tabs:
   - Summary: KPI tiles (patients on bed, running bill, collected, uncollected, deposit
     coverage %, margin after direct %, fully loaded margin %, cases already losing money,
     cases where each extra day loses money); tables by centre, department and payer
     category. All figures are SUMIFS/COUNTIFS on OnBed_PnL, in ₹ lakhs.
   - OnBed_PnL: one row per visit, in ₹, with the Case_PnL columns from prompt B2 plus bed
     days to date, daily stay billing, bed-day rate, daily gap, days to zero margin, deposit
     coverage, cash received, cash headroom, pre-auth approved, and flags.
   - Watchlist: visits meeting any of these:
     - fully loaded margin below zero;
     - each day loses money and days to zero margin is 3 or fewer;
     - deposit coverage under 50% on cash cases;
     - running bill above the pre-auth approval;
     - cash received of ₹1.5 lakh or more;
     - credit visit with no Insider claim.
     Show the reason for each.
   - Check_Stale: Open visits admitted more than 60 days ago.
   - Notes and Tie_Out, as in prompt B2.
6. Reply with: headline numbers, the centre table and the top 10 watchlist cases with the
   reason for each.
```

---

## PART C – Reference results for sense-checking (15-Dec-2026 runs, ₹)

The cases still admitted at the time will have moved on. Use WHB0010239 as the stable test case.

| MR | IP visit | Centre / department | Payer / case type | Status on 15-Dec | Revenue | Margin after direct | Fully loaded margin |
|---|---|---|---|---|---|---|---|
| WHB0010239 | WHB-IP275126 | Begumpet / Neurosurgery | Cash / HVC (referral) | Discharged 01-Dec, fully paid | 3,98,438.00 | 84.5% | 53.7% |
| WHB0009463 | WHB-IP274732 | Begumpet / CVTS | Aarogyasri package ₹2,14,000 | Discharged 17-Nov, claim unpaid | 2,17,751.00 | 2.8% | (146.3%) |
| WHB0011252 | WHB-IP275665 | Begumpet / Neurosurgery | Cash / walk-in | In house, day 1 | 1,61,980.50 | 75.3% | 66.5% |
| WHB0010722 | WHB-IP275397 | Begumpet / Vascular Surgery | Cash / HVC (referral) | In house, day 11 | 3,69,348.00 | 86.9% | 27.3% |

**WHB0010239 detail:**

| Line | ₹ |
|---|---|
| Direct cost (pharmacy 18,499.51, radiology 32,500, lab 6,587.50, blood 4,000) | 61,587.01 |
| Referral | 32,000 |
| Ambulance | 5,000 |
| Bed-day overheads (6 days × 14,310.58) | 85,863.48 |
| Fully loaded margin | 2,13,987.51 |

The referral was proposed at ₹60,048 and approved at ₹32,000.

**Bed-day rates seen on Begumpet cases, Dec-2026 (per day):**

| Department | ₹ | Of which department doctors |
|---|---|---|
| Neurosurgery | 14,310.58 | 2,283 |
| Vascular Surgery | 20,013.70 | 7,986 |
| CVTS | 38,319.01 | 26,291 |

**Findings worth re-checking in any run:**
- WHB0009463:
  - the referral remarks read "MVR 5,000 + Copay 13,000", while HIMS shows no copay;
  - the lead ID is dated after discharge;
  - the claim was not found in Insider;
  - consumables were issued from SMA (Lalbungalow) stores for a SWHPL (Begumpet) patient.
- WHB0010722: ₹820 of pharmacy was billed to a closed OP visit while the patient was an inpatient.
