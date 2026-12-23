# M1 — Cleaning Waterfall & Planted-Issue Register

Generated directly from `zippto.duckdb` (`sql/02_clean_orders.sql` & `sql/03_phase1_alternatives.sql`) by `scripts/upgrade_dq_ue_q.py`.

## Cleaning Waterfall

| Step | Stage | Rows Remaining | Rows Removed |
|---:|---|---:|---:|
| 1 | Raw orders.csv rows | 340,249 | 0 |
| 2 | Deduplicate on order_id (after UTC->IST conversion) | 336,547 | 3,702 |
| 3 | Separate refund (-R) rows and attach to base orders | 326,542 | 10,005 |
| 4 | Remove test orders (is_test = true) | 325,642 | 900 |
| 5 | Drop CANCELLED orders (keep DELIVERED only) | 316,981 | 8,661 |
| 6 | Final clean_orders (join refunds & experiment_group) | 316,981 | 0 |

**Waterfall balance check:** `340,249 − 3,702 − 10,005 − 900 − 8,661 = 316,981` (matches `clean_orders = 316,981`, `0` fan-out duplicates).

## Q10 Duplicate Breakdown (`3,702` removed rows)

- Non-refund, non-test order duplicates: **`3,562`** (`3,461` DELIVERED + `101` CANCELLED)
- Refund (`-R`) duplicates: **`123`** (`REFUNDED`)
- Test order duplicates (`is_test = true`): **`17`** (`16` DELIVERED + `1` CANCELLED)

## Planted-Issue Register

| Issue | Detection Rule | Rows Flagged | Action Taken | Downstream Impact (orders / ₹ / metric shift) | Sensitivity vs Alternative Rule |
|---|---|---|---|---|---|
| Mixed UTC & IST timestamps (`Q11`) | `RIGHT(created_at, 1) = 'Z'` vs `source_system = 'legacy_pos'` | `102,224` (`30.04%`) | Add `+330 min` (`+05:30`) to UTC rows; preserve `created_at_raw` | Hourly pattern correlation jumps `−0.0488 → 0.9993`; prevents misclassifying night/day & launch cutoff | Raw hour-of-day mixes UTC into IST, corrupting night share, Q3–Q9, and Q12 |
| Cross-system & spelling duplicates (`Q10`) | `COUNT(*) > 1` on `order_id` (`0s` IST gap verified across all `3,702` pairs) | `3,702` extra rows | Keep 1 row: prefer `app` > `legacy_pos`, then canonical city | Prevents overcounting `3,461` delivered orders & double-counting `123` refunds (`₹40,235.69`) | Exact full-row dedupe removes only `1,133`; dedupe on `(order_id, raw created_at)` removes `2,155` (leaves `1,547` pairs) |
| Duplicate `-R` refund rows | `RIGHT(order_id, 2) = '-R'` in `audit_removed_duplicates` | `123` (`10,128 → 10,005`) | Deduplicate before joining onto base order | Removes **`₹40,235.69`** in double-counted refunds | Skipping `-R` dedupe inflates refund rate & reduces net GMV by `₹40,235.69` |
| Refund rows as separate negative rows | `RIGHT(order_id, 2) = '-R'`, `status = 'REFUNDED'`, `gmv < 0` | `10,005` unique (`0` orphans) | Separate & attach `refund_amount = ABS(gmv)` onto base `DELIVERED` order | Keeps 1 row per delivered order (`316,981`); `avg GMV/order = ₹566.69` | Counting `-R` rows as orders yields `326,986` rows and lowers avg GMV/row to `₹539.03` |
| `+6 hour` refund timestamp lag | `DATE_DIFF('minute', base_ordered_at_ist, refund_at_ist)` | `10,005` (min=p50=max=`360` min) | Refunds inherit original order's night/day, week, city & `since_launch` | Fixes **`4,303`** night/day flips (`43.0%`) & **`33`** launch-boundary flips | Using refund row's own timestamp misattributes nearly half of refunds across night/day |
| Test / QA orders | `is_test = true` (exact match with `order_id` `T*`, `C_TEST_QA`, `gmv = ₹1`) | `900` unique (`870` delivered) | Exclude before building `clean_orders` | Prevents `870` ₹1 QA orders from depressing AOV & adding bogus rows | Keeping test orders inflates delivered count to `317,851` |
| Cancelled orders | `status = 'CANCELLED'` (`delivered_minutes IS NULL`) | `8,661` unique | Exclude from delivered analysis table | Matches `questions.md` definition (delivered orders only) | Including cancelled orders breaks SLA & unit-cost metrics (no delivery time) |
| City spelling & whitespace variants | `COUNT(DISTINCT city)` before vs after `LOWER(TRIM(city))` mapping | `13` raw variants → `4` canonical | Map all variants (incl. `'bengaluru '`, `'hyderabad '`, `'BLR'`, `'Bombay'`, `'Gurgaon'`, `'Hyd'`) | Prevents fragmented city totals in Q2, Q7 & dashboard (`0` unmapped, `0` store mismatches) | Without trimming/mapping, Bengaluru splits into 4 labels and Hyderabad into 3 |
| On-time SLA tie edge (`Q5`) | `delivered_minutes = promised_minutes` | `2,539` night / `15,823` day ties | Primary uses `<=` ('within promised minutes') | Night `80.31%`, Day `66.58%` | Strict `<` drops Night to `71.66%` (`−8.65 pp`) and Day to `55.62%` (`−10.96 pp`) |
