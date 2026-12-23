# Zippto Night Owl — 12 Questions Answer Table (M3)

All answers derived from `clean_orders` in `zippto.duckdb` (except Q10 audit table & Q11 raw table). Q1, Q6, Q7, Q11, and Q12 cross-checked via independent SQL queries in `sql/verify_independent.sql`.

| ID | Question | Answer | File | Assumptions |
|---|---|---|---|---|
| Q1 | Delivered orders after cleaning (all 16 weeks) | 316,981 | `sql/q01.sql` | Deduplicated on order_id after UTC->IST; excludes -R refunds, test orders, and CANCELLED. Verified by V_Q1. |
| Q2 | Net GMV (GMV - refunds) by city since launch, ranked | 1. Bengaluru: ₹32,123,771.74; 2. Mumbai: ₹29,164,027.49; 3. Gurugram: ₹17,017,372.66; 4. Hyderabad: ₹16,815,852.52 | `sql/q02.sql` | Since launch = >= 2026-09-28 00:00 IST. Refunds inherit original order's date/city (fixes +360 min lag). |
| Q3 | Share of orders since launch that are night orders (%) | 16.89% (29,343 / 173,726) | `sql/q03.sql` | Night = 00:00-04:00 IST. Total/total ratio. |
| Q4 | Average order value (GMV) night vs day since launch | Night: ₹475.08 | Day: ₹575.30 | `sql/q04.sql` | Uses gross GMV (not net GMV). |
| Q5 | On-time % (night vs day since launch) | Night: 80.31% | Day: 66.58% (strict '<': Night 71.66%, Day 55.62%) | `sql/q05.sql` | Primary uses <= promised_minutes. Exact ties: 2,539 night, 15,823 day. |
| Q6 | Contribution margin per order, night vs day since launch | Option A (primary): Night ₹-21.52 | Day ₹97.17 (Opt B: ₹-24.36 / ₹94.88; Opt C: ₹-34.44 / ₹86.76) | `sql/q06.sql` | Cost-sheet literal primary (no refund deduction). Night store cost = 896 store-nights x ₹2,300 = ₹2,060,800 (₹70.23/order). Verified by V_Q6. |
| Q7 | City with most negative contribution margin per night order | Hyderabad (Opt A: ₹-52.14; Opt B: ₹-54.67; Opt C: ₹-63.64) | `sql/q07.sql` | Each city has 4 night-enabled stores x 56 nights = 224 store-nights (₹515,200). Note: Hyderabad (₹-52.14) vs Gurugram (₹-50.65) differs by only ₹1.49/order; the main driver is store cost per order (Hyderabad ₹101.80 vs Bengaluru ₹51.16). Verified by V_Q7. |
| Q8 | Night repeat rate (% with >=2 night orders since launch) | 85.72% (7,687 / 8,968) [Sensitivity — 2+ orders of ANY kind since launch: 97.97% (8,786 / 8,968)] | `sql/q08.sql` | Delivered night orders >= 2026-09-28 00:00 IST. |
| Q9 | Refund rate (refunded GMV / GMV), night vs day since launch | Night: 2.72% | Day: 1.81% | `sql/q09.sql` | Total/total. Refunds inherited original order's night/day flag. |
| Q10 | Duplicate order rows removed | 3,702 (3,562 non-refund non-test + 123 refund -R + 17 test) | `sql/q10.sql` | Deduplicated on order_id after UTC->IST conversion. Tie-breaker: app > legacy_pos, then canonical city. |
| Q11 | Raw rows with UTC timestamps | 102,224 (30.04% of 340,249) | `sql/q11.sql` | Measured on raw_orders before any cleaning (strings ending in 'Z'). Verified by V_Q11. |
| Q12 | Night orders per assigned user (free_delivery vs control) & % lift | free_delivery: 0.746706 (15,754 / 21,098) | control: 0.650129 (13,589 / 20,902) | Lift: +14.85% | `sql/q12.sql` | ITT denominator = all 42,000 assigned users including zero-order users. Verified by V_Q12. |
