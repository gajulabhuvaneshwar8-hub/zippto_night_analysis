# Zippto Night Owl — Round 2 Data Analyst Submission

**Core Question:** Zippto launched midnight–4 AM grocery delivery across 4 cities (Bengaluru, Mumbai, Gurugram, Hyderabad) in Week 9 (`2026-09-28`) and waived the ₹25 delivery fee for a random half of users. *CFO:* nights burn cash. *Growth:* nights build a habit. **Settle it with data.**

**Headline Recommendation:** **Keep night delivery with conditions.** End the ₹25 free-delivery waiver immediately (its lift decays from `+36.6%` in Week 9 to `−0.03%` in Week 16 while costing `₹−12.48/user` in margin), keep Bengaluru running (profitable at ₹25), monitor Mumbai (about break-even, uncertain), and run a time-boxed consolidation pilot in Hyderabad & Gurugram with an explicit stop rule.

**Live Dashboard:** `[DEPLOYED_STREAMLIT_URL_PLACEHOLDER]` *(set after deploying `app/streamlit_app.py` to Streamlit Community Cloud on **Python 3.11**)*

---

## Folder Structure

```text
├── data/                     # Raw untouched dataset (unzipped from source; orders.csv gitignored)
├── sql/                      # Numbered DuckDB SQL pipeline + Q01–Q12 + independent cross-checks
│   ├── 00_load_raw.sql
│   ├── 01_q11_utc_count.sql
│   ├── 02_clean_orders.sql
│   ├── 03_phase1_alternatives.sql
│   ├── 04_store_night_calendar.sql
│   ├── 05_unit_economics.sql
│   ├── 05b_phase3_corrections.sql
│   ├── 06_experiment.sql
│   ├── q01.sql .. q12.sql
│   └── verify_independent.sql
├── notebooks/                # Reproducible Python runners (profiling, cleaning, economics, stats, export)
├── app/                      # Self-contained Streamlit Community Cloud app (11.92 MB parquet bundle)
│   ├── data/                 # Compact ZSTD Parquet + audit_summary.json + answers_table.csv
│   ├── queries.py            # Pure DuckDB SQL helpers (relative paths only)
│   ├── streamlit_app.py      # 4-page dashboard + Reconciliation page
│   └── requirements.txt      # Python 3.11/3.12 compatible constraints
├── docs/                     # Deliverables: CFO memo, full report, AI judgment, walkthrough pack, CSVs, PNG
├── AI_LOG.md                 # Real mistakes & corrections logged during analysis
├── requirements.txt          # Root copy for convenience / Streamlit Cloud
└── README.md
```

---

## Dataset Setup

1. Download the official **Zippto Night Owl v1.1** zip archive from the hackathon portal.
2. Unzip all files directly into `data/` so you have:
   `orders.csv`, `customers.csv`, `experiment_assignment.csv`, `stores.csv`, `riders.csv`, `cost_sheet.json`, `cost_rider_by_hour.csv`, `questions.md`.
3. Do **not** modify any file inside `data/`.

---

## Run Order (From Scratch)

```bash
# Install dependencies (Python 3.11 or 3.12 recommended)
pip install -r requirements.txt statsmodels scipy matplotlib

# Phase 0 — Read-only raw data profile
python notebooks/phase0_profile.py

# Phase 1 — Build zippto.duckdb, Q11 (raw UTC), clean_orders, M1 waterfall, alternatives
python notebooks/run_phase1.py

# Phase 2 — Build store_night_calendar & order_economics, run q01–q12 + independent checks
python notebooks/run_phase2.py

# Phase 3 — Unit economics, break-even, sensitivity tables, O0166707 hand calc
python notebooks/run_phase3.py

# Phase 3 fixes + Phase 4 — Actual store-night profit, SRM, balance, bootstrap CIs, novelty plot
python notebooks/run_phase3_fixes_and_phase4.py

# Phase 4 add-ons — Steady-state Wks 15–16, city CIs & pooled counterfactual, OLS robustness
python notebooks/run_phase4_addons.py

# Phase 5 — Export compact Parquet bundle to app/data/
python notebooks/export_app_data.py
```

---

## Run the Dashboard Locally

```bash
streamlit run app/streamlit_app.py
```

**Deploying on Streamlit Community Cloud:**
- Push this repo to GitHub (raw `data/orders.csv` and `zippto.duckdb` are ignored via `.gitignore`; `app/data/` is `11.92 MB`).
- In Streamlit Community Cloud → **New app** → set **Main file path** to `app/streamlit_app.py`.
- Under **Advanced settings**, select **Python 3.11** (or 3.12).

---

## Key Deliverables

- [CFO Memo (1 page)](docs/cfo_memo.md)
- [Full Analysis Report](docs/report.md)
- [AI Judgment & Log (M7)](docs/ai_judgment.md) · [AI_LOG.md](AI_LOG.md)
- [20-Minute Walkthrough Pack](docs/walkthrough_notes.md)
- [M1 Cleaning Waterfall](docs/m1_cleaning_waterfall.md)

---

## The 12 Business Questions — Summary Answers

| ID | Question | Answer | SQL |
|---|---|---|---|
| Q1 | Delivered orders after cleaning (all 16 weeks) | `316,981` | `sql/q01.sql` |
| Q2 | Net GMV by city since launch (ranked) | 1. Bengaluru: ₹32,123,771.74; 2. Mumbai: ₹29,164,027.49; 3. Gurugram: ₹17,017,372.66; 4. Hyderabad: ₹16,815,852.52 | `sql/q02.sql` |
| Q3 | Share of orders since launch at night | `16.89%` (`29,343 / 173,726`) | `sql/q03.sql` |
| Q4 | AOV (gross GMV), night vs day | Night: `₹475.08` \| Day: `₹575.30` | `sql/q04.sql` |
| Q5 | On-time % (`<= promised_minutes`) | Night: `80.31%` \| Day: `66.58%` *(strict `<`: `71.66%` / `55.62%`)* | `sql/q05.sql` |
| Q6 | Contribution margin/order (Option A primary) | Night: `₹-21.52` \| Day: `₹97.17` *(Opt B: `₹-24.36`/`₹94.88`; Opt C: `₹-34.44`/`₹86.76`)* | `sql/q06.sql` |
| Q7 | City with most negative night CM/order | `Hyderabad` (`₹-52.14` Opt A; Gurugram `₹-50.65`, gap `₹1.49/order`) | `sql/q07.sql` |
| Q8 | Night repeat rate (≥2 night orders) | `85.72%` (`7,687 / 8,968`) *[Any-order sensitivity: `97.97%`]* | `sql/q08.sql` |
| Q9 | Refund rate (refund GMV / GMV) | Night: `2.72%` \| Day: `1.81%` | `sql/q09.sql` |
| Q10 | Duplicate order rows removed | `3,702` (`3,562` non-refund non-test + `123` refund `-R` + `17` test) | `sql/q10.sql` |
| Q11 | Raw rows with UTC timestamps | `102,224` (`30.04%` of `340,249`) | `sql/q11.sql` |
| Q12 | Night orders/assigned user & lift | `free_delivery`: `0.746706` \| `control`: `0.650129` \| Lift: `+14.85%` | `sql/q12.sql` |

Full assumptions and verification details are in [docs/answers_table.md](docs/answers_table.md).
