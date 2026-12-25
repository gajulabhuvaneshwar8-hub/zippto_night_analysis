# Zippto Night Owl — Round 2 Data Analyst Submission

## 10-Second Executive Scorecard

- **Decision:** **Keep night delivery (00:00–04:00 IST) with conditions** — **end the ₹25 free-delivery waiver immediately**, keep Bengaluru (4 stores), watch Mumbai (about break-even), and run a **4-week consolidation pilot reducing Hyderabad & Gurugram `4 → 2` per city (`8 → 4` total)** with a hard stop rule.
- **Verified Headline Numbers:** `316,981` clean delivered orders (all 16 weeks; `173,726` since launch) · Night CM **`₹−21.52/order`** (`₹−631,513` over 56 nights; `141/896 = 15.74%` profitable store-nights) · Free-delivery margin impact **`₹−12.48/user`** (`p = 5.50e-48`, OLS-adjusted `₹−12.476`) · Lift decay **`+36.57%` (Wk 9) → `−0.03%` (Wk 16)** · Day-orders **DiD `−0.00663`/cust-wk (95% CI `[−0.01426, +0.00101]`, `p = 0.0889`; placebo `p = 0.7860`)** · Flattened waiver saving **`~₹88k/wk`** (`₹353k` / 4 wks) · Waiver break-even drop **`−21.42%`** vs pooled `Wks 9–16` **`−6.94%` (95% CI `[−9.09%, −4.78%]`)**.
- **Live Dashboard:** `[INSERT LIVE STREAMLIT URL]` *(Main file: `app/streamlit_app.py`, Python **3.11** or **3.12**)*
- **Dashboard Screenshots:** `[INSERT DASHBOARD SCREENSHOTS]`

---

## Rubric Navigation Table

| Rubric Area | Max Pts | Primary Deliverable(s) |
|---|---:|---|
| Data quality | 12 | [docs/m1_cleaning_waterfall.md](docs/m1_cleaning_waterfall.md) · [app/data/audit_summary.json](app/data/audit_summary.json) · [data/README.md](data/README.md) · [sql/02_clean_orders.sql](sql/02_clean_orders.sql) |
| Unit economics | 18 | [docs/m2_unit_economics.md](docs/m2_unit_economics.md) · `docs/m2_*.csv` · [sql/04_store_night_calendar.sql](sql/04_store_night_calendar.sql) · [sql/05b_phase3_corrections.sql](sql/05b_phase3_corrections.sql) |
| 12 questions | 20 | [docs/answers_table.md](docs/answers_table.md) · [docs/answers_table.csv](docs/answers_table.csv) · `sql/q01.sql`–`sql/q12.sql` · [sql/verify_independent.sql](sql/verify_independent.sql) |
| Experiment analysis | 20 | [docs/report.md](docs/report.md) (§5) · `docs/m4_*.csv` · [docs/m4_weekly_lift.png](docs/m4_weekly_lift.png) · [sql/06_experiment.sql](sql/06_experiment.sql) |
| Dashboard | 12 | [app/streamlit_app.py](app/streamlit_app.py) · [app/queries.py](app/queries.py) · `app/data/` (`~12 MB` self-contained bundle) |
| CFO memo | 10 | [docs/cfo_memo.md](docs/cfo_memo.md) · [docs/cfo_memo.pdf](docs/cfo_memo.pdf) · [docs/walkthrough_notes.md](docs/walkthrough_notes.md) |
| AI judgment | 8 | [docs/ai_judgment.md](docs/ai_judgment.md) · [AI_LOG.md](AI_LOG.md) |
| Bonus | +30 | [docs/report.md](docs/report.md) (§7) · `docs/bonus_*.{csv,png}` · [sql/07_bonus_day_habit.sql](sql/07_bonus_day_habit.sql) · [sql/08_bonus_forecast.sql](sql/08_bonus_forecast.sql) |

---

## Setup & Reproducibility

```bash
# 1. Install dependencies (Python 3.11 or 3.12 recommended)
pip install -r requirements.txt statsmodels scipy matplotlib

# 2. Place raw Zippto Night Owl v1.1 files in data/ (see data/README.md for SHA-256 checksums)

# 3. Rebuild the entire pipeline from scratch (single entrypoint)
python scripts/run_all.py

# 4. Run automated end-to-end verification suite
python scripts/verify_submission.py

# 5. Launch the dashboard locally
streamlit run app/streamlit_app.py
```

### Canonical Script Execution Order

| Order | Script | Role | Status |
|---:|---|---|---|
| 1 | `notebooks/phase0_profile.py` | Read-only raw data audit | Canonical |
| 2 | `notebooks/run_phase1.py` | Builds `zippto.duckdb`, `clean_orders`, M1 waterfall (`sql/00`–`03`) | Canonical |
| 3 | `notebooks/run_phase2.py` | Builds `store_night_calendar` & `order_economics`, runs `q01`–`q12` + `verify_independent.sql` | Canonical |
| 4 | `notebooks/run_phase3.py` | Initial unit economics & sensitivity grids (`sql/05_unit_economics.sql`) | Superseded in part by step 5* |
| 5 | `notebooks/run_phase3_fixes_and_phase4.py` | **Authoritative** actual store-night P&L (`sql/05b`) + Phase 4 bootstrap experiment (`sql/06`) | Canonical |
| 6 | `notebooks/run_phase4_addons.py` | Steady-state Wks 15–16, pooled city drop CIs, HC3 OLS robustness | Canonical |
| 7 | `notebooks/export_app_data.py` | Exports ZSTD Parquet + CSV mirrors into `app/data/` | Canonical |
| 8 | `scripts/upgrade_dq_ue_q.py` | Generates `audit_summary.json` (16/16 checks), Planted-Issue Register, `data/README.md` SHA-256, `m2_unit_economics.md`, `answers_table.md` | Canonical |
| 9 | `scripts/upgrade_exp_and_bonus.py` | Adds SMDs, Holm–Bonferroni, DiD placebo, Forecast RMSE/WAPE/80%+95% PIs, 3rd Bonus SLA stress test | Canonical |
| 10 | `notebooks/export_pdfs.py` | Renders `docs/cfo_memo.pdf` & `docs/report.pdf` (auto-discovers Edge/Chrome) | Canonical |

*\*`run_phase3.py` & `sql/05_unit_economics.sql` are preserved intentionally for audit traceability (see [AI_LOG.md](AI_LOG.md) Post-Mortem 2: the initial "82% loss" attribution removed by `sql/05b_phase3_corrections.sql`).*

---

## BI Suite v2 & AI Business Analyst Assistant

The dashboard includes 4 production BI + GenAI features built to work **zero-key** on Streamlit Community Cloud (Python **3.11 / 3.12**):

1. **Interactive Business Charts (`app/analyst_charts.py`):** Colorblind-safe Plotly charts for trends (WoW hover), diverging store/city profitability centered at `₹0`, experiment lift with 95% CIs, hour-band margins (with fixed-cost slicing warning), and SLA capacity stress tests.
2. **Executive CFO PDF Report Generator (`app/cfo_pdf.py`):** Pure-Python **ReportLab** PDF builder with native vector charts and ASCII glyph sanitization (`₹` → `INR `) — **no Chrome/Edge/WeasyPrint/Kaleido binaries needed**.
3. **Multi-Turn Conversational Follow-Up (`app/analyst_context.py`):** Retains active `ConversationContext` across turns (*"Why did late-night orders decrease?"* → *"What about Bengaluru?"* → *"Break that down by hour band"* → *"What are the assumptions?"*), resets cleanly on fresh topics, and shows an active context pill + `Reset context` button.
4. **Automated Business Alerts (`app/alerts.py`):** 5 transparent DuckDB alert rules (WoW order drop, negative store-night margins, declining store performance, waiver lift decay, and `55+ ord/sn` SLA capacity-cliff exposure) with adjustable thresholds and one-click **Investigate in AI Analyst** buttons.

*Defense-in-depth & limits:* `app/ai_analyst.py` materializes vetted `app/data/` tables in memory and executes `SET enable_external_access = false;` behind `app/analyst_sql_guard.py`. Deterministic Mode B handles structured follow-up phrasing; open-ended phrasing uses optional Mode A (`GEMINI_API_KEY`). PDFs are point-in-time snapshots of the live DuckDB scope.

- **Zero-key default (`Verified Local SQL Engine`):** Works out-of-the-box locally and on Streamlit Community Cloud with no API key.
- **Optional LLM mode (`LLM + Verified DuckDB`):** Add `GEMINI_API_KEY` (and optional `ANALYST_MODEL`, default `gemini-2.5-flash`) to Streamlit Cloud Secrets or a local gitignored `.streamlit/secrets.toml` (template: `.streamlit/secrets.toml.example`). Uses Python stdlib `urllib.request`.
- **Automated tests:** `python scripts/test_ai_analyst.py`, `python scripts/test_bi_suite.py`, `python scripts/test_v3_features.py`, `python scripts/verify_submission.py`.

## v3 Features: Weekly Reports, Voice Analyst & ML/Drift Monitor

All 3 v3 features work out-of-the-box with **zero API keys** and **zero SMTP credentials** (same Python **3.11 / 3.12** Cloud footprint; adds only `scikit-learn>=1.4`, `scipy>=1.11`, `joblib>=1.3`):

1. **Automated Weekly Reports & Email Alerts (`app/weekly_report.py`, `scripts/send_weekly_report.py`):**
   - DuckDB weekly KPI digest (`Week 16` vs `Week 15` & `Wks 9–16` avg) with materiality status badges, top improving/declining stores, and active alerts.
   - Exports inline-CSS HTML, plain text, pure-Python ReportLab PDF, and RFC `.eml` draft (`dry_run=True` default).
   - Scheduled GitHub Actions workflow in `.github/workflows/weekly_report.yml` (manual trigger + Monday 09:00 IST cron `30 3 * * 1` UTC); uploads dry-run artifacts always and sends SMTP only when `SMTP_HOST` secret is configured. Optional keys are documented in `.streamlit/secrets.toml.example`.
2. **Voice-Based AI Analyst (`app/voice_analyst.py`):**
   - Browser-native Web Speech API mic (`en-IN` / `en-US`, Chrome/Edge recommended) + `st.audio_input` (server transcription only when `GEMINI_API_KEY` is configured) with editable confirm-and-run transcript.
   - Routes **100%** through `app/ai_analyst.answer_question` (same SQL guard & `ConversationContext`). Outputs crisp spoken executive prose via `window.speechSynthesis` (XSS-safe JSON escaping).
3. **ML Prediction & Drift Monitoring (`scripts/train_ml_models.py`, `app/ml_module.py`, `app/data/ml/` `44.2 KB`):**
   - Strict temporal split (`Train <= Wk 14` | `Test Wks 15–16`), explicit leakage audit (`ml_leakage_audit.csv`), and PSI/KS drift checks (`Ref Wks 9–12` vs `Cur Wks 13–16`).
   - **Honest baseline wins reported:** `Ridge` wins Store-Night Demand (`MAE 4.616` vs `4.807` trailing-14d) & Profitability (`MAE ₹298.31` vs `₹301.38` decomposed unit econ), while **`Baseline: City x hour-band rate`** wins Delivery-Delay Risk by Brier (`0.2126`, tied with `LogisticRegression`, ROC-AUC `0.5459` vs `0.5462`) because no live rider-queue/traffic/weather features exist.

## Authentication, Guest Demo Mode & RBAC (`app/auth.py`, `app/auth_ui.py`)

- **Persistent Supabase PostgreSQL + SQLite rollback:** Set `DATABASE_URL` in Streamlit Secrets (or env) to persist accounts in **Supabase PostgreSQL** (`psycopg[binary]>=3.1`, SSL `sslmode=require`, PgBouncer-safe `prepare_threshold=None`, Row Level Security enabled via [sql/09_auth_users_postgres.sql](sql/09_auth_users_postgres.sql)). When `DATABASE_URL` is unset (or `AUTH_STORAGE_BACKEND="sqlite"`), local SQLite (`.auth_local/users.db`, gitignored) remains active as a rollback/demo fallback. If `DATABASE_URL` is configured and unreachable, the app returns a safe generic error and **never** silently falls back to SQLite or leaks credentials.
- **Security controls:** `hashlib.pbkdf2_hmac("sha256", ..., 600_000)` with random 16-byte salts, `hmac.compare_digest`, parameterized SQL (`%s` / `?`), generic login errors, and persistent 5-attempt / 5-minute lockout.
- **1-click Guest demo access:** Judges can click **Continue as Guest (Demo Viewer)** (controlled by `AUTH_ALLOW_GUEST`, default `true`) to inspect all dashboards, AI Analyst, Voice, Alerts, CFO PDF, ML & Drift, and Dry-Run email/report downloads immediately.
- **Lightweight RBAC:** Self-registration always assigns `viewer` (no role dropdown). Live SMTP dispatch (`send_live_email`) requires `analyst` or `admin`. Optional admin seeding uses `AUTH_ADMIN_EMAIL` / `AUTH_ADMIN_PASSWORD` only (documented in `.streamlit/secrets.toml.example`).
- **Safe migration CLI:** `python scripts/migrate_auth_sqlite_to_postgres.py` (dry-run default; pass `--apply` with `DATABASE_URL` set to copy existing SQLite hashes/roles idempotently with `ON CONFLICT DO NOTHING`).
- **Auth test suites:** `python scripts/test_auth.py` and `python scripts/test_auth_postgres.py` (optional live test runs when `TEST_DATABASE_URL` or `DATABASE_URL` is set).

## Deploying on Streamlit Community Cloud

1. Push to GitHub (`data/orders.csv` and `zippto.duckdb` are excluded via `.gitignore`; `app/data/` is self-contained at `~12 MB`).
2. Open [share.streamlit.io](https://share.streamlit.io) → **New app**.
3. Set **Main file path** to `app/streamlit_app.py`.
4. Under **Advanced settings**, select **Python 3.11** (or 3.12) and deploy.
5. Verify **Data Quality & 12Q Recon** shows `16/16 PASS` and `12/12 ✅ Match`.

---

## 12 Business Questions — Summary Answers

| ID | Question | Answer | SQL |
|---|---|---|---|
| Q1 | Delivered orders (all 16 weeks) | `316,981` | `sql/q01.sql` |
| Q2 | Net GMV by city since launch (ranked) | 1. Bengaluru: ₹32,123,771.74; 2. Mumbai: ₹29,164,027.49; 3. Gurugram: ₹17,017,372.66; 4. Hyderabad: ₹16,815,852.52 | `sql/q02.sql` |
| Q3 | Night share of orders since launch | `16.89%` (`29,343 / 173,726`) | `sql/q03.sql` |
| Q4 | AOV (gross GMV), night vs day | Night: `₹475.08` \| Day: `₹575.30` | `sql/q04.sql` |
| Q5 | On-time % (`<= promised_minutes`) | Night: `80.31%` \| Day: `66.58%` *(strict `<`: `71.66%` / `55.62%`)* | `sql/q05.sql` |
| Q6 | Contribution margin/order (Opt A primary) | Night: `₹-21.52` \| Day: `₹97.17` *(Opt B: `₹-24.36`/`₹94.88`; Opt C: `₹-34.44`/`₹86.76`)* | `sql/q06.sql` |
| Q7 | Worst city by night CM/order | `Hyderabad` (`₹-52.14` Opt A; Gurugram `₹-50.65`, gap `₹1.49/order`) | `sql/q07.sql` |
| Q8 | Night repeat rate (≥2 night orders) | `85.72%` (`7,687 / 8,968`) *[Any-order sensitivity: `97.97%`]* | `sql/q08.sql` |
| Q9 | Refund rate (refund GMV / GMV) | Night: `2.72%` \| Day: `1.81%` | `sql/q09.sql` |
| Q10 | Duplicate rows removed | `3,702` (`3,562` non-refund non-test + `123` refund `-R` + `17` test) | `sql/q10.sql` |
| Q11 | Raw UTC timestamp rows | `102,224` (`30.04%` of `340,249`) | `sql/q11.sql` |
| Q12 | Night orders/assigned user & lift | `free_delivery`: `0.746706` \| `control`: `0.650129` \| Lift: `+14.85%` | `sql/q12.sql` |

Full definitions, grain, and reconciliation notes: [docs/answers_table.md](docs/answers_table.md).
