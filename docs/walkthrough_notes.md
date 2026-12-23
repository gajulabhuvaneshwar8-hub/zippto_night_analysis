# 20-Minute Code & Analysis Walkthrough Pack

Use this cheat sheet to walk an examiner through every key design choice, hand calculation, and likely follow-up question in plain English.

---

## 1. Core Design Decisions (Explain in 60 Seconds Each)

### A. Why convert to IST *before* deduplicating? (Example: `O0000129`)
- Raw `orders.csv` mixes two logging systems: `app` (naive IST, e.g. `2026-08-03 07:09:24`) and `legacy_pos` (UTC ending in `'Z'`, e.g. `2026-08-03T01:39:24Z`).
- For **`O0000129`**, `app` shows `2026-08-03 07:09:24` (`mumbai`) and `legacy_pos` shows `2026-08-03T01:39:24Z` (`Mumbai`). Adding `+05:30` (`+330 min`) to `01:39:24` gives **`07:09:24`** — the exact same instant!
- If you dedupe on the raw string before converting, you leave **`1,547` cross-system duplicates** in the data. Exact full-row dedupe leaves **`2,569` duplicate pairs** (because of UTC/IST + city spelling). After converting to IST, **all `3,702` duplicate pairs have a 0-second gap** and identical GMV, status, and delivery time.
- Tie-breaker: keep `app` over `legacy_pos`, then canonical-cased city (`Bengaluru`, `Mumbai`, `Gurugram`, `Hyderabad`).

### B. Refund vs Duplicate Handling
- **Duplicates** share the exact same `order_id` (3,702 extra rows: `3,562` non-refund non-test + `123` refund `-R` + `17` test). We keep 1 copy.
- **Refunds** are separate rows ending in `'-R'` with `status = 'REFUNDED'`, negative `gmv`, `delivery_fee = 0`, `delivered_minutes = NULL`. They are **NOT** orders. We first deduplicate the `-R` rows (removing 123 duplicate refunds worth `₹40,235.69`), strip the `'-R'` suffix, and attach `refund_amount` (positive INR) onto the original `DELIVERED` order (`0` orphans).
- That keeps `clean_orders` at **1 row per delivered order (`316,981`)**, so order counts and AOV are never diluted by `-R` rows.

### C. Why refunds inherit the original order's time (The `+360 min` finding)
- Every single one of the **`10,005`** deduplicated refund rows is stamped **exactly 360 minutes (+6 hours)** after its base order (`min = median = max = 360`).
- Using the refund row's own timestamp would **flip `4,303` refunds (43.0%)** between night and day (e.g., `O0010305` placed at `18:11` Day, refunded at `00:11` Night!) and **flip `33` refunds** across the `2026-09-28` launch boundary.
- Attaching `refund_amount` to the original order guarantees every refund inherits its true night/day, week, city, and `since_launch` bucket.

### D. Full Hand Calculation for Real Night Order `O0166707`
- `order_id`: **`O0166707`** | Store: **`SHYD03`** (Hyderabad) | Time: `2026-09-28 00:10:43` IST | Group: `control` | Promo: `NIGHT15` | Refund: `₹0`
- `GMV` = `₹601.18`, `Discount` = `₹75.00`, `Delivery fee` = `₹25.00`
1. Goods margin (22%): `0.22 × (601.18 − 75.00) = 0.22 × 526.18 = ₹115.7596`
2. Net revenue: `₹115.7596 + ₹25.00 = ₹140.7596`
3. Less rider (`₹58.00` for hour 0) and packaging (`₹7.00`): `₹140.7596 − 58.00 − 7.00 = ₹75.7596` (**CM before store**)
4. Night store cost: `SHYD03` had **`26` delivered orders** on `2026-09-28` → `₹2,300 ÷ 26 = ₹88.4615`
5. **Final CM (Option A):** `₹75.7596 − ₹88.4615 = ₹−12.7019`

### E. How Store Cost Is Allocated (`store_night_calendar`)
- Build a Cartesian calendar of all **`16` night-enabled stores × all `56` nights (`2026-09-28` to `2026-11-22`) = `896` store-nights**, charged `₹2,300` each = **`₹2,060,800` total** (`0` zero-order store-nights; min `10`, max `66`).
- Total cost divided by `29,343` night orders = **`₹70.23/order`**.
- **Crucial insight:** Store cost is *fixed* per store-night. Do **not** blame `free_delivery` for a larger share of allocated store cost just because it generated more orders. For experiment comparisons, evaluate **margin per assigned user** against total fixed store cost!

### F. Why the Experiment Result Could Still Be Wrong
1. **Short 8-week run:** Cannot observe multi-quarter habit formation or seasonal shifts after 22 Nov.
2. **Novelty already evident:** Free-delivery lift decayed from `+36.6%` (Week 9) to `−0.03%` (Week 16) — an 8-week average actually *overstates* steady-state order lift.
3. **Shared riders/stores (interference):** Surge demand from `free_delivery` in Weeks 9–10 could theoretically slow down nearby `control` orders (unobservable directly, though avg delivery time matched: `12.51` vs `12.52 min`).
4. **Minor tenure imbalance:** `−2.95` days (`p = 0.0088`), though OLS adjustment left coefficients identical (`₹−12.477` vs `₹−12.476`).
5. **Unobserved multi-account sharing** across households.

---

## 2. 15 Likely Examiner Questions & Crisp Answers

1. **How do you know `app` timestamps are really IST?**  
   Comparing hourly order shares between `app` and `legacy_pos`: raw correlation is `−0.0488`, after adding `+05:30` to `Z` rows it jumps to **`0.9993`**, and both drop to 0 orders from 04:00–05:59 IST.
2. **Why is Q10 `3,702` instead of `1,133`?**  
   `1,133` catches only exact full-row duplicates. `3,702` catches every duplicate `order_id` after IST conversion (`1,547` cross-system UTC/IST pairs + `1,794` differing raw city spellings + `1,133` exact full-row; note overlaps).
3. **Did you have orphan refunds?**  
   No — **`0` orphans**. Every one of the `10,005` unique `-R` rows matched a `DELIVERED` base order.
4. **Why did you use `<=` instead of `<` for on-time %?**  
   "Delivered within promised minutes" includes hitting 10 min on a 10-min promise. We reported `<` as sensitivity (`71.66%` night / `55.62%` day vs `80.31%` / `66.58%`).
5. **Why doesn't Option A deduct refunds? Doesn't that bias nights?**  
   Option A follows `cost_sheet.json` literally. We also report Option B (`−22%` of refund) and Option C (`−100%` of refund): night CM shifts from `₹−21.52` to `₹−24.36` / `₹−34.44` — nights actually look *worse*, so the conclusion is unchanged.
6. **Why did you say "rates are total/total"?**  
   Averaging city/store rates weights small stores equally with large ones (Simpson's paradox). Every ratio in SQL and the dashboard uses `SUM(numerator) / SUM(denominator)`.
7. **Why do Hyderabad and Gurugram lose ~₹51/order while Bengaluru loses only ₹1.77/order?**  
   Identical fixed cost (`₹515,200/city`) spread over half the orders (`5,061` and `5,239` vs `10,070` in Bengaluru). Store cost/order is `₹101.80` in Hyderabad vs `₹51.16` in Bengaluru.
8. **Why does actual profitable store-nights (`15.74%`) exceed the `47.22` rule-of-thumb (`12.05%`)?**  
   Because high-AOV / low-discount nights can earn `>₹2,300` with fewer than 48 orders (`141` actual vs `108` rule-of-thumb).
9. **Why did `108` overall differ from `96 + 28 = 124` by city?**  
   `16` Bengaluru store-nights had **exactly 47 orders** — clearing Bengaluru's `46.57` average threshold while missing overall `47.22`.
10. **Why is margin per assigned user better than margin per order in the experiment?**  
    Comparing conditional CM/order just rediscovers the waived ₹25 fee (`₹−24.73`). Per assigned user (`n = 42,000`, including zero-order users) captures *both* the order-volume gain and the lost fee.
11. **Was the `+14.85%` order lift driven by new night customers?**  
    No. Night conversion was `21.53%` vs `21.18%` (`+0.35 pp`, `p = 0.377`, not significant). It came from higher frequency during early novelty weeks.
12. **Did night delivery cannibalise day orders?**  
    No evidence: day orders/user were `3.4539` vs `3.4213` (`+0.95%`, `p = 0.275`, NS).
13. **What happened to the `tenure_days` imbalance (`p = 0.0088`)?**  
    Only `−2.95` days (`1.1%`). An HC3 OLS regression adjusting for tenure, pre-launch GMV, and city produced identical group effects (`₹−12.476` vs `₹−12.477`; `+0.09688` vs `+0.09658`).
14. **Why did Mumbai flip from `+₹4.26` (Phase 3) to `−₹0.74` / `+₹0.23` (Phase 4)?**  
    Phase 3 held volume constant when raising the fee to ₹25. Phase 4 applied the experiment-implied volume drop (`−8.39%` city-specific / `−6.94%` pooled), showing Mumbai is *about break-even, uncertain*.
15. **How do you know your dashboard numbers match your SQL answers?**  
    The dashboard reads compact Parquet files exported directly from `order_economics`, computes every KPI via DuckDB `SUM/SUM`, and includes a Reconciliation tab verified `12/12` against `docs/answers_table.csv` (plus an independent filtered-view SQL test).

---

## 3. Bonus Talking Points (2-Minute Summary)

- **Do night users order more by day? (`sql/07_bonus_day_habit.sql`)**  
  Observational DiD compares day orders/customer-week pre vs post launch for `8,968` night users vs `33,032` others: **no statistically significant change in day ordering (`DiD −0.0066`, 95% CI `−0.014` to `+0.001`, `p = 0.089`); a small substitution effect cannot be ruled out.** Both groups sit flat around `0.43` orders/week (pre-launch gap slope `p = 0.794`). Caveats: night users are defined by post-launch behaviour (selection bias), and the RCT anchor (`+0.0326`, `p = 0.275`) compares two groups that **both had night delivery**, so it tests the **fee waiver**, not night ordering itself.
- **4-week night demand forecast (`sql/08_bonus_forecast.sql`)**  
  Trained on Weeks 9–14, tested on **only 2 test weeks** (Weeks 15–16), so **model selection is weak**. **Log-linear decay** won for `free_delivery` (`1,711 → 1,561`, `MAPE 4.08%`), **Linear trend** won for `control` (`1,742 → 1,772`, `1.73%`), giving a **sum-of-group total of `3,453 → 3,333`** (vs naive last-3-wk mean **`3,581` flat**, `0.73%`). Scaled to 100% rollout (`× 1.990710` for free, `× 2.009377` for control; fixed store cost `₹257,600/wk`). **Headline saving (flattened volume):** `₹25 × ~3,530.5` ≈ **`₹88k/week` (~`₹353k` over 4 weeks)**. The model-extrapolated saving (**`₹390,187`**) assumes `free_delivery` keeps decaying *below* `control`, which is unrealistic. Limits: 8 weeks of data, no seasonality.
