# Calculation reference

This page lists every formula the engine uses, with the code that implements it. Source of truth: `Case_PnL_Prompts_v1.md` and `Wellness_Hospitals_Case_Costing_Context_v1.md`. Formulas are locked: they cannot be edited in Settings. Only targets and alert thresholds can be changed there.

## Unit of analysis
- One P&L per **IP visit**. Multiple IP visits of the same MR are never combined. A patient total is shown separately.
- Bills with `bill_status = 'Cancelled'` are excluded everywhere.
- **FINAL**: discharged and every bill Closed/Finalized. **INTERIM**: otherwise. Open-bill-after-discharge raises a flag.
- OP visits are a memo with no bed-day overhead. Their cash counts towards the s.269ST cash window (±7 days).

## Visit P&L (`engine/pnl.py`)

| Line | Formula / source |
|---|---|
| Revenue | Σ `bill_amt` (net of discount) + Σ `copay_paid_amount`, plus pre-conversion cash bills where a conversion is merged |
| Direct cost | pharmacy + pharmacy return + lab + radiology + blood (`core.final_table_bill_level`) |
| Margin after direct | Revenue − Direct |
| Referral (case level) | `cost_total_referral_paid_amount` − group-level target-incentive lines |
| Ambulance | `cost_amb_amount` |
| Acquisition | Referral + Ambulance |
| Margin after acquisition | Margin after direct − Acquisition |
| Bed-day overhead | department doctor + other doctor + admin salaries + other indirect + rental (five `cost_bed_day_*` components) |
| Fully loaded margin | Revenue − Direct − Acquisition − Bed-day |
| % lines | ÷ Revenue; shown as N/A when revenue is zero |

Excluded by definition: `cost_ip`, `cost_bd_salary`, `cost_lab_cost`, `cost_doctor_payout_*`, `cost_total_approved_referral_amount`, `cost_total_referral_count`. Stored `cost_total` is used **only** for the consistency check `cost_total = direct + bed_day_total + cost_ip`.

## Estimates (kept separate, labelled ESTIMATE)
- **Pending referral** (`engine/referral.py`): 20% × (Revenue − pharmacy billed). Applies to eligible case types with a lead in an unpaid state and no actual paid amount.
- **Missing consumables** (`engine/consumables.py`): "Inventory Item" charge lines with no costed issue. Cost = purchase rate × qty, else 40% of billed. Estimated at **Nizamabad** only; other centres are listed for review.
- "Fully loaded incl. estimates" = Fully loaded − estimates. It is never merged into the actual figures.

## Collections (`engine/collections.py`)
- Collected = Σ receipts from `landing.collections` (duplicates counted once and reported). Still due = Σ `total_due_amt`.
- Tie-out: Σ receipts vs Σ `total_paid` on the visit's bills, tolerance ₹1. Sponsor receipts exist only from Aug-2026.
- s.269ST meter: cash this episode (IP + related OP) vs ₹2,00,000. Amber from ₹1,50,000. Operational warning only.

## Credit (`engine/credit.py`)
- Claim, received and deduction are taken from Insider (`tab_cashless_claims`). Deduction = claim − received, on Closed bills.
- AR ageing buckets run from the bill-finalised date. AR is flagged as aged after 30 days.
- Package economics: rate-card lines before "Package Margin" vs package amount and consumables.

## Decision support (`engine/decision.py`)
- ARPOB = revenue ÷ bed-days. RAG is GREEN when margin and ARPOB are both at target. It is AMBER within 5 points and RED otherwise.
- Max further discount: solved linearly so the visit still meets the target margin and target ARPOB. The pending referral estimate falls with the discount. The result is rounded **down** to the rupee (WHB0010239 gives ₹1,67,874).
- Cash floor: the largest discount before the visit loses money after direct + acquisition.
- Targets (20%, ₹27,500) are configurable **placeholders** until the CFO confirms them.

## Flags (`engine/flags.py`)
- The 10 documented checks, each with a severity, an action, the source table and a confirmed/requires-review status.
- Additional checks: open bill after discharge, receipt tie-out, duplicate receipts, zero revenue, firm unmapped.

## Batch and reconciliation
Dashboard and report totals are the **sum of the same visit-level P&Ls** shown on the Patient P&L screen. The Reconciliation tab re-computes the batch totals with independent SQL and shows any difference.
