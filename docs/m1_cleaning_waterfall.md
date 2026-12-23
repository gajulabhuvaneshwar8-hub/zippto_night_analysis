# M1 — Cleaning Waterfall

Generated from `zippto.duckdb` (`sql/02_clean_orders.sql`).

| Step | Stage | Rows Remaining | Rows Removed |
|---:|---|---:|---:|
| 1 | Raw orders.csv rows | 340,249 | 0 |
| 2 | Deduplicate on order_id (after UTC->IST conversion) | 336,547 | 3,702 |
| 3 | Separate refund (-R) rows and attach to base orders | 326,542 | 10,005 |
| 4 | Remove test orders (is_test = true) | 325,642 | 900 |
| 5 | Drop CANCELLED orders (keep DELIVERED only) | 316,981 | 8,661 |
| 6 | Final clean_orders (join refunds & experiment_group) | 316,981 | 0 |

## Q10 Duplicate Breakdown (3,702 removed rows)

- Non-refund, non-test order duplicates: **3,562** (`3,461` DELIVERED + `101` CANCELLED)
- Refund (`-R`) duplicates: **123** (`REFUNDED`)
- Test order duplicates (`is_test = true`): **17** (`16` DELIVERED + `1` CANCELLED)
