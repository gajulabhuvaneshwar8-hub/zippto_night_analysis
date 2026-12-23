# Zippto Night Owl dataset (v1.1)

India AI Open, Round 2, Data Analyst (Build). Raw files in this directory are **never modified** by the pipeline.
`data/orders.csv` is excluded from Git via `.gitignore` (place the unzipped archive here to rebuild from scratch).

## Files, Row Counts & SHA-256 Checksums

| File | Rows | Columns / Format | Size (bytes) | SHA-256 (first 16 hex) |
|---|---:|---|---:|---|
| `cost_rider_by_hour.csv` | 24 | hour, rider_cost_per_order | 208 | `4f8ba6517b8b0ee5` |
| `cost_sheet.json` | 1 doc | `gross_margin_on_goods`, `packaging_cost_per_order`, `night_store_cost_per_store_per_night_inr`, `notes` | 324 | `fc6edd8559a59e51` |
| `customers.csv` | 42,000 | customer_id, city, signup_date | 1,172,579 | `27f8a912c8571584` |
| `experiment_assignment.csv` | 42,000 | customer_id, experiment_group, assigned_at | 1,260,629 | `93f293de82d980d7` |
| `orders.csv` | 340,249 | order_id, customer_id, store_id, rider_id, city, created_at, source_system, status, gmv, discount, delivery_fee, promo_code, promised_minutes, delivered_minutes, is_test | 36,922,116 | `edc4f4fe34450a06` |
| `questions.md` | — | Markdown brief (12 questions) | 1,811 | `182127572eda790d` |
| `riders.csv` | 240 | rider_id, city | 4,094 | `08f1467ad0ae74eb` |
| `stores.csv` | 28 | store_id, city, night_enabled | 628 | `1cb786716e2d85a6` |

## Raw-Data Placement
1. Download the official **Zippto Night Owl v1.1** archive from the hackathon portal.
2. Extract all files into `data/` so `data/orders.csv` sits alongside the dimension files.
3. Verify the `orders.csv` SHA-256 prefix matches the table above, then run `python scripts/run_all.py`.

*(Original dataset note: v1.1 adds `questions.md` and this README; data files are unchanged from v1.)*
