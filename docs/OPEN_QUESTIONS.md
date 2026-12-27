# Open questions – need business or IT confirmation

These were ambiguous in the specs. The app makes the assumption shown, labels it in the UI where relevant, and keeps it easy to change.

| # | Topic | Assumption used | Who confirms |
|---|---|---|---|
| 1 | Profitability targets | 20% fully loaded margin and ₹27,500 ARPOB, both shown as PLACEHOLDER (editable in Settings) | CFO |
| 2 | Hospital firm per centre | Only Begumpet = SWHPL and Lalbungalow = SMA are documented. The other 4 centres raise a "firm unmapped" flag until they are added in Settings. | Finance |
| 3 | Column names not given in the context file | Pharmacy billed, firm name, item names and purchase rate are looked up from candidate column names. Data health shows which were found. | IT / data team |
| 4 | Group-level target incentives | Removed from the case at the **approved** amount of the incentive line | Finance / referral team |
| 5 | Sponsor deduction | Claim − received, on Closed bills only | RCM |
| 6 | Related OP visits for the cash limit | OP visits within ±7 days of the IP stay | Tax / finance |
| 7 | RAG and max discount | Computed **including** estimates (conservative) | CFO |
| 8 | Copay mismatch | Raised when referral remarks or receipts mention copay but `copay_paid_amount` = 0 (text heuristic) | Billing |
| 9 | Max discount rounding | Rounded down to the rupee (₹1,67,874 vs ₹1,67,875 in the spec) | CFO |
| 10 | Pharmacy return refunds | Expected in `landing.collections` as negative receipts on the return bill. Otherwise these visits fail the receipt tie-out. | Finance |
| 11 | Live database access | Needs `HIMS_DB_PASSWORD` for `read_analytics_user` and `GRANT SELECT ON core.final_table_bill_level` (pending with IT). Not yet verified against live data. | IT |
| 12 | Deployment | `docker-compose.yml` is written but not deployed | Approval needed |
