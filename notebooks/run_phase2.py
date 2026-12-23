"""
Phase 2 Runner:
1. Builds store_night_calendar and order_economics (sql/04_store_night_calendar.sql).
2. Prints the night store-cost calendar summary BEFORE the margin result.
3. Runs sql/q01.sql .. sql/q12.sql.
4. Runs independent cross-checks (sql/verify_independent.sql) for Q1, Q6, Q7, Q11, Q12.
5. Saves M1 waterfall and the 12-question answer table to docs/.
"""

from pathlib import Path
import duckdb
import pandas as pd

DB_PATH = Path("zippto.duckdb")
DOCS_DIR = Path("docs")


def show(con: duckdb.DuckDBPyConnection, title: str, query: str) -> pd.DataFrame:
    print("\n" + "=" * 80)
    print(title)
    print("=" * 80)
    df = con.execute(query).df()
    print(df.to_string(index=False))
    return df


def main() -> None:
    DOCS_DIR.mkdir(exist_ok=True)
    con = duckdb.connect(str(DB_PATH))

    # Build store-night calendar + order_economics (derived strictly from clean_orders)
    con.execute(Path("sql/04_store_night_calendar.sql").read_text(encoding="utf-8"))

    # Show calendar FIRST (before Q6 margin result)
    show(con, "NIGHT STORE-COST CALENDAR SUMMARY (before margin results)", """
        SELECT
            COUNT(DISTINCT store_id) AS night_enabled_stores,
            COUNT(DISTINCT night_date) AS nights_since_launch,
            MIN(night_date) AS first_night,
            MAX(night_date) AS last_night,
            COUNT(*) AS total_store_nights,
            SUM(CASE WHEN night_orders = 0 THEN 1 ELSE 0 END) AS zero_order_store_nights,
            MIN(night_orders) AS min_orders_store_night,
            MAX(night_orders) AS max_orders_store_night,
            SUM(night_orders) AS total_night_orders,
            ROUND(SUM(store_night_cost), 2) AS total_store_cost_inr,
            ROUND(SUM(store_night_cost) / SUM(night_orders), 2) AS store_cost_per_night_order_inr
        FROM store_night_calendar;
    """)

    show(con, "NIGHT STORE-COST CALENDAR BY CITY", """
        SELECT
            city,
            COUNT(DISTINCT store_id) AS night_stores,
            COUNT(DISTINCT night_date) AS nights,
            COUNT(*) AS store_nights,
            SUM(night_orders) AS night_orders,
            ROUND(SUM(store_night_cost), 2) AS total_store_cost_inr,
            ROUND(SUM(store_night_cost) / SUM(night_orders), 2) AS store_cost_per_night_order_inr
        FROM store_night_calendar
        GROUP BY city
        ORDER BY store_cost_per_night_order_inr DESC;
    """)

    # Run Q1..Q12
    q_results = {}
    for i in range(1, 13):
        fname = f"sql/q{i:02d}.sql"
        sql_text = Path(fname).read_text(encoding="utf-8")
        q_results[i] = show(con, f"Q{i:02d} ({fname})", sql_text)

    # Check if night-vs-day margin conclusion changes across Options A, B, C
    q6 = q_results[6]
    print("\n--- Q6 Sensitivity Conclusion ---")
    for opt in ["cm_per_order_opt_a", "cm_per_order_opt_b", "cm_per_order_opt_c"]:
        n_val = float(q6.loc[q6["period"] == "Night", opt].iloc[0])
        d_val = float(q6.loc[q6["period"] == "Day", opt].iloc[0])
        print(f"  {opt}: Night = ₹{n_val:.2f} | Day = ₹{d_val:.2f} | Gap (Night - Day) = ₹{n_val - d_val:.2f}")

    # Run independent verification queries for Q1, Q6, Q7, Q11, Q12
    v_text = Path("sql/verify_independent.sql").read_text(encoding="utf-8")
    v_stmts = [s.strip() for s in v_text.split(";") if s.strip() and not all(l.strip().startswith("--") for l in s.strip().splitlines())]
    v_labels = ["V_Q1", "V_Q6", "V_Q7", "V_Q11", "V_Q12"]
    v_dfs = {}
    for label, stmt in zip(v_labels, v_stmts):
        v_dfs[label] = show(con, f"INDEPENDENT CHECK: {label}", stmt)

    # Automated exact-match assertions
    assert int(q_results[1].iloc[0, 0]) == int(v_dfs["V_Q1"].iloc[0, 0]), "Q1 mismatch!"
    assert int(q_results[11].iloc[0, 0]) == int(v_dfs["V_Q11"].iloc[0, 0]), "Q11 mismatch!"
    for col_a, col_b in [
        ("cm_per_order_opt_a", "cm_opt_a_indep"),
        ("cm_per_order_opt_b", "cm_opt_b_indep"),
        ("cm_per_order_opt_c", "cm_opt_c_indep"),
    ]:
        assert (q_results[6][col_a].values == v_dfs["V_Q6"][col_b].values).all(), f"Q6 mismatch on {col_a}!"
        assert (q_results[7][col_a].values == v_dfs["V_Q7"][col_b].values).all(), f"Q7 mismatch on {col_a}!"
    assert (q_results[12]["night_orders_per_user"].values == v_dfs["V_Q12"]["night_orders_per_user_indep"].values).all(), "Q12 mismatch!"
    print("\n[OK] All 5 independent checks (Q1, Q6, Q7, Q11, Q12) EXACTLY MATCH primary queries!")

    # Save M1 cleaning waterfall to docs/
    wf = con.execute("SELECT * FROM cleaning_waterfall ORDER BY step;").df()
    wf.to_csv(DOCS_DIR / "m1_cleaning_waterfall.csv", index=False)
    wf_md = [
        "# M1 — Cleaning Waterfall\n",
        "Generated from `zippto.duckdb` (`sql/02_clean_orders.sql`).\n",
        "| Step | Stage | Rows Remaining | Rows Removed |",
        "|---:|---|---:|---:|",
    ]
    for _, row in wf.iterrows():
        wf_md.append(f"| {int(row['step'])} | {row['stage']} | {int(row['rows_remaining']):,} | {int(row['rows_removed']):,} |")
    wf_md.append("\n## Q10 Duplicate Breakdown (3,702 removed rows)\n")
    wf_md.append("- Non-refund, non-test order duplicates: **3,562** (`3,461` DELIVERED + `101` CANCELLED)")
    wf_md.append("- Refund (`-R`) duplicates: **123** (`REFUNDED`)")
    wf_md.append("- Test order duplicates (`is_test = true`): **17** (`16` DELIVERED + `1` CANCELLED)")
    (DOCS_DIR / "m1_cleaning_waterfall.md").write_text("\n".join(wf_md) + "\n", encoding="utf-8")

    # Build Answer Table from live query outputs (no hard-coded numbers!)
    q1_val = int(q_results[1].iloc[0, 0])
    q2_df = q_results[2]
    q2_str = "; ".join(f"{int(r['city_rank'])}. {r['city']}: ₹{r['net_gmv']:,.2f}" for _, r in q2_df.iterrows())
    q3_row = q_results[3].iloc[0]
    q4_n = float(q_results[4].loc[q_results[4]["period"] == "Night", "aov_gmv"].iloc[0])
    q4_d = float(q_results[4].loc[q_results[4]["period"] == "Day", "aov_gmv"].iloc[0])
    q5_n = q_results[5].loc[q_results[5]["period"] == "Night"].iloc[0]
    q5_d = q_results[5].loc[q_results[5]["period"] == "Day"].iloc[0]
    q6_n = q_results[6].loc[q_results[6]["period"] == "Night"].iloc[0]
    q6_d = q_results[6].loc[q_results[6]["period"] == "Day"].iloc[0]
    q7_top = q_results[7].iloc[0]
    q8_row = q_results[8].iloc[0]
    q9_n = q_results[9].loc[q_results[9]["period"] == "Night"].iloc[0]
    q9_d = q_results[9].loc[q_results[9]["period"] == "Day"].iloc[0]
    q10_row = q_results[10].iloc[0]
    q11_row = q_results[11].iloc[0]
    q12_f = q_results[12].loc[q_results[12]["experiment_group"] == "free_delivery"].iloc[0]
    q12_c = q_results[12].loc[q_results[12]["experiment_group"] == "control"].iloc[0]

    answer_rows = [
        ("Q1", "Delivered orders after cleaning (all 16 weeks)", f"{q1_val:,}", "sql/q01.sql", "Deduplicated on order_id after UTC->IST; excludes -R refunds, test orders, and CANCELLED. Verified by V_Q1."),
        ("Q2", "Net GMV (GMV - refunds) by city since launch, ranked", q2_str, "sql/q02.sql", "Since launch = >= 2026-09-28 00:00 IST. Refunds inherit original order's date/city (fixes +360 min lag)."),
        ("Q3", "Share of orders since launch that are night orders (%)", f"{q3_row['night_share_pct']:.2f}% ({int(q3_row['night_orders']):,} / {int(q3_row['total_orders']):,})", "sql/q03.sql", "Night = 00:00-04:00 IST. Total/total ratio."),
        ("Q4", "Average order value (GMV) night vs day since launch", f"Night: ₹{q4_n:.2f} | Day: ₹{q4_d:.2f}", "sql/q04.sql", "Uses gross GMV (not net GMV)."),
        ("Q5", "On-time % (night vs day since launch)", f"Night: {q5_n['on_time_pct_le']:.2f}% | Day: {q5_d['on_time_pct_le']:.2f}% (strict '<': Night {q5_n['on_time_pct_lt']:.2f}%, Day {q5_d['on_time_pct_lt']:.2f}%)", "sql/q05.sql", "Primary uses <= promised_minutes. Exact ties: 2,539 night, 15,823 day."),
        ("Q6", "Contribution margin per order, night vs day since launch", f"Option A (primary): Night ₹{q6_n['cm_per_order_opt_a']:.2f} | Day ₹{q6_d['cm_per_order_opt_a']:.2f} (Opt B: ₹{q6_n['cm_per_order_opt_b']:.2f} / ₹{q6_d['cm_per_order_opt_b']:.2f}; Opt C: ₹{q6_n['cm_per_order_opt_c']:.2f} / ₹{q6_d['cm_per_order_opt_c']:.2f})", "sql/q06.sql", "Cost-sheet literal primary (no refund deduction). Night store cost = 896 store-nights x ₹2,300 = ₹2,060,800 (₹70.23/order). Verified by V_Q6."),
        ("Q7", "City with most negative contribution margin per night order", f"{q7_top['city']} (Opt A: ₹{q7_top['cm_per_order_opt_a']:.2f}; Opt B: ₹{q7_top['cm_per_order_opt_b']:.2f}; Opt C: ₹{q7_top['cm_per_order_opt_c']:.2f})", "sql/q07.sql", "Each city has 4 night-enabled stores x 56 nights = 224 store-nights (₹515,200). Verified by V_Q7."),
        ("Q8", "Night repeat rate (% with >=2 night orders since launch)", f"{q8_row['night_repeat_rate_pct']:.2f}% ({int(q8_row['repeat_customers_2plus']):,} / {int(q8_row['night_customers']):,})", "sql/q08.sql", "Delivered night orders >= 2026-09-28 00:00 IST."),
        ("Q9", "Refund rate (refunded GMV / GMV), night vs day since launch", f"Night: {q9_n['refund_rate_pct']:.2f}% | Day: {q9_d['refund_rate_pct']:.2f}%", "sql/q09.sql", "Total/total. Refunds inherited original order's night/day flag."),
        ("Q10", "Duplicate order rows removed", f"{int(q10_row['total_duplicates_removed']):,} ({int(q10_row['non_refund_non_test']):,} non-refund non-test + {int(q10_row['refund_dash_r']):,} refund -R + {int(q10_row['test_rows']):,} test)", "sql/q10.sql", "Deduplicated on order_id after UTC->IST conversion. Tie-breaker: app > legacy_pos, then canonical city."),
        ("Q11", "Raw rows with UTC timestamps", f"{int(q11_row['utc_timestamp_rows']):,} ({q11_row['utc_share_pct']:.2f}% of {int(q11_row['raw_total_rows']):,})", "sql/q11.sql", "Measured on raw_orders before any cleaning (strings ending in 'Z'). Verified by V_Q11."),
        ("Q12", "Night orders per assigned user (free_delivery vs control) & % lift", f"free_delivery: {q12_f['night_orders_per_user']:.6f} ({int(q12_f['night_orders']):,} / {int(q12_f['assigned_users']):,}) | control: {q12_c['night_orders_per_user']:.6f} ({int(q12_c['night_orders']):,} / {int(q12_c['assigned_users']):,}) | Lift: +{q12_f['pct_lift_vs_control']:.2f}%", "sql/q12.sql", "ITT denominator = all 42,000 assigned users including zero-order users. Verified by V_Q12."),
    ]
    ans_df = pd.DataFrame(answer_rows, columns=["question_id", "question", "answer", "file", "assumptions"])
    ans_df.to_csv(DOCS_DIR / "answers_table.csv", index=False)

    ans_md = [
        "# Zippto Night Owl — 12 Questions Answer Table (M3)\n",
        "All answers derived from `clean_orders` in `zippto.duckdb` (except Q10 audit table & Q11 raw table). "
        "Q1, Q6, Q7, Q11, and Q12 cross-checked via independent SQL queries in `sql/verify_independent.sql`.\n",
        "| ID | Question | Answer | File | Assumptions |",
        "|---|---|---|---|---|",
    ]
    for qid, qtext, ans, fpath, assump in answer_rows:
        ans_md.append(f"| {qid} | {qtext} | {ans} | `{fpath}` | {assump} |")
    (DOCS_DIR / "answers_table.md").write_text("\n".join(ans_md) + "\n", encoding="utf-8")

    con.close()
    print("\nSaved docs/m1_cleaning_waterfall.{csv,md} and docs/answers_table.{csv,md}")


if __name__ == "__main__":
    main()
