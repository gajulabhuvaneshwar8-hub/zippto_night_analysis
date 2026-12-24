# AI Judgment & Verification Post-Mortems (`M7`)

Chronological index: [AI_LOG.md](../AI_LOG.md). Every post-mortem below comes strictly from real events in this repository (comparing `sql/05_unit_economics.sql` vs `sql/05b_phase3_corrections.sql`, `sql/03_phase1_alternatives.sql`, `sql/verify_independent.sql`, and our test runs). **Zero errors were invented.**

---

## 1. Five Concrete Post-Mortems

### Post-Mortem 1 — Refund Deduplication & `+360 min` Timestamp Lag (`Phase 0–1`)
- **Initial assumption:** The task brief noted "~16 orphan refund rows" and treated refund timestamps at face value.
- **Check that caught it:** `notebooks/phase0_profile.py` and `sql/02_clean_orders.sql` (`audit_orphan_refunds`, `audit_refund_lag`).
- **Exact numeric swing:** `0` orphan refunds (not ~16); **`10,128` raw `-R` rows (`₹3,414,789.14`) → `10,005` unique (`₹3,374,553.45`)**, preventing **`123` duplicate refunds (`₹40,235.69`)** from being double-counted. Every refund row was stamped **exactly `360` minutes (+6h)** after its base order, which would have flipped **`4,303` refunds (`43.0%`)** between night/day and **`33`** across the launch boundary.
- **Guardrail added:** `sql/02_clean_orders.sql` deduplicates `-R` rows *before* joining onto `order_id` and inherits `is_night`, `week`, `city`, and `since_launch` from the base order. Automated assertions in `app/data/audit_summary.json` verify `0` orphans and `0` fan-out duplicates.

### Post-Mortem 2 — Attributing "82% of Total Night Loss" to Free Delivery (`Phase 3`)
- **Initial draft:** `notebooks/run_phase3.py` reported that `free_delivery` accounted for **`₹−518,522` of `₹−631,513` (`82%`)** of total night losses after subtracting allocated store cost.
- **Check that caught it:** Human/reviewer audit spotted that fixed store cost (`₹2,060,800`) allocated per order pushes more fixed cost onto whichever group generates more orders. Verified by `sql/05b_phase3_corrections.sql` (`m2_store_cost_allocation_audit.csv`).
- **Exact numeric swing:** `free_delivery` absorbed **`₹1,105,490.53`** of fixed store cost vs `control` **`₹955,309.47`** (`+₹150,181.06` solely from volume). Removing that distortion leaves the valid **pre-store per-order gap of `₹−24.73/order`** (`₹37.26` vs `₹61.99`) and total **assigned-user** gap of **`₹−12.48/user`**.
- **Guardrail added:** Removed the `82%` claim everywhere; preserved `sql/05b_phase3_corrections.sql` as the authoritative post-correction script; evaluated Phase 4 strictly on `margin per assigned user` against total fixed store cost.

### Post-Mortem 3 — Constant-Volume Fee Waiver Table (`Phase 3 → 4`)
- **Initial draft:** `docs/m2_city_fixability.csv` simulated raising night delivery fee to `₹25` holding volume constant.
- **Check that caught it:** Human/reviewer review challenged the zero-elasticity assumption, verified by `notebooks/run_phase4_addons.py` (`m4_drop_waiver_city_ci_and_pooled.csv`).
- **Exact numeric swing:** Mumbai swung from **`+₹4.26/order`** (constant volume) to **`−₹0.74/order`** (city-specific `−8.39%` drop, 95% CI `[−₹35,844, +₹25,605]`) and **`+₹0.23/order`** (pooled `−6.94%` drop, `+₹1,930`). Bengaluru remained solidly profitable (`+₹11.49` constant-vol → **`+₹6.85`** pooled / **`+₹7.90`** city-specific).
- **Guardrail added:** Labelled `m2_city_fixability.csv` explicitly as a constant-volume sensitivity; added Holm–Bonferroni p-values, 95% CIs, and a post-waiver volume-drop break-even check (`−21.42%` max tolerable drop).

### Post-Mortem 4 — Mechanical Conditional `CM/order` p-value (`Phase 4`)
- **Initial draft:** `docs/m4_experiment_effects.csv` printed `p < 1e-300` for conditional night pre-store CM/order (`₹37.26` vs `₹61.99`).
- **Check that caught it:** Human/reviewer pointed out that subtracting `₹25` deterministically from every `free_delivery` order produces a mechanical p-value that says nothing about causal revenue/profit lift.
- **Exact numeric swing:** Demoted conditional `CM/order` (`p < 1e-300`) to *descriptive only*; elevated ITT **night pre-store margin per assigned user** (**`₹−12.48/user`**, 95% CI `[−₹14.18, −₹10.79]`, **`p = 5.50e-48`**) and **total (night+day) margin per user** (**`₹−7.47/user`**, **`p = 0.0204`**) as headlines.
- **Guardrail added:** Removed the p-value cell in `docs/m4_experiment_effects.csv` and annotated it `Descriptive only (mechanical ₹25 fee)`.

### Post-Mortem 5 — Dashboard Query Typo & PDF Rendering Bugs (`Phase 5–6`)
- **Initial draft:** `app/queries.py` omitted `.df()` before `.iloc[0]` on Q7; `notebooks/export_pdfs.py` restarted `<ol>` numbering after blank lines and split escaped `\|` pipes.
- **Check that caught it:** Headless smoke test (`AttributeError`) and visual PDF review via `read_file` on rendered pages.
- **Exact numeric swing:** Dashboard reconciliation went from runtime error → **`12/12` PASS**; PDF memo fixed `1./1./1.` → `1./2./3.` on 1 clean page and repaired Q4–Q12 columns.
- **Guardrail added:** Added `scripts/verify_submission.py` testing every `app/queries.py` function (including empty filters) + `py_compile` + mirror SHA-256 parity.

---

## 2. Human-Led vs AI-Led Decisions & Remaining Limitation

- **Strictly human-led decisions:** Choosing Q10 headline scope (`3,702` with breakdown), tie-breaker (`app` > `legacy_pos`, canonical city), on-time `<=` primary definition, Option A literal margin primary with B/C sensitivities, catching Post-Mortems 2–4, setting the Mumbai `"about break-even, uncertain"` framing, and approving the final CFO recommendation.
- **AI-accelerated execution:** Fast profiling scripts, DuckDB staging SQL, `sql/verify_independent.sql`, vectorized 5,000-rep bootstraps, HC3 OLS checks, Streamlit scaffolding, and HTML→PDF export.
- **One honest remaining limitation:** The dataset spans only **8 post-launch weeks** (`2026-09-28` to `2026-11-22 IST`) with no external seasonality, competitive pricing, or rider-shift staffing elasticity — so long-term steady-state retention and real-world 4→2 dark-store demand transfer can only be validated by running the proposed 4-week pilot.
- **AI Business Analyst (`app/ai_analyst.py`, `app/analyst_sql_guard.py`) architecture & limit:** Designed so the LLM **never does arithmetic** — every figure is executed through an allowlisted, single-statement read-only DuckDB guard (`SELECT`/`WITH` only, `LIMIT 200`, comments/DDL/DML/`read_csv` blocked) with a zero-key deterministic fallback (`Verified Local SQL Engine`). Honest limitation: free-text queries about unmeasured external causes (weather, competitor promos, outages) cannot be proved from this dataset and are explicitly separated as unobserved hypotheses.
- **BI Suite v2 (`analyst_charts.py`, `analyst_context.py`, `alerts.py`, `cfo_pdf.py`) guardrails & limits:** In-memory materialized DuckDB tables enforce `SET enable_external_access = false;` behind the SQL guard. The CFO PDF uses pure-Python ReportLab vector charts and ASCII glyph sanitization (`₹` → `INR `) so it never depends on headless Chrome/Kaleido on Streamlit Cloud. Honest limits: deterministic Mode B follow-ups rely on structured phrasing patterns (open-ended phrasing requires optional Mode A), alert counts shift with user-chosen thresholds, and exported PDFs are point-in-time snapshots of the selected DuckDB scope.
- **v3 Automation, Voice & ML (`weekly_report.py`, `voice_analyst.py`, `train_ml_models.py`, `ml_module.py`) honesty & limits:**
  - **ML leakage audit & honest baseline reporting:** Strictly temporal splits (`Train <= 2026-11-08` | `Test 2026-11-09..2026-11-22`), with `5` forbidden post-outcome/target columns explicitly blocked (`delivered_minutes`, `on_time`/`is_late`, `refund_amount`/`net_gmv`, costs, profit targets). **`Baseline: City x hour-band rate`** wins Delivery-Delay Risk by Brier (`0.2126`, ROC-AUC `0.5459` vs `LogisticRegression` `0.5462`) because dispatch-time data lacks live rider-queue, traffic, or weather signals. `Ridge` only modestly edges simple baselines on Demand (`MAE 4.616` vs `4.807` trailing-14d) and Profit (`MAE ₹298.31` vs `₹301.38` decomposed unit econ).
  - **Unit-test catches fixed before shipping:** `scripts/test_v3_features.py` caught `format_for_speech` dropping `"rupees"` on `₹−631,513.43` and eating the trailing period on `₹21.52.`, plus `cfo_pdf.py` clipping the long Row 4 Action Plan string (`Paragraph` wrap fix); manual sample inspection also caught `₹+636.62` skipping conversion.
  - **Browser voice & email limits:** Web Speech API works best in Chrome/Edge (Firefox/Safari fall back to text or `st.audio_input` with `GEMINI_API_KEY`). Weekly emails default strictly to `dry_run=True` and require explicit SMTP secrets before sending.
