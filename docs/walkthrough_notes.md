# Zippto Night Owl — 3-Minute Demo & 20-Minute Walkthrough Pack

## 0. 3-Minute Judge Demo Script

*(45-second BI Suite v2 live demo: open **Alerts & CFO Report** → click **Investigate in AI Analyst** on a CRITICAL alert → ask **"What about Bengaluru?"** → ask **"Break that down by hour band"** → switch back to **Alerts & CFO Report** and download the **CFO Report PDF**.)*

1. **Hook (20s):** *"CFO says nights burn cash (`₹−21.52/order`, `₹−631,513` total). Growth says free delivery builds a habit (`+14.85%` order lift). Who's right? Both missed half the story."*
2. **Data-Quality Trust (30s):** Show [m1_cleaning_waterfall.md](m1_cleaning_waterfall.md) — `340,249 → 316,981`. Highlight the **two hidden traps**: `102,224` UTC `'Z'` rows (`O0000129`: raw correlation `−0.0488` → `0.9993` IST) and the **`+360 min` refund lag** (43% of refunds flip night/day if you don't inherit the original order's time).
3. **Unit Economics (40s):** Open Dashboard **Overview & KPIs** + **What-If Simulator** — `896` store-nights × `₹2,300` = `₹2,060,800` (`141/896 = 15.74%` actually profitable). Show why Hyderabad (`−₹52.14`) and Gurugram (`−₹50.65`) get crushed by fixed cost while Bengaluru is already profitable at ₹25 (`+₹6.85/order` pooled). Toggle **Option A → B → C** (`−₹21.52 → −₹24.36 → −₹34.44`).
4. **Experiment & Novelty Punchline (50s):** Open **Experiment (M4)** — `SRM p = 0.339`, max `|SMD| = 0.0255`, OLS unchanged (`₹−12.477 → ₹−12.476`). Show **Week 9 `+36.6%` → Week 16 `−0.03%`** (`p = 0.994`), conversion flat (`p = 0.377`), margin/user **`₹−12.48`** (`p = 5.50e-48`).
5. **Close & Proof (40s):** Open **Data Quality & 12Q Recon** tab (`16/16` DQ checks, `12/12` Q-matches). Deliver the CFO decision: end waiver (`+₹141k–+₹360k/mo`), keep Bengaluru, watch Mumbai, run 4-week consolidation pilot (**`4 → 2` per city; `8 → 4` total** across Hyderabad & Gurugram; SLA linear slope `+0.00026 min/ord`, `p = 0.8912`, tracking queue cliff `55+ ord/sn` & trip distance).

---

## 1. Core Design Decisions (60-Second Answers)

- **Why IST *before* dedupe (`O0000129`):** `app` = `2026-08-03 07:09:24` (`mumbai`), `legacy_pos` = `2026-08-03T01:39:24Z` (`Mumbai`). Adding `+05:30` matches to the exact second (`0s` gap on all `3,702` duplicate pairs). Raw full-row dedupe misses `2,569` pairs; raw `(order_id, created_at)` misses `1,547` pairs. Tie-breaker: `app > legacy_pos`, then canonical city.
- **Refunds vs duplicates:** `123` duplicate `-R` rows (`₹40,235.69`) are removed first; `10,005` unique `-R` rows (`0` orphans) attach as positive `refund_amount` onto base `DELIVERED` orders so `clean_orders` stays 1 row/order (`316,981`).
- **Why refunds inherit original order time (`+360 min` finding):** Every single refund is stamped exactly 6 hours after its base order (`min = p50 = max = 360 min`), flipping `4,303` (`43.0%`) across night/day and `33` across launch.
- **Hand calculation (`O0166707`):** `SHYD03` (Hyderabad), `2026-09-28 00:10:43 IST`, `control`, `NIGHT15`, no refund. `GMV = ₹601.18`, `disc = ₹75.00`, `fee = ₹25.00` → goods margin `0.22 × 526.18 = ₹115.7596` → net rev `₹140.7596` → minus rider `₹58` & pack `₹7` = **`₹75.7596` pre-store** → minus `₹2,300 ÷ 26 orders` (`₹88.4615`) = **`₹−12.7019` final CM**.
- **Store cost calendar:** `16` night-enabled stores × `56` nights = `896` store-nights × `₹2,300` = **`₹2,060,800`** (`₹70.23/order`). Fixed per store-night — never blame `free_delivery` for a larger allocated share.
- **Why experiment could be wrong:** Only 8 weeks post-launch; novelty already decayed to zero; unobservable rider queue spillover or multi-account sharing. (`tenure_days` minor imbalance `p = 0.0088` has `|SMD| = 0.0255` and zero OLS impact.)

---

## 2. 15 Likely Examiner Questions & Crisp Answers

1. **How do you know `app` is IST?** Hourly order-share correlation vs `legacy_pos` jumps from `−0.0488` (raw) to **`0.9993`** (IST); both hit 0 orders during 04:00–05:59 IST.
2. **Why Q10 = `3,702` instead of `1,133`?** `1,133` catches only exact full-row copies; `3,702` removes every duplicate `order_id` post-IST (`3,562` order + `123` `-R` + `17` test).
3. **Any orphan refunds?** **`0` orphans** (all `10,005` unique `-R` rows match a `DELIVERED` order).
4. **Why `<=` for on-time %?** "Within promised minutes" includes ties. Strict `<` sensitivity: Night `71.66%` / Day `55.62%` (vs `80.31%` / `66.58%`).
5. **Does excluding refunds in Option A flip the conclusion?** No — Option B (`−₹24.36`) and Option C (`−₹34.44`) make nights even *worse*.
6. **Why total/total ratios?** Avoids Simpson's paradox from averaging small stores equally with large stores.
7. **Why are Hyderabad & Gurugram worst?** Same `₹515,200` fixed cost over half the orders (`₹101.80` / `₹98.34` per order vs `₹51.16` in Bengaluru).
8. **Actual profitable nights (`15.74%`) vs `47.22` rule (`12.05%`)?** High-AOV / low-discount nights break even below 48 orders (`141` actual vs `108` rule).
9. **Why `108` overall vs `96 + 28 = 124` by city?** `16` Bengaluru nights have exactly `47` orders (clearing Bengaluru's `46.57`, missing overall `47.22`).
10. **Why margin/assigned user instead of conditional CM/order?** Conditional CM/order mechanically rediscovers the `₹25` fee (`₹−24.73`). Per assigned user (`n = 42,000`) captures volume + fee.
11. **Did free delivery add new night customers?** No — conversion `21.53%` vs `21.18%` (`p = 0.377`, NS).
12. **Did free delivery cannibalise day orders?** No — `3.4539` vs `3.4213` (`p = 0.275`, NS).
13. **What about the tenure imbalance (`p = 0.0088`)?** `−2.95` days (`|SMD| = 0.0255`); HC3 OLS adjusted coef is identical (`₹−12.476` vs `₹−12.477`).
14. **Why did Mumbai flip from `+₹4.26` to `−₹0.74`/`+₹0.23`?** Phase 3 held volume constant; Phase 4 applied the experiment-implied volume drop (`−8.39%` city / `−6.94%` pooled).
15. **Will `4 → 2` per city (`8 → 4` total) consolidation hurt SLA?** Global linear slope across `896` store-nights is flat (`+0.00026 min/ord`, `p = 0.8912`), **but** a linear fit can mask a non-linear queue cliff above `55+ ord/sn` (`78.54%` on-time, `n = 24`) and omits longer delivery radii — so the 4-week pilot explicitly tracks queue time and trip distance.

---

## 3. Bonus Talking Points

- **Day-order DiD:** No statistically significant change (`DiD −0.0066`, 95% CI `−0.014` to `+0.001`, `p = 0.089`; small substitution cannot be ruled out). **Pre-treatment placebo (`Wks 5–8` vs `1–4`): `p = 0.7860`**. RCT anchor tests the *fee waiver* (both arms had night delivery); DiD has selection bias.
- **4-week forecast (Wks 17–20):** Trained Wks 9–14, tested on **only 2 weeks** (weak selection). Winners: `free_delivery` log-linear (`MAPE 4.08%`, `WAPE 4.09%`), `control` linear (`1.73%`, `1.74%`), `total` naive last-3-wk (`0.73%`, `0.73%`). Sum of group forecasts: `3,453 → 3,333` (vs naive `3,581`). Scale factors: `1.990710` (`free`), `2.009377` (`ctrl`). **Headline flattened-volume saving ≈ `₹88k/wk` (`₹353k`/4 wks)** vs unrealistic extrapolated **`₹390k`**.
- **Waiver break-even:** Volume would have to plunge **`−21.42%`** before ending the waiver stops improving pre-store margin — far beyond the pooled `Wks 9–16` drop (**`−6.94%`, 95% CI `[−9.09%, −4.78%]`**) and `Wks 15–16` drop (**`−1.81%`, 95% CI `[−4.62%, +1.06%]`**).

---

## 4. 60-Second v3 Feature Demo (Weekly Report, Voice Analyst, ML & Drift)

1. **Weekly Digest & Email (20s):** Open **Alerts & CFO Report** → scroll to **Weekly KPI Digest & Email Delivery** (`Week 16 vs Week 15`). Point out `Dry-Run / Preview Mode` badge (zero SMTP secrets needed), live HTML preview, and downloadable **Weekly PDF / HTML / `.eml`** (also automated in `.github/workflows/weekly_report.yml`).
2. **Voice Analyst (20s):** Open **AI Analyst** → expand **Ask by Voice** (`en-IN` / `en-US` browser mic or demo chip *"Which city is losing money?"*) → click **Listen** on the assistant answer. Emphasize: *"Zero separate math — voice routes straight through the same SQL-guarded DuckDB engine."*
3. **ML & Drift Monitor (20s):** Open **ML & Drift Monitor** → show the **Leakage Audit** (`Train <= Wk 14`, `Test Wks 15–16`), **Demand** (`Ridge` MAE `4.616` vs `4.807` trailing-14d), **Delay Risk** (honestly showing `Baseline: City x hour-band rate` winning Brier `0.2126` because no live rider/traffic data exists), test one order in the **Single-Order Scorer**, and flag **Drift `actual_orders` PSI `0.1200` (`WATCH`)**.

---

## 5. Login, Register & Guest Demo Access (`app/auth.py`, `app/auth_ui.py`)

- **Gate before data load:** `render_auth_gate()` runs right after `st.set_page_config(...)` and calls `st.stop()` when logged out, so unauthenticated visitors never trigger Parquet/DuckDB queries.
- **1-click judge access:** Click **Continue as Guest (Demo Viewer)** (`AUTH_ALLOW_GUEST=true` by default) to explore every tab, AI Analyst, Voice, Alerts, CFO PDF, ML & Drift, and Dry-Run email drafts.
- **Security & persistence:** PBKDF2-HMAC-SHA256 (`600,000` iterations, 16-byte salt), `hmac.compare_digest`, parameterized SQL, 5-attempt lockout, `viewer`-only self-registration, and `analyst`/`admin` gating only on live SMTP dispatch. Set `DATABASE_URL` in Streamlit Secrets for persistent **Supabase PostgreSQL** (RLS-locked `sql/09_auth_users_postgres.sql`); local SQLite (`.auth_local/users.db`) remains as rollback/demo storage when `DATABASE_URL` is unset.
