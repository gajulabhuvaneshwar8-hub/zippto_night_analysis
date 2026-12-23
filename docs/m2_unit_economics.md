# M2 — Unit Economics Summary (Option A Primary, Reconciled)

Generated from `zippto.duckdb` (`sql/04_store_night_calendar.sql`, `sql/05_unit_economics.sql`, `sql/05b_phase3_corrections.sql`) and reconciled to `app/data/*.parquet` within `₹0.01`.

## 1. Per-Order Contribution Margin Bridge (Since Launch, Option A)

| period | orders | avg_gmv | avg_discount | goods_margin_22pct | avg_fee | net_revenue | rider_cost | packaging_cost | cm_before_store | fixed_store_cost_alloc | net_cm_after_store | total_profit_inr |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Night (00:00–04:00 IST) | 29343 | 475.08 | 10.84 | 102.13 | 11.58 | 113.71 | 58.0 | 7.0 | 48.71 | 70.23 | -21.52 | -631513.43 |
| Day (06:00–24:00 IST) | 144383 | 575.3 | 11.73 | 123.99 | 15.0 | 138.99 | 34.81 | 7.0 | 97.17 | 0.0 | 97.17 | 14030313.76 |

- **Zero double-counting check:** `SUM(night_store_cost_allocated) = ₹2,060,800.00` == `896 store-nights × ₹2,300.00` (`0` zero-order store-nights; min `10`, max `66` orders/store-night). Order-level rider cost joins strictly 1:1 on `hour_ist` (`cost_rider_by_hour.csv`).
- **Experiment fee effect (pre-store margin only):** `free_delivery` earns **`₹37.26/order`** before store cost vs `control` **`₹61.99/order`** (gap **`₹-24.73/order`**, the waived ₹25 fee). Fixed store cost allocated per order mechanically assigns more fixed cost to the higher-volume arm (`free_delivery`: `₹1,105,490.53` vs `control`: `₹955,309.47`). **Do NOT attribute allocated post-store loss % to free delivery.**

## 2. Actual Store-Night P&L (Primary — Separate from Per-Order Averages)

| city | store_nights | profitable_store_nights | pct_profitable_actual | min_profit_inr | median_profit_inr | mean_profit_inr | max_profit_inr | total_profit_inr |
|---|---|---|---|---|---|---|---|---|
| ALL CITIES | 896 | 141.0 | 15.74 | -2172.24 | -782.49 | -704.81 | 1580.29 | -631513.43 |
| Bengaluru | 224 | 98.0 | 43.75 | -1366.38 | -83.54 | -79.53 | 1580.29 | -17815.72 |
| Mumbai | 224 | 42.0 | 18.75 | -1399.1 | -397.47 | -376.88 | 764.54 | -84421.58 |
| Hyderabad | 224 | 1.0 | 0.45 | -2025.7 | -1204.69 | -1178.11 | 258.34 | -263896.17 |
| Gurugram | 224 | 0.0 | 0.0 | -2172.24 | -1199.81 | -1184.73 | -174.69 | -265379.95 |

- **Primary break-even metric:** **`141 / 896 (15.74%)`** store-nights achieved actual profit (`SUM(pre-store CM) − ₹2,300 ≥ 0`).
- **Simple rule of thumb:** `₹2,300 ÷ ₹48.71 = 47.22` orders/store-night (`108/896 = 12.05%` overall vs `96+28 = 124` by city because 16 Bengaluru store-nights had exactly 47 orders, clearing Bengaluru's `46.57` threshold while missing overall `47.22`).

## 3. Break-Even Orders per Store-Night by City

| city | cm_before_store | breakeven_orders_per_store_night | store_nights | median_orders | mean_orders | max_orders | pct_store_nights_clearing_be |
|---|---|---|---|---|---|---|---|
| ALL CITIES | 48.71 | 47.22 | 896 | 31.0 | 32.75 | 66 | 12.05 |
| Hyderabad | 49.65 | 46.32 | 224 | 22.5 | 22.59 | 34 | 0.0 |
| Bengaluru | 49.39 | 46.57 | 224 | 45.0 | 44.96 | 66 | 42.86 |
| Mumbai | 48.01 | 47.91 | 224 | 40.0 | 40.06 | 61 | 12.5 |
| Gurugram | 47.68 | 48.23 | 224 | 23.0 | 23.39 | 35 | 0.0 |

## 4. Hour-Band Slicing Warning & Sensitivities (NOT Observed Results)

> **Warning — slicing fixed full-night costs by hour band:** `₹2,300/store-night` is incurred for opening the store for the entire `00:00–04:00 IST` window. Per-order equal allocation (`~₹70/order`) hides late-hour volume drop-off, whereas equal-per-hour allocation (`₹575/store-hour`) is a *staffing-elasticity sensitivity*, not an observed invoice.

| hour_band | orders | avg_gmv | avg_delivery_fee | cm_before_store | cm_after_store_per_order_alloc | cm_after_store_equal_hr_alloc |
|---|---|---|---|---|---|---|
| 00-01 | 12281 | 475.64 | 11.56 | 48.85 | -21.24 | 6.9 |
| 01-02 | 8796 | 473.46 | 11.44 | 48.2 | -21.84 | -10.38 |
| 02-03 | 5303 | 475.11 | 11.83 | 48.93 | -21.55 | -48.22 |
| 03-04 | 2963 | 477.45 | 11.59 | 49.24 | -21.68 | -124.64 |

## 5. 2D Sensitivity: Delivery Fee × Orders / Store-Night (AOV ₹475.08, Store Cost ₹2,300)

| delivery_fee | 25_ord_sn | 32.75_ord_sn | 40_ord_sn | 48_ord_sn | 55_ord_sn |
|---|---|---|---|---|---|
| ₹0 | -54.87 | -33.1 | -20.37 | -10.78 | -4.69 |
| ₹15 | -39.87 | -18.1 | -5.37 | 4.22 | 10.31 |
| ₹25 | -29.87 | -8.1 | 4.63 | 14.22 | 20.31 |
| ₹35 | -19.87 | 1.9 | 14.63 | 24.22 | 30.31 |

- **City fixability note:** `m2_city_fixability.csv` assumes **constant volume** when raising fee to ₹25 or AOV to ₹575, and **100% demand transfer** when consolidating 4→2 stores. For the volume-adjusted counterfactual with 95% CIs, see Phase 4 (`docs/m4_drop_waiver_city_ci_and_pooled.csv`).
