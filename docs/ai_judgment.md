# AI Judgment & Verification Report (`M7`)

This document summarises where AI accelerated the workflow, how every output was verified independently, and every real error or discrepancy logged in [AI_LOG.md](../AI_LOG.md). No errors have been invented.

---

## 1. Where AI Helped (Specific Tasks)

- **Phase 0 profiling:** Wrote `notebooks/phase0_profile.py` to scan all 7 raw files read-only, prove `app` timestamps are IST (`r = −0.0488` raw vs `0.9993` IST), and verify referential integrity across 340,249 rows.
- **Phase 1 cleaning pipeline:** Authored modular DuckDB SQL (`sql/00_load_raw.sql` to `sql/03_phase1_alternatives.sql`) with explicit staging tables, duplicate tie-breakers, refund attachment, and alternative-choice sensitivity tables.
- **Phase 2 metrics:** Generated `sql/q01.sql`–`q12.sql`, the explicit `store_night_calendar` (`16 × 56 = 896` store-nights), and `sql/verify_independent.sql` cross-checks.
- **Phase 3–4 economics & stats:** Built unit-economics waterfalls, actual store-night profit checks, 5,000-rep vectorized bootstrap CIs, HC3 OLS robustness regressions, novelty decay analysis, and `docs/m4_weekly_lift.png`.
- **Phase 5 dashboard & Phase 6 docs:** Exported a `11.92 MB` ZSTD Parquet bundle, wrote `app/queries.py` + `app/streamlit_app.py` with relative paths and a 12-question Reconciliation page, and drafted the CFO memo, report, and walkthrough pack.

---

## 2. How Outputs Were Verified

1. **Independent SQL cross-checks (`sql/verify_independent.sql`):** Recomputed Q1 (`COUNT(DISTINCT)` straight from `raw_orders`), Q6 and Q7 (row-level `AVG` of allocated per-order margins), Q11 (`regexp_matches` ISO-UTC pattern), and Q12 (user-level `LEFT JOIN` from `raw_experiment`). All 5 matched primary queries exactly.
2. **Hand calculations:** Spot-checked raw cross-system pair `O0000129` (`01:39:24Z + 05:30 = 07:09:24` IST), refund-lag example `O0010305` (`+360 min`), night order margin `O0166707` (`₹−12.7019`), waterfall arithmetic, and break-even formula (`2,300 ÷ 48.71 = 47.22`).
3. **Human & reviewer checks:** Explicit phase-by-phase gates forced ambiguity checks (Q10 scope, `<=` vs `<`, Option A vs B/C, refund inheritance) before coding downstream.
4. **Dashboard tests:** Verified 0 hardcoded local paths, `12/12` Reconciliation matches against `docs/answers_table.csv`, and an `8/8` filtered-view cross-check (`Bengaluru`, Night, Weeks 9–12, `control`, Option B) against direct DuckDB SQL.

---

## 3. Real Errors & Discrepancies Logged (from `AI_LOG.md`)

| Date | Stage | What Was Wrong / Discrepant | How Caught | Who Caught It | Resolution |
|---|---|---|---|---|---|
| 2026-12-22 | Phase 0 raw profile | Brief assumed "~16 orphan refund rows"; actual data had **0 orphans** and **123 duplicate `-R` refund rows**. | Orphan & uniqueness check on raw `orders.csv`. | **AI agent** during Phase 0 profiling | Deduplicated `-R` rows on `order_id` before attaching `refund_amount` (prevented `₹40,235.69` double-counting). |
| 2026-12-22 | Phase 3 unit economics | Attributed "**82% of total night loss**" (`₹−518,522` of `₹−631,513`) to `free_delivery` using allocated per-order fixed store cost. | Fixed store cost (`₹2,060,800`) allocated per order pushes more cost onto the higher-volume group (`₹1,105,490.53` vs `₹955,309.47`). | **User / reviewer** | Removed the 82% claim; restated the valid pre-store gap (`₹−24.73/order`) and shifted causal attribution to margin per assigned user. |
| 2026-12-22 | Phase 3 city fixability table | Simulated dropping the fee waiver to ₹25 holding volume constant (made Mumbai appear `+₹4.26/order` profitable). | Experiment showed removing free delivery cuts volume (Mumbai `−8.39%`), flipping Mumbai to about break-even (`−₹0.74/order` city-specific; `+₹0.23/order` pooled). | **User / reviewer** | Labelled Phase 3 table as constant-volume sensitivity; added experiment-implied volume-adjusted counterfactuals with 95% CIs. |
| 2026-12-22 | Phase 4 experiment table | Reported p-value `<1e-300` for conditional night CM/order. | That difference is mechanically the waived `₹25` delivery fee, not a meaningful causal discovery. | **User / reviewer** | Removed conditional CM/order p-value from headline claims; elevated margin per assigned user (`₹−12.48/user`) as the headline test. |
