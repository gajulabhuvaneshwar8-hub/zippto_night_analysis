"""
DuckDB query helpers for the Zippto Night Owl dashboard (M5).
Uses RELATIVE paths only (resolved from this file's location) and reads
ONLY compact parquet files derived from clean_orders/order_economics.
Every rate/ratio is computed as SUM / SUM (never an average of averages).
"""

from pathlib import Path
import json
import duckdb
import pandas as pd

DATA_DIR = Path(__file__).resolve().parent / "data"
ORDERS_PQ = (DATA_DIR / "order_economics.parquet").as_posix()
CALENDAR_PQ = (DATA_DIR / "store_night_calendar.parquet").as_posix()
USERS_PQ = (DATA_DIR / "experiment_users.parquet").as_posix()
ANSWERS_CSV = DATA_DIR / "answers_table.csv"
AUDIT_JSON = DATA_DIR / "audit_summary.json"
WEEKLY_LIFT_CSV = DATA_DIR / "m4_weekly_lift.csv"
WATERFALL_CSV = DATA_DIR / "m1_cleaning_waterfall.csv"

MARGIN_COL_MAP = {
    "Option A — Cost-sheet literal (Primary)": "cm_opt_a",
    "Option B — Refund-adjusted (-22% margin)": "cm_opt_b",
    "Option C — Refund-adjusted (-100% refund)": "cm_opt_c",
}


def get_connection() -> duckdb.DuckDBPyConnection:
    """Create an in-memory DuckDB connection with views over the parquet files."""
    con = duckdb.connect(":memory:")
    con.execute(f"CREATE VIEW order_economics AS SELECT * FROM read_parquet('{ORDERS_PQ}');")
    con.execute(f"CREATE VIEW store_night_calendar AS SELECT * FROM read_parquet('{CALENDAR_PQ}');")
    con.execute(f"CREATE VIEW experiment_users AS SELECT * FROM read_parquet('{USERS_PQ}');")
    return con


def _in_clause(values: list[str]) -> str:
    """Safely quote a small list of string filter values (fixed UI options)."""
    escaped = ["'" + v.replace("'", "''") + "'" for v in values]
    return ", ".join(escaped)


def build_where(
    since_launch_only: bool,
    cities: list[str],
    hour_bands: list[str],
    week_range: tuple[int, int],
    exp_groups: list[str],
) -> str:
    clauses = [f"week BETWEEN {int(week_range[0])} AND {int(week_range[1])}"]
    if since_launch_only:
        clauses.append("since_launch = true")
    if cities:
        clauses.append(f"city IN ({_in_clause(cities)})")
    else:
        clauses.append("1 = 0")
    if hour_bands:
        clauses.append(f"hour_band IN ({_in_clause(hour_bands)})")
    else:
        clauses.append("1 = 0")
    if exp_groups:
        clauses.append(f"experiment_group IN ({_in_clause(exp_groups)})")
    else:
        clauses.append("1 = 0")
    return " AND ".join(clauses)


def query_kpis(
    con: duckdb.DuckDBPyConnection,
    where_sql: str,
    margin_col: str,
) -> dict:
    """Compute headline KPIs strictly as total/total from filtered rows."""
    row = con.execute(f"""
        WITH f AS (
            SELECT * FROM order_economics WHERE {where_sql}
        ),
        night_cust AS (
            SELECT customer_id, COUNT(*) AS n_night
            FROM f
            WHERE is_night = true
            GROUP BY customer_id
        )
        SELECT
            COUNT(*) AS orders,
            COALESCE(SUM(gmv), 0.0) AS gmv,
            COALESCE(SUM(net_gmv), 0.0) AS net_gmv,
            COALESCE(SUM(refund_amount), 0.0) AS refunds,
            CASE WHEN COUNT(*) > 0 THEN SUM(gmv) / COUNT(*) ELSE NULL END AS aov,
            CASE WHEN COUNT(*) > 0 THEN SUM({margin_col}) / COUNT(*) ELSE NULL END AS margin_per_order,
            CASE WHEN COUNT(*) > 0 THEN SUM(cm_before_store_opt_a) / COUNT(*) ELSE NULL END AS pre_store_margin_per_order,
            CASE WHEN COUNT(*) > 0 THEN 100.0 * SUM(CASE WHEN on_time THEN 1 ELSE 0 END) / COUNT(*) ELSE NULL END AS on_time_pct,
            CASE WHEN SUM(gmv) > 0 THEN 100.0 * SUM(refund_amount) / SUM(gmv) ELSE NULL END AS refund_rate_pct,
            (SELECT COUNT(*) FROM night_cust) AS night_customers,
            (SELECT COALESCE(SUM(CASE WHEN n_night >= 2 THEN 1 ELSE 0 END), 0) FROM night_cust) AS repeat_night_customers
        FROM f;
    """).df().iloc[0]

    nc = int(row["night_customers"])
    rc = int(row["repeat_night_customers"])
    repeat_pct = (100.0 * rc / nc) if nc > 0 else None
    return {
        "orders": int(row["orders"]),
        "gmv": float(row["gmv"]),
        "net_gmv": float(row["net_gmv"]),
        "refunds": float(row["refunds"]),
        "aov": None if pd.isna(row["aov"]) else float(row["aov"]),
        "margin_per_order": None if pd.isna(row["margin_per_order"]) else float(row["margin_per_order"]),
        "pre_store_margin_per_order": None if pd.isna(row["pre_store_margin_per_order"]) else float(row["pre_store_margin_per_order"]),
        "on_time_pct": None if pd.isna(row["on_time_pct"]) else float(row["on_time_pct"]),
        "refund_rate_pct": None if pd.isna(row["refund_rate_pct"]) else float(row["refund_rate_pct"]),
        "night_customers": nc,
        "repeat_night_customers": rc,
        "night_repeat_rate_pct": repeat_pct,
    }


def query_by_city(con: duckdb.DuckDBPyConnection, where_sql: str, margin_col: str) -> pd.DataFrame:
    return con.execute(f"""
        SELECT
            city,
            COUNT(*) AS orders,
            ROUND(SUM(gmv), 2) AS gmv,
            ROUND(SUM(net_gmv), 2) AS net_gmv,
            ROUND(SUM(gmv) / COUNT(*), 2) AS aov,
            ROUND(SUM(cm_before_store_opt_a) / COUNT(*), 2) AS pre_store_cm_per_order,
            ROUND(SUM({margin_col}) / COUNT(*), 2) AS margin_per_order,
            ROUND(100.0 * SUM(CASE WHEN on_time THEN 1 ELSE 0 END) / COUNT(*), 2) AS on_time_pct,
            ROUND(100.0 * SUM(refund_amount) / SUM(gmv), 2) AS refund_rate_pct
        FROM order_economics
        WHERE {where_sql}
        GROUP BY city
        ORDER BY orders DESC;
    """).df()


def query_by_store(con: duckdb.DuckDBPyConnection, where_sql: str, margin_col: str, city: str) -> pd.DataFrame:
    c_escaped = city.replace("'", "''")
    return con.execute(f"""
        SELECT
            store_id,
            COUNT(*) AS orders,
            ROUND(SUM(gmv), 2) AS gmv,
            ROUND(SUM(gmv) / COUNT(*), 2) AS aov,
            ROUND(SUM(cm_before_store_opt_a) / COUNT(*), 2) AS pre_store_cm_per_order,
            ROUND(SUM({margin_col}) / COUNT(*), 2) AS margin_per_order,
            ROUND(100.0 * SUM(CASE WHEN on_time THEN 1 ELSE 0 END) / COUNT(*), 2) AS on_time_pct
        FROM order_economics
        WHERE {where_sql} AND city = '{c_escaped}'
        GROUP BY store_id
        ORDER BY orders DESC;
    """).df()


def query_by_hour(con: duckdb.DuckDBPyConnection, where_sql: str, margin_col: str, store_id: str | None = None) -> pd.DataFrame:
    extra = f" AND store_id = '{store_id.replace(chr(39), chr(39)*2)}'" if store_id else ""
    return con.execute(f"""
        SELECT
            hour_ist,
            hour_band,
            COUNT(*) AS orders,
            ROUND(SUM(gmv) / COUNT(*), 2) AS aov,
            ROUND(SUM(cm_before_store_opt_a) / COUNT(*), 2) AS pre_store_cm_per_order,
            ROUND(SUM({margin_col}) / COUNT(*), 2) AS margin_per_order,
            ROUND(100.0 * SUM(CASE WHEN on_time THEN 1 ELSE 0 END) / COUNT(*), 2) AS on_time_pct
        FROM order_economics
        WHERE {where_sql}{extra}
        GROUP BY hour_ist, hour_band
        ORDER BY hour_ist;
    """).df()


def query_by_hour_band(con: duckdb.DuckDBPyConnection, where_sql: str, margin_col: str) -> pd.DataFrame:
    return con.execute(f"""
        SELECT
            hour_band,
            is_night,
            COUNT(*) AS orders,
            ROUND(SUM(gmv) / COUNT(*), 2) AS aov,
            ROUND(SUM(cm_before_store_opt_a) / COUNT(*), 2) AS pre_store_cm_per_order,
            ROUND(SUM({margin_col}) / COUNT(*), 2) AS margin_per_order,
            ROUND(100.0 * SUM(CASE WHEN on_time THEN 1 ELSE 0 END) / COUNT(*), 2) AS on_time_pct
        FROM order_economics
        WHERE {where_sql}
        GROUP BY hour_band, is_night
        ORDER BY hour_band;
    """).df()


def query_by_week(con: duckdb.DuckDBPyConnection, where_sql: str, margin_col: str) -> pd.DataFrame:
    return con.execute(f"""
        SELECT
            week,
            CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS period,
            COUNT(*) AS orders,
            ROUND(SUM(net_gmv), 2) AS net_gmv,
            ROUND(SUM({margin_col}) / COUNT(*), 2) AS margin_per_order
        FROM order_economics
        WHERE {where_sql}
        GROUP BY week, is_night
        ORDER BY week, period;
    """).df()


def query_experiment_summary(con: duckdb.DuckDBPyConnection, cities: list[str], week_range: tuple[int, int]) -> pd.DataFrame:
    """ITT night orders & pre-store margin per ASSIGNED user (denominator = all assigned users in selected cities)."""
    if not cities:
        return pd.DataFrame()
    city_sql = f"city IN ({_in_clause(cities)})"
    return con.execute(f"""
        WITH users_g AS (
            SELECT experiment_group, COUNT(*) AS assigned_users
            FROM experiment_users
            WHERE {city_sql}
            GROUP BY experiment_group
        ),
        ord_g AS (
            SELECT
                experiment_group,
                COUNT(*) AS night_orders,
                SUM(cm_before_store_opt_a) AS pre_store_margin
            FROM order_economics
            WHERE since_launch = true
              AND is_night = true
              AND week BETWEEN {int(week_range[0])} AND {int(week_range[1])}
              AND {city_sql}
            GROUP BY experiment_group
        )
        SELECT
            u.experiment_group,
            u.assigned_users,
            COALESCE(o.night_orders, 0) AS night_orders,
            ROUND(COALESCE(o.night_orders, 0)::DOUBLE / u.assigned_users, 6) AS night_orders_per_user,
            ROUND(COALESCE(o.pre_store_margin, 0.0) / u.assigned_users, 2) AS pre_store_margin_per_user
        FROM users_g u
        LEFT JOIN ord_g o ON u.experiment_group = o.experiment_group
        ORDER BY u.experiment_group DESC;
    """).df()


def run_reconciliation(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Recompute ALL 12 answers from app/data/*.parquet (+ audit_summary.json) and compare vs answers_table.csv."""
    audit = json.loads(AUDIT_JSON.read_text(encoding="utf-8"))
    ref = pd.read_csv(ANSWERS_CSV).set_index("question_id")

    q1 = int(con.execute("SELECT COUNT(*) FROM order_economics;").fetchone()[0])
    q2_df = con.execute("""
        SELECT RANK() OVER (ORDER BY SUM(net_gmv) DESC) AS rk, city, ROUND(SUM(net_gmv), 2) AS ng
        FROM order_economics WHERE since_launch = true GROUP BY city ORDER BY rk;
    """).df()
    q2_str = "; ".join(f"{int(r['rk'])}. {r['city']}: ₹{r['ng']:,.2f}" for _, r in q2_df.iterrows())

    q3 = con.execute("""
        SELECT SUM(CASE WHEN is_night THEN 1 ELSE 0 END) AS n, COUNT(*) AS t
        FROM order_economics WHERE since_launch = true;
    """).fetchone()
    q3_str = f"{100.0 * q3[0] / q3[1]:.2f}% ({int(q3[0]):,} / {int(q3[1]):,})"

    q4 = con.execute("""
        SELECT is_night, ROUND(SUM(gmv) / COUNT(*), 2) AS aov
        FROM order_economics WHERE since_launch = true GROUP BY is_night;
    """).df().set_index("is_night")["aov"]
    q4_str = f"Night: ₹{q4[True]:.2f} | Day: ₹{q4[False]:.2f}"

    q5 = con.execute("""
        SELECT is_night,
               ROUND(100.0 * SUM(CASE WHEN on_time THEN 1 ELSE 0 END) / COUNT(*), 2) AS le_pct,
               ROUND(100.0 * SUM(CASE WHEN delivered_minutes < promised_minutes THEN 1 ELSE 0 END) / COUNT(*), 2) AS lt_pct
        FROM order_economics WHERE since_launch = true GROUP BY is_night;
    """).df().set_index("is_night")
    q5_str = f"Night: {q5.loc[True,'le_pct']:.2f}% | Day: {q5.loc[False,'le_pct']:.2f}% (strict '<': Night {q5.loc[True,'lt_pct']:.2f}%, Day {q5.loc[False,'lt_pct']:.2f}%)"

    q6 = con.execute("""
        SELECT is_night,
               ROUND(SUM(cm_opt_a) / COUNT(*), 2) AS a,
               ROUND(SUM(cm_opt_b) / COUNT(*), 2) AS b,
               ROUND(SUM(cm_opt_c) / COUNT(*), 2) AS c
        FROM order_economics WHERE since_launch = true GROUP BY is_night;
    """).df().set_index("is_night")
    q6_str = (
        f"Option A (primary): Night ₹{q6.loc[True,'a']:.2f} | Day ₹{q6.loc[False,'a']:.2f} "
        f"(Opt B: ₹{q6.loc[True,'b']:.2f} / ₹{q6.loc[False,'b']:.2f}; Opt C: ₹{q6.loc[True,'c']:.2f} / ₹{q6.loc[False,'c']:.2f})"
    )

    q7 = con.execute("""
        SELECT city,
               ROUND(SUM(cm_opt_a) / COUNT(*), 2) AS a,
               ROUND(SUM(cm_opt_b) / COUNT(*), 2) AS b,
               ROUND(SUM(cm_opt_c) / COUNT(*), 2) AS c
        FROM order_economics WHERE since_launch = true AND is_night = true
        GROUP BY city ORDER BY a ASC LIMIT 1;
    """).df().iloc[0]
    q7_str = f"{q7['city']} (Opt A: ₹{q7['a']:.2f}; Opt B: ₹{q7['b']:.2f}; Opt C: ₹{q7['c']:.2f})"

    q8 = con.execute("""
        WITH nc AS (
            SELECT customer_id, COUNT(*) AS n_night
            FROM order_economics WHERE since_launch = true AND is_night = true
            GROUP BY customer_id
        ),
        any_o AS (
            SELECT nc.customer_id, nc.n_night, COUNT(*) AS n_any
            FROM nc JOIN order_economics c ON nc.customer_id = c.customer_id AND c.since_launch = true
            GROUP BY nc.customer_id, nc.n_night
        )
        SELECT COUNT(*) AS nc,
               SUM(CASE WHEN n_night >= 2 THEN 1 ELSE 0 END) AS r_n,
               SUM(CASE WHEN n_any >= 2 THEN 1 ELSE 0 END) AS r_a
        FROM any_o;
    """).fetchone()
    q8_str = (
        f"{100.0 * q8[1] / q8[0]:.2f}% ({int(q8[1]):,} / {int(q8[0]):,}) "
        f"[Sensitivity — 2+ orders of ANY kind since launch: {100.0 * q8[2] / q8[0]:.2f}% ({int(q8[2]):,} / {int(q8[0]):,})]"
    )

    q9 = con.execute("""
        SELECT is_night, ROUND(100.0 * SUM(refund_amount) / SUM(gmv), 2) AS rr
        FROM order_economics WHERE since_launch = true GROUP BY is_night;
    """).df().set_index("is_night")["rr"]
    q9_str = f"Night: {q9[True]:.2f}% | Day: {q9[False]:.2f}%"

    q10_str = (
        f"{audit['q10_total']:,} ({audit['q10_non_refund_non_test']:,} non-refund non-test "
        f"+ {audit['q10_refund_dash_r']:,} refund -R + {audit['q10_test_rows']:,} test)"
    )
    q11_str = f"{audit['q11_utc_rows']:,} ({100.0 * audit['q11_utc_rows'] / audit['raw_total_rows']:.2f}% of {audit['raw_total_rows']:,})"

    exp = con.execute("""
        WITH u AS (SELECT experiment_group, COUNT(*) AS nu FROM experiment_users GROUP BY experiment_group),
             o AS (SELECT experiment_group, COUNT(*) AS no FROM order_economics WHERE since_launch = true AND is_night = true GROUP BY experiment_group)
        SELECT u.experiment_group, u.nu, o.no, o.no::DOUBLE / u.nu AS opu
        FROM u JOIN o ON u.experiment_group = o.experiment_group;
    """).df().set_index("experiment_group")
    lift = (exp.loc["free_delivery", "opu"] / exp.loc["control", "opu"] - 1) * 100
    q12_str = (
        f"free_delivery: {exp.loc['free_delivery','opu']:.6f} ({int(exp.loc['free_delivery','no']):,} / {int(exp.loc['free_delivery','nu']):,}) | "
        f"control: {exp.loc['control','opu']:.6f} ({int(exp.loc['control','no']):,} / {int(exp.loc['control','nu']):,}) | "
        f"Lift: +{lift:.2f}%"
    )

    recomputed = {
        "Q1": f"{q1:,}",
        "Q2": q2_str,
        "Q3": q3_str,
        "Q4": q4_str,
        "Q5": q5_str,
        "Q6": q6_str,
        "Q7": q7_str,
        "Q8": q8_str,
        "Q9": q9_str,
        "Q10": q10_str,
        "Q11": q11_str,
        "Q12": q12_str,
    }
    rows = []
    for qid in [f"Q{i}" for i in range(1, 13)]:
        expected = str(ref.loc[qid, "answer"])
        actual = recomputed[qid]
        rows.append({
            "ID": qid,
            "Question": ref.loc[qid, "question"],
            "App Recomputed": actual,
            "Reference (answers_table.csv)": expected,
            "Status": "✅ Match" if actual == expected else "❌ Diff",
        })
    return pd.DataFrame(rows)
