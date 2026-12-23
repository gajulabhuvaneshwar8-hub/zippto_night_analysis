# Zippto Night Owl — 12 Business Questions Answer Table (`M3`)

Audited word-for-word against `data/questions.md`. All numeric values synced from `docs/answers_table.csv` (byte-identical to `app/data/answers_table.csv`).

| Q# | Primary Answer | Exact Definition | Grain & Filters / Timezone | Source SQL | Reconciliation Note |
|---|---|---|---|---|---|
| **Q1** | 316,981 | Delivered orders (`status='DELIVERED'`, deduped on `order_id` post-IST, non-test, excl. `-R`) | All 16 weeks (`2026-08-03..2026-11-22 IST`), order grain | `sql/q01.sql` | Exact match: `verify_independent.sql` (`V_Q1`) & dashboard |
| **Q2** | 1. Bengaluru: ₹32,123,771.74; 2. Mumbai: ₹29,164,027.49; 3. Gurugram: ₹17,017,372.66; 4. Hyderabad: ₹16,815,852.52 | `SUM(gmv - refund_amount)` ranked DESC by canonical `city` | Since launch (`>= 2026-09-28 00:00 IST`), delivered orders; refunds inherit original order time | `sql/q02.sql` | Matches `app/data/order_economics.parquet` & dashboard |
| **Q3** | 16.89% (29,343 / 173,726) | `100 * COUNT(is_night) / COUNT(*)` (total/total) | Since launch IST; Night = `00:00–04:00 IST` (`hour_ist IN 0..3`) | `sql/q03.sql` | Matches dashboard default filter |
| **Q4** | Night: ₹475.08 | Day: ₹575.30 | `SUM(gmv) / COUNT(*)` (gross GMV, NOT net GMV) | Since launch IST, grouped by `is_night` | `sql/q04.sql` | Matches dashboard |
| **Q5** | Night: 80.31% | Day: 66.58% (strict '<': Night 71.66%, Day 55.62%) | `100 * COUNT(delivered_minutes <= promised_minutes) / COUNT(*)` | Since launch IST, grouped by `is_night`; `<` sensitivity in footnote (`2,539` night / `15,823` day ties) | `sql/q05.sql` | Matches dashboard |
| **Q6** | Option A (primary): Night ₹-21.52 | Day ₹97.17 (Opt B: ₹-24.36 / ₹94.88; Opt C: ₹-34.44 / ₹86.76) | `[0.22*(gmv-discount)+fee - rider - 7 - store_cost]/orders` (Opt A primary) | Since launch IST; `896` store-nights × `₹2,300` = `₹2,060,800`; Opt B/C sensitivities shown | `sql/q06.sql` | Exact match: `V_Q6` & dashboard |
| **Q7** | Hyderabad (Opt A: ₹-52.14; Opt B: ₹-54.67; Opt C: ₹-63.64) | City with lowest night `cm_opt_a / night_orders` | Since launch IST, night only; `224` store-nights × `₹2,300` = `₹515,200`/city; Hyd vs Gur gap = `₹1.49` | `sql/q07.sql` | Exact match: `V_Q7` & dashboard |
| **Q8** | 85.72% (7,687 / 8,968) [Sensitivity — 2+ orders of ANY kind since launch: 97.97% (8,786 / 8,968)] | `100 * COUNT(cust with >=2 night orders) / COUNT(cust with >=1 night order)` | Since launch IST, customer grain; sensitivity: `>=2` orders of *any* kind = `97.97%` | `sql/q08.sql` | Matches dashboard default repeat rate |
| **Q9** | Night: 2.72% | Day: 1.81% | `100 * SUM(refund_amount) / SUM(gmv)` (total/total) | Since launch IST; refunds inherit original order `is_night` (fixes `+360 min` lag) | `sql/q09.sql` | Matches dashboard |
| **Q10** | 3,702 (3,562 non-refund non-test + 123 refund -R + 17 test) | Duplicate rows removed on `order_id` AFTER UTC→IST (`app > legacy_pos`, canonical city) | All raw rows (`340,249`); breakdown `3,562` order + `123` `-R` refund + `17` test | `sql/q10.sql` | Stored in `audit_summary.json` (self-consistency check in app) |
| **Q11** | 102,224 (30.04% of 340,249) | Raw rows with `RIGHT(created_at, 1) = 'Z'` | `raw_orders` BEFORE any cleaning/dedupe (`340,249` raw rows) | `sql/q11.sql` | Exact match: `01_q11_utc_count.sql` & `V_Q11` |
| **Q12** | free_delivery: 0.746706 (15,754 / 21,098) | control: 0.650129 (13,589 / 20,902) | Lift: +14.85% | `night_orders / assigned_users` per group & `% lift` vs control (ITT) | Since launch IST; denominator = all `42,000` assigned users (`21,098` free / `20,902` ctrl) | `sql/q12.sql` | Exact match: `V_Q12` & dashboard Experiment tab |

**Definitional ambiguity footnotes:**
- **Q5 (`<=` vs `<`):** Primary uses `<=` (`80.31%` night / `66.58%` day). Strict `<` gives `71.66%` / `55.62%`.
- **Q6 (refunds in margin):** Primary Option A follows `cost_sheet.json` literally. Option B (`−22%` of refund) gives `₹−24.36` / `₹94.88`; Option C (`−100%` of refund) gives `₹−34.44` / `₹86.76`.
- **Q8 (repeat definition):** Primary counts `≥2 night orders` (`85.72%`). Any-order sensitivity (`≥2 orders of any kind`) gives `97.97%`.
- **Q10 (duplicate scope):** Headline counts all `3,702` duplicate rows on `order_id` (`3,562` non-refund non-test + `123` refund `-R` + `17` test).
