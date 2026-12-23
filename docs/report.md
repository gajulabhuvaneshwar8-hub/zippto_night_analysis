# Zippto Night Owl — Analysis Report

**Prepared for:** Zippto Night Owl Hackathon (Round 2 — Data Analyst)  
**Dashboard:** `[DEPLOYED_STREAMLIT_URL_PLACEHOLDER]` *(main file: `app/streamlit_app.py`, Python 3.11)*  
**Single Source of Truth:** `clean_orders` / `order_economics` in `zippto.duckdb` (exported to `app/data/order_economics.parquet`).

---

## 1. Executive Summary

Zippto launched midnight–4 AM delivery in Week 9 (`2026-09-28 00:00 IST`) across Bengaluru, Mumbai, Gurugram, and Hyderabad, waiving the ₹25 delivery fee for half of users (`21,098` `free_delivery` vs `20,902` `control`).

- **Recommendation:** **Keep night delivery with conditions** — end the ₹25 free-delivery waiver immediately, keep Bengaluru (profitable at ₹25), monitor Mumbai (about break-even, uncertain), and run a 4-week consolidation pilot (**`4 → 2` per city; `8 → 4` total** across Hyderabad & Gurugram) with an explicit stop rule.
- **Why:** Free delivery destroys **₹−12.48/user** in night pre-store margin (`−30.96%`), fails to raise conversion (`p = 0.377`), and its order lift decayed from **+36.57%** (Week 9) to **−0.03%** (Week 16). Fixed store costs (`₹2,060,800` across 896 store-nights) make low-volume 4-store cities (Hyderabad, Gurugram) deeply unprofitable.

---

## 2. Data Quality Log (`M1`)

Raw `orders.csv` contains **340,249 rows** spanning `2026-08-03 06:00:31` to `2026-11-23 05:03:47` IST (36 late refund rows spill into 23 Nov; all delivered orders cover exactly 16 full weeks ending `2026-11-22 23:59:33` IST).

### Cleaning Waterfall (`sql/02_clean_orders.sql`)

| Step | Stage | Rows Remaining | Rows Removed |
|---:|---|---:|---:|
| 1 | Raw `orders.csv` rows | 340,249 | 0 |
| 2 | Deduplicate on `order_id` (after UTC→IST conversion) | 336,547 | 3,702 |
| 3 | Separate refund (`-R`) rows and attach to base orders | 326,542 | 10,005 |
| 4 | Remove test orders (`is_test = true`, `C_TEST_QA`, ₹1) | 325,642 | 900 |
| 5 | Drop `CANCELLED` orders (keep `DELIVERED` only) | 316,981 | 8,661 |
| 6 | **Final `clean_orders`** (join refunds & `experiment_group`) | **316,981** | 0 |

### Key Data-Quality Findings

- **Mixed timezones (`Q11`):** **`102,224` raw rows (`30.04%`)** end in `'Z'` (UTC, `source_system = 'legacy_pos'`), while `238,025` rows are naive IST (`app`). Hourly order-share correlation between `app` and `legacy_pos` jumps from **`−0.0488`** (raw) to **`0.9993`** after adding `+05:30` to UTC rows.
- **Duplicates (`Q10`):** **`3,702` duplicate rows removed** (all 3,702 pairs have a **0-second gap** after UTC→IST conversion, and 0 differences in canonical city, GMV, status, or `delivered_minutes`). Tie-breaker: prefer `app` over `legacy_pos`, then canonical-cased city.
  - Non-refund, non-test order duplicates: **`3,562`** (`3,461` DELIVERED + `101` CANCELLED)
  - Refund (`-R`) duplicates: **`123`** *(skipping dedupe double-counts `₹40,235.69` in refunds)*
  - Test order duplicates: **`17`** (`16` DELIVERED + `1` CANCELLED)
  - *Alternative check:* Exact full-row dedupe removes only `1,133` rows; deduping on `(order_id, raw created_at)` before IST removes only `2,155` rows (leaves `1,547` cross-system duplicates).
- **Refunds & the +6-hour (+360 min) lag:** All **`10,005`** deduplicated refund rows match a `DELIVERED` base order (**`0` orphans**, correcting the brief's "~16 orphan" note). Every single refund row is stamped **exactly 360 minutes (+6 hours)** after its base order (`min = p50 = max = 360`). Using the refund row's own timestamp would flip **4,303 refunds (43.0%)** between night and day and **33** across the launch boundary. Therefore, `refund_amount` (positive INR) is attached to the original order and inherits its night/day, week, city, and `since_launch` status.
- **Referential integrity & cities:** 13 raw city spellings (including trailing spaces on `'bengaluru '` and `'hyderabad '`) map cleanly to the 4 canonical cities with `0` unmapped rows and `0` city mismatches across order, store, customer, and rider tables. `0` non-test orders lack a customer, store, rider, or experiment group.
- **On-time threshold sensitivity (`Q5`):** Primary uses `delivered_minutes <= promised_minutes` (Night `80.31%`, Day `66.58%`). Using strict `<` drops on-time % to Night `71.66%` and Day `55.62%` due to `2,539` night and `15,823` day exact ties.

---

## 3. Margin Method & Unit Economics (`M2`)

### Formula (Option A — Primary, Cost-Sheet Literal)

$$\text{Net Revenue} = 0.22 \times (\text{GMV} - \text{Discount}) + \text{Delivery Fee}$$

$$\text{CM}_{\text{before store}} = \text{Net Revenue} - \text{Rider Cost}(\text{hour IST}) - ₹7\text{ packaging}$$

$$\text{CM}_{\text{after store}} = \text{CM}_{\text{before store}} - \frac{₹2,300}{\text{orders in that store-night}}$$

- Rider cost (`cost_rider_by_hour.csv`): `₹58` (hours 0–3), `₹42` (hours 4–5, 22–23), `₹34` (hours 6–21).
- **Store-night calendar (`sql/04_store_night_calendar.sql`):** `16` night-enabled stores × `56` nights (`2026-09-28` to `2026-11-22`) = **`896` store-nights** × `₹2,300` = **`₹2,060,800.00`** total (`0` zero-order store-nights; min `10`, max `66` orders/store-night). Spread across `29,343` night orders = **`₹70.23/order`**.

### Refund-Treatment Sensitivity (Options A, B, C)

| Scope | Orders | Option A (Primary: literal) | Option B (−22% of refund) | Option C (−100% of refund) |
|---|---:|---:|---:|---:|
| Night (all cities) | 29,343 | **₹−21.52** | ₹−24.36 | ₹−34.44 |
| Day (all cities) | 144,383 | **₹97.17** | ₹94.88 | ₹86.76 |
| Hyderabad (Night) | 5,061 | **₹−52.14** | ₹−54.67 | ₹−63.64 |
| Gurugram (Night) | 5,239 | **₹−50.65** | ₹−53.49 | ₹−63.53 |
| Mumbai (Night) | 8,973 | **₹−9.41** | ₹−12.34 | ₹−22.73 |
| Bengaluru (Night) | 10,070 | **₹−1.77** | ₹−4.69 | ₹−15.06 |

The night-vs-day conclusion and city ranking do **not** change under Options A, B, or C.

### Actual Store-Night Profit (Primary Break-Even Metric)

| City | Store-Nights | Profitable (≥₹0) | % Profitable | Median Profit | Total Profit |
|---|---:|---:|---:|---:|---:|
| **All cities** | 896 | **141** | **15.74%** | ₹−782.49 | ₹−631,513.43 |
| Bengaluru | 224 | 98 | 43.75% | ₹−83.54 | ₹−17,815.72 |
| Mumbai | 224 | 42 | 18.75% | ₹−397.47 | ₹−84,421.58 |
| Hyderabad | 224 | 1 | 0.45% | ₹−1,204.69 | ₹−263,896.17 |
| Gurugram | 224 | 0 | 0.00% | ₹−1,199.81 | ₹−265,379.95 |

*Rule of thumb:* `₹2,300 ÷ ₹48.71 = 47.22` orders/store-night (`108/896 = 12.05%` overall vs `96 + 28 = 124` by city because `16` Bengaluru store-nights have exactly `47` orders).

### Real Night Order Worked by Hand (`O0166707`)

- Store `SHYD03` (Hyderabad) · `2026-09-28 00:10:43` IST · `control` · promo `NIGHT15` · no refund
- `GMV = ₹601.18`, `Discount = ₹75.00`, `Delivery fee = ₹25.00`
- Goods margin: `0.22 × (601.18 − 75.00) = ₹115.7596`
- Net revenue: `₹115.7596 + ₹25.00 = ₹140.7596`
- Less rider (`₹58.00`) & packaging (`₹7.00`): **CM before store = `₹75.7596`**
- Less store cost (`SHYD03` had `26` orders on `2026-09-28`): `₹2,300 ÷ 26 = ₹88.4615`
- **Final CM (Option A): `₹−12.7019`**

---

## 4. The 12 Business Questions (`M3`)

Full table with assumptions: [answers_table.md](answers_table.md). Q1, Q6, Q7, Q11, and Q12 were verified with second independent SQL queries in `sql/verify_independent.sql` (all exact matches).

| ID | Question | Answer | Query |
|---|---|---|---|
| Q1 | Delivered orders (all 16 weeks) | `316,981` | `sql/q01.sql` |
| Q2 | Net GMV by city since launch (ranked) | 1. Bengaluru ₹32,123,771.74; 2. Mumbai ₹29,164,027.49; 3. Gurugram ₹17,017,372.66; 4. Hyderabad ₹16,815,852.52 | `sql/q02.sql` |
| Q3 | Night share of orders since launch | `16.89%` (`29,343 / 173,726`) | `sql/q03.sql` |
| Q4 | AOV (GMV), night vs day | Night: `₹475.08` \| Day: `₹575.30` | `sql/q04.sql` |
| Q5 | On-time % (`<= promised_minutes`) | Night: `80.31%` \| Day: `66.58%` (strict `<`: `71.66%` / `55.62%`) | `sql/q05.sql` |
| Q6 | Contribution margin/order (Opt A primary) | Night: `₹−21.52` \| Day: `₹97.17` (Opt B: `−24.36`/`94.88`; Opt C: `−34.44`/`86.76`) | `sql/q06.sql` |
| Q7 | Worst city by night CM/order | `Hyderabad` (`₹−52.14` Opt A; Gurugram `₹−50.65`, gap `₹1.49/order`) | `sql/q07.sql` |
| Q8 | Night repeat rate (≥2 night orders) | `85.72%` (`7,687 / 8,968`) [Any-order sensitivity: `97.97%`] | `sql/q08.sql` |
| Q9 | Refund rate (refund GMV / GMV) | Night: `2.72%` \| Day: `1.81%` | `sql/q09.sql` |
| Q10 | Duplicate rows removed | `3,702` (`3,562` non-refund non-test + `123` refund `-R` + `17` test) | `sql/q10.sql` |
| Q11 | Raw UTC timestamp rows | `102,224` (`30.04%` of `340,249`) | `sql/q11.sql` |
| Q12 | Night orders/assigned user & lift | `free_delivery`: `0.746706` \| `control`: `0.650129` \| Lift: `+14.85%` | `sql/q12.sql` |

---

## 5. Free-Delivery Experiment Readout (`M4`)

Evaluated on **all 42,000 assigned users** (ITT, including zero-order users).

- **SRM check:** `21,098` `free_delivery` (50.23%) vs `20,902` `control` (49.77%), `chi2 = 0.9147`, **`p = 0.3389`** → PASS.
- **Pre-launch balance (Weeks 1–8):** Orders/user (`p = 0.8257`, `SMD = −0.0021`), GMV/user (`p = 0.5337`, `SMD = −0.0061`), pre-store margin/user (`p = 0.4845`, `SMD = −0.0068`), AOV (`p = 0.1381`, `SMD = −0.0078`), and city mix (`p = 0.4925`) all balanced. **Minor flag:** `tenure_days` differed by `−2.95` days (`253.62` vs `256.57`, `p = 0.0088`, **`SMD = −0.0255`** — well below `|SMD| < 0.05`).

### Effects (`free_delivery` vs `control`, 5,000-rep Bootstrap 95% CI)

| Metric | Free Delivery | Control | Diff (95% CI) | % Lift | p-value |
|---|---:|---:|---:|---:|---:|
| Conversion (≥1 night order) | 21.53% | 21.18% | +0.35 pp `[-0.43, +1.14]` | +1.67% | `0.3773` (NS) |
| Night orders / assigned user | 0.7467 | 0.6501 | +0.0966 `[+0.0664, +0.1251]` | **+14.85%** | `1.66e-10` |
| **Night pre-store margin / user** | **₹27.82** | **₹40.30** | **₹−12.48** `[-14.18, -10.79]` | **−30.96%** | `5.50e-48` |
| Day orders / user (cannibalisation) | 3.4539 | 3.4213 | +0.0326 `[-0.0256, +0.0915]` | +0.95% | `0.2752` (NS) |
| Total (night+day) margin / user | ₹364.37 | ₹371.84 | **₹−7.47** `[-13.76, -1.01]` | **−2.01%** | `0.0204` |
| Night AOV (conditional on ordering) | ₹475.54 | ₹474.54 | +₹0.99 `[-4.07, +6.17]` | +0.21% | `0.7072` (NS) |

*Note: Conditional pre-store margin/order (`₹37.26` vs `₹61.99`, diff `₹−24.73`) is descriptive only (mechanically reflects the waived ₹25 fee); margin per assigned user is the causal headline.*

### OLS Robustness Check (HC3 Robust SEs, `n = 42,000`)

Adjusting for `tenure_days`, `pre_gmv`, and `C(city)` leaves the group effect virtually unchanged:
- **Night pre-store margin / user:** `₹−12.477` (unadjusted) vs **`₹−12.476`** (adjusted, `p = 4.57e-48`).
- **Night orders / user:** `+0.09658` (unadjusted) vs **`+0.09688`** (adjusted, `p = 1.47e-10`).

### Novelty & Steady-State Counterfactual

![Weekly lift in night orders per assigned user](m4_weekly_lift.png)

- Weekly lift decays linearly at **`−4.26 pp/week` (`r = −0.902`, `p = 0.0022`)**, from **`+36.57%`** (Week 9) to **`+7.47%`** (Week 15, `p = 0.062`) and **`−0.03%`** (Week 16, `p = 0.994`).
- **8-week counterfactual (conservative):** 100% control loses **`₹−368,266`** vs actual **`₹−631,513`** vs 100% free delivery **`₹−892,316`** (gap: **`−₹524,050`**).
- **Steady-state counterfactual (Weeks 15–16 × 4 run-rate):** Order lift is **`+3.67%` (95% CI `[−2.30%, +9.63%]`, `p = 0.229`, NS)**; 100% free delivery loses **`₹672,204` more** per 8 weeks than 100% control (95% CI **`[−₹779,208, −₹565,200]`**).
- **Drop-the-waiver by city (pooled `−6.94%` drop; city × group interaction `p = 0.321`):** Bengaluru **`+₹64,199` (`+₹6.85/order`, Holm `p_orders = 0.0113`, `p_margin = 7.19e-18`)** profitable; Mumbai **`+₹1,930` (`+₹0.23/order`, Holm `p_orders = 8.0e-5`, `p_margin = 9.15e-15`)** *about break-even, uncertain* (city-specific `−₹6,086`, 95% CI `[−₹35,844, +₹25,605]`); Hyderabad **`−₹217,190`** (Holm `p_orders = 0.0558`, `p_margin = 7.02e-12`) and Gurugram **`−₹217,430`** (Holm `p_orders = 0.00044`, `p_margin = 2.39e-7`) loss-making.

### Threats to Validity

| Threat | Status | Summary |
|---|---|---|
| Chance | Checked | SRM `p = 0.339`; margin effect `p = 5.50e-48`. |
| Imbalance | Checked | 5/6 metrics + city balanced; tenure `−2.95` days (`p = 0.0088`), OLS confirms 0 impact. |
| Novelty | Checked | **Major threat confirmed** (`+36.6%` → `−0.03%`, `p = 0.0022`). |
| Interference | Partially checked | On-time (`80.36%` vs `80.26%`) & avg time (`12.51` vs `12.52 min`) identical; unlogged rider queue spillover not observable. |
| Short run | Not checkable | Only 8 weeks post-launch; cannot observe seasonality past 22 Nov. |
| Contamination | Checked | `0` fee violations; identical `NIGHT15` usage (`18.01%` vs `18.25%`). Multi-account sharing unobservable. |

---

## 6. Limitations

- Night store cost (`₹2,300/store-night`) is modeled as fixed per night; actual marginal staffing/utility elasticity by hour is unavailable.
- Consolidation scenarios (**`4 → 2` per city; `8 → 4` total** across Hyderabad & Gurugram) assume demand transfers without extra rider distance, cancellation, or SLA penalties.
- No customer-level LTV or acquisition cost outside the 16-week window is available.
- Dashboard Reconciliation verifies Q10/Q11 from stored `audit_summary.json` (self-consistency check), not by re-reading raw `orders.csv`.

---

## 7. Bonus Analyses (Read-Only on `clean_orders`)

### 7.1 Do Night Users Order More During the Day? (Difference-in-Differences)

Queries: `sql/07_bonus_day_habit.sql`, `notebooks/run_bonus.py`. All 42,000 assigned users included; `night_user` = `≥1` night order since launch (`8,968` users) vs `other` (`33,032` users).

| Group | Users | Pre (Wks 1–8) | Post (Wks 9–16) | Δ / Cust-Wk | Δ % |
|---|---:|---:|---:|---:|---:|
| Night users (`≥1` night order) | 8,968 | 0.43174 | 0.42989 | −0.00185 | −0.43% |
| Other customers (`0` night orders) | 33,032 | 0.42489 | 0.42966 | +0.00477 | +1.12% |

- **Difference-in-Differences (HC3 SE):** **`−0.00663` day orders/customer-week** (95% CI **`[−0.01426, +0.00101]`**, **`p = 0.0889`**, NS). **Pre-treatment placebo DiD (`Wks 5–8` vs `Wks 1–4`):** `p = 0.7860` (supports parallel trends).
- **Randomized anchor:** `free_delivery` vs `control` day orders/assigned user = `3.4539` vs `3.4213` (`+0.0326`, `+0.95%`, 95% CI `[−0.0256, +0.0915]`, `p = 0.2752`, NS). *Scope note:* both randomized groups had access to night delivery, so this RCT tests the **fee waiver**, not night ordering itself.
- **Conclusion:** **No statistically significant change in day ordering** (`DiD −0.0066`, 95% CI `−0.014` to `+0.001`, `p = 0.089`); a **small substitution effect cannot be ruled out**. Night users are defined by post-launch behaviour, so the DiD is subject to **selection bias**.

![Daytime ordering DiD parallel trends](bonus_day_orders_did.png)

### 7.2 4-Week Night Demand Forecast & Backtest (Weeks 17–20)

Queries: `sql/08_bonus_forecast.sql`, `notebooks/run_bonus.py`. Backtest: train `Weeks 9–14`, test `Weeks 15–16` (**only 2 test weeks — model selection is weak**).

| Series | Winning Model | Backtest MAE / RMSE | Backtest MAPE / WAPE | Wk 17 → 20 Forecast (80% / 95% PI) |
|---|---|---|---|---|
| `free_delivery` | Log-linear decay (OLS) | `74.2 / 74.7` | `4.08% / 4.09%` | `1,711 → 1,561` (95% PI `1,366–1,906`) |
| `control` | Linear trend (OLS) | `30.3 / 37.8` | `1.73% / 1.74%` | `1,742 → 1,772` (95% PI `1,591–1,953`) |
| **Total (sum of group forecasts)** | `free_delivery + control` | — | — | **`3,453 → 3,333`** (`3,453, 3,412, 3,372, 3,333`) |
| *Total (naive comparison)* | Naive (last 3 wks mean) | `25.8 / 29.6` | `0.73% / 0.73%` | *`3,581` flat (95% PI `3,170–3,992`)* |

**100%-rollout weekly night margin (fixed store cost `₹257,600/wk`):**
Group forecasts are scaled to all 42,000 users using **`42,000 / 21,098 = 1.990710`** (`free_delivery`) and **`42,000 / 20,902 = 2.009377`** (`control`).
- **Headline — flattened-volume saving from ending waiver:** Assuming `free_delivery` flattens at `control` volume (`~3,530.5` orders/wk at 100% rollout), ending the waiver saves **`₹25 × weekly volume` ≈ `₹88k/week`** (`₹87,508`–`₹89,015/wk`), or **`₹353,048` (~₹353k) over 4 weeks**.
- **Model-extrapolated comparison (unrealistic assumption):** Keep waiver `₹−130,679` to `₹−141,795/wk` (4-wk total `₹−545,174`) vs end waiver `₹−40,568` to `₹−36,925/wk` (4-wk total `₹−154,988`), implying a **`₹390,187`** saving — higher because it extrapolates `free_delivery` decaying *below* `control` (`1,561` vs `1,772` by Week 20).

![4-week night demand forecast](bonus_forecast_wk17_20.png)

*Limits:* Only **8 weeks** of post-launch data; the primary **2-week backtest (`Wks 15–16`)** gives weak model selection. A **5-fold expanding-window 1-step-ahead check (`Wks 12–16`, min 3 train weeks)** confirms OLS sensitivity to small `n`: `Lag-1` wins `free_delivery` (`MAE 75.4` vs log-linear `79.8`) and `total` (`90.2` vs `118.4`), while `Last-3 mean` wins `control` (`32.4` vs linear `53.3`). Lag-1 naive is also benchmarked in `bonus_forecast_backtest.csv`; no seasonality or holiday adjustment; constant Weeks 9–16 pre-store margin/order assumed.

### 7.3 Bonus Stress Test — Consolidation SLA Capacity & Waiver Break-Even

To stress-test consolidating Hyderabad & Gurugram **`4 → 2` per city (`8 → 4` total**, doubling orders/store-night from `~23 → ~45`), we tested all `896` real store-nights (`bonus_consolidation_sla_stress.csv`, `bonus_waiver_breakeven_and_sla.csv`).

- **SLA vs volume:** Store-nights at `10–24 ord/sn` (`n=282`) average **`12.50 min`** (`80.36%` on-time, `₹−1,314.86` profit) vs `45–54 ord/sn` (`n=150`) at **`12.52 min`** (`80.60%` on-time, **`+₹73.12` profit**). Global linear HC3 OLS slope = **`+0.00026 min/extra order` (`p = 0.8912`)** — **however**, a linear fit can mask a non-linear queue cliff above `55+ ord/sn` (`78.54%` on-time, `n = 24`) and does not capture longer delivery radii after halving stores per city, so the 4-week pilot explicitly tracks queue time and trip distance.
- **Waiver volume-drop break-even:** Night volume would need to fall **`−21.42%`** (`29,343 → 23,059` orders) before ending the waiver stops improving pre-store margin — far beyond the **pooled 8-week (`Wks 9–16`) drop (`−6.94%`, 95% CI `[−9.09%, −4.78%]`)**, the **Weeks 15–16 drop (`−1.81%`, 95% CI `[−4.62%, +1.06%]`)**, and even the worst city-specific CI bound (Gurugram `−14.67%`).

![Consolidation SLA stress test](bonus_consolidation_sla_stress.png)
