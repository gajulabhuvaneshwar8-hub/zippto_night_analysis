# M2 — Unit Economics Summary (Option A Primary, Revised)

Generated from `zippto.duckdb` via `sql/05_unit_economics.sql` and `sql/05b_phase3_corrections.sql`.

## Headline Numbers

- **Night CM/order (all cities, Option A):** ₹-21.52 (total night profit = **₹-631,513.43** across 896 store-nights)
- **Actual store-night profitability (primary):** **141 / 896 (15.74%)** store-nights have actual profit (`SUM(pre-store CM) − ₹2,300`) ≥ ₹0.
- **Simple order-count rule of thumb:** `2,300 ÷ 48.71 = 47.22` orders/store-night (`108 / 896 = 12.05%` overall vs `96 + 28 = 124` using city-specific averages, because 16 Bengaluru store-nights have exactly 47 orders — clearing Bengaluru's `46.57` threshold but missing overall `47.22`).
- **Experiment fee effect (pre-store margin only):** `free_delivery` night orders earn **`₹37.26`** before store cost vs `control` **`₹61.99`** — a gap of **`₹-24.73/order`** (the waived ₹25 delivery fee). Store cost (`₹2,060,800`) is fixed per store-night, so per-order allocation mechanically assigns more fixed cost to the higher-volume group (`free_delivery`: ₹1,105,490.53 vs `control`: ₹955,309.47). Do NOT cite allocated post-store loss % as caused by free delivery.

## Actual Store-Night Profit by City

| city | store_nights | profitable_store_nights | pct_profitable_actual | min_profit_inr | median_profit_inr | mean_profit_inr | max_profit_inr | total_profit_inr |
|---|---|---|---|---|---|---|---|---|
| ALL CITIES | 896 | 141.0 | 15.74 | -2172.24 | -782.49 | -704.81 | 1580.29 | -631513.43 |
| Bengaluru | 224 | 98.0 | 43.75 | -1366.38 | -83.54 | -79.53 | 1580.29 | -17815.72 |
| Mumbai | 224 | 42.0 | 18.75 | -1399.1 | -397.47 | -376.88 | 764.54 | -84421.58 |
| Hyderabad | 224 | 1.0 | 0.45 | -2025.7 | -1204.69 | -1178.11 | 258.34 | -263896.17 |
| Gurugram | 224 | 0.0 | 0.0 | -2172.24 | -1199.81 | -1184.73 | -174.69 | -265379.95 |

## Sensitivities (NOT Observed Results)

- **Equal-per-hour staffing (`₹575/store-hour`):** Assumes fixed store cost is driven evenly by each open hour rather than order volume. Saved in `m2_waterfall_hour_band.csv` and `m2_city_x_night_hour_band.csv`.
- **City fixability simulations (`m2_city_fixability.csv`):** Assumes **constant order volume** when raising delivery fee to ₹25 or AOV to ₹575, and **100% demand transfer** when consolidating from 4 to 2 night-enabled stores per city. See Phase 4 (`m4_*`) for the volume-adjusted fee waiver scenario.
