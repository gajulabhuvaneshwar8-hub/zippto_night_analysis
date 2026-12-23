# MEMO — Zippto Night Owl Decision

**Decision:** **Keep night delivery (00:00–04:00 IST) with conditions — end the ₹25 free-delivery waiver immediately across all 4 cities.** Keep Bengaluru at 4 stores, watch Mumbai closely (about break-even), and run a 4-week consolidation pilot reducing Hyderabad & Gurugram **`4 → 2` per city (`8 → 4` total)** with a hard stop rule.

**To:** CFO & Leadership Team | **From:** Data Analytics | **Date:** 23 Dec 2026 | **Basis:** `clean_orders` (16 weeks; 56 nights post-launch, Option A literal margin)

---

## Evidence Snapshot (Economics, Experiment & Uncertainty)

- **Unit economics:** Over 56 nights (`29,343` orders; `16.89%` of volume), Zippto lost **₹−631,513** (`₹−21.52/order`; Opt B `₹−24.36`, Opt C `₹−34.44`). Only **141 / 896 (15.74%)** store-nights earned actual profit `≥₹0`. Fixed store cost (`₹515,200/city`) drives the split: **Hyderabad `₹−52.14/order`** (`0.45%` profitable), **Gurugram `₹−50.65`** (`0.00%`), **Mumbai `₹−9.41`** (`18.75%`), **Bengaluru `₹−1.77`** (`43.75%`).
- **Experiment (`n = 42,000`; SRM `p = 0.3389`; max `|SMD| = 0.0255`):** Free delivery cut night pre-store margin by **₹−12.48/user (−30.96%, 95% CI [−₹14.18, −₹10.79], `p = 5.50e-48`)** and total (night+day) margin by **₹−7.47/user (`p = 0.0204`)**. OLS adjustment for tenure, pre-GMV, and city left the estimate unchanged (`₹−12.476`). Conversion did **not** rise (`21.53%` vs `21.18%`, `p = 0.377`), nor did day orders move (`p = 0.275`).
- **Novelty & steady state:** Order lift decayed **−4.26 pp/wk (`p = 0.0022`)**, from **+36.57%** (Wk 9) to **−0.03%** (Wk 16, `p = 0.994`). At Weeks 15–16 steady state (`× 4`), 100% free delivery costs **₹672,204 more** per 8 weeks than 100% control (95% CI **[−₹779,208, −₹565,200]**). Under pooled `−6.94%` volume adjustment (city × group interaction `p = 0.321`), dropping the waiver yields **Bengaluru +₹64,199 (`+₹6.85/order`)**, **Mumbai +₹1,930 (`+₹0.23/order`, uncertain)**, **Hyderabad ₹−217,190**, **Gurugram ₹−217,430**.

---

## Action Plan

*(Monthly = 56-night impact × `30/56`; Annualized = 56-night impact × `365/56`.)*

| Action | Quantified ₹ Impact (Monthly / Annualized, Range/CI) | Owner | Timeline | Kill / Rollback Trigger |
|---|---|---|---|---|
| **1. End ₹25 free-delivery waiver (all 4 cities)** | **+₹141k–+₹360k/mo** (`+₹1.72M–+₹4.38M/yr`)* | Growth & Pricing | Day 1 (Immediate) | Only if post-waiver night volume plunges **`>21.4%`** (3× observed `−6.94%` drop) |
| **2. Keep Bengaluru (4 night stores, ₹25 fee)** | **+₹34k/mo** (`+₹418k/yr`; city-spec CI `+₹23k–+₹57k/mo`) | Ops — South | Ongoing | Monthly actual store-night profit `< ₹0` for 2 consecutive weeks |
| **3. Watch Mumbai (4 stores, ₹25 fee)** | **+₹1.0k/mo** (`+₹12.6k/yr`; city-spec CI `−₹19k–+₹14k/mo`) | Ops — West | 4-week review | Actual profit `< ₹0` → cut to 2–3 stores or 00:00–02:00 IST |
| **4. 4-week pilot: Hyd & Gur (`4 → 2` per city; `8 → 4` total, ₹25)** | **+₹276k/mo** cost saved (`+₹3.36M/yr`; flips combined `−₹435k` to **`+₹81k`/56 nights**, *assumes demand transfer*) | Ops — Hyd/NCR | Weeks 1–4 pilot | **Exit night delivery** in either city if actual store-night profit `< ₹0` at Week 4 |

*Range spans 8-week average counterfactual (`+₹263,248` vs actual = `+₹141k/mo`, conservative) to steady-state Wks 15–16 run-rate delta (`100% free` vs `100% ctrl` = `+₹672,204` per 8 wks = `+₹360k/mo`). Flattened forecast saving ≈ `₹88k/wk` (`~₹353k` / 4 wks).*

---

## What Could Make Us Wrong (Quantified Thresholds)

1. **Higher-than-expected churn after ending the waiver:** Break-even threshold is **`−21.42%`** night volume drop — well beyond both the **pooled 8-week (`Wks 9–16`) drop (`−6.94%`, 95% CI `[−9.09%, −4.78%]`; worst-case `2.4×` headroom)** and the **Weeks 15–16 drop (`−1.81%`, 95% CI `[−4.62%, +1.06%]`)**. Even the worst city-specific CI bound (Gurugram `−14.67%`) clears `−21.42%`.
2. **Consolidation SLA degradation (`4 → 2` per city; `8 → 4` total):** Global linear SLA slope is flat (`+0.00026 min/ord`, `p = 0.8912`), **but** a linear fit can mask a non-linear queue cliff above `55+ ord/sn` (`78.54%` on-time, `n = 24`) and cannot capture longer delivery radii after halving stores per city — so the 4-week pilot explicitly tracks queue time and trip distance.
3. **Refunds & competitive response:** Night refund rate (`2.72%` vs `1.81%` day) worsens Option C CM to **`₹−34.44/order`** (vs `−₹21.52` Option A), strengthening the case to cut unprofitable capacity. Competitive free-delivery promos could raise churn — re-test **only** capped first-order or high-MOV (≥₹575–₹600) offers.
