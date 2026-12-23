"""
Phase 1 Runner: Builds the DuckDB database (zippto.duckdb) from raw CSVs
using sql/00_load_raw.sql, sql/01_q11_utc_count.sql, sql/02_clean_orders.sql,
and sql/03_phase1_alternatives.sql. Prints all verification checks.
"""

from pathlib import Path
import duckdb

DB_PATH = Path("zippto.duckdb")


def run_sql_file(con: duckdb.DuckDBPyConnection, path: str) -> None:
    sql_text = Path(path).read_text(encoding="utf-8")
    con.execute(sql_text)


def show(con: duckdb.DuckDBPyConnection, title: str, query: str) -> None:
    print("\n" + "=" * 80)
    print(title)
    print("=" * 80)
    df = con.execute(query).df()
    print(df.to_string(index=False))


def main() -> None:
    con = duckdb.connect(str(DB_PATH))

    # Load raw tables (untouched CSVs)
    run_sql_file(con, "sql/00_load_raw.sql")

    # Q11 FIRST on raw_orders
    q11_sql = Path("sql/01_q11_utc_count.sql").read_text(encoding="utf-8")
    show(con, "Q11 (RAW TABLE): UTC Timestamp Count", q11_sql)

    # Full cleaning pipeline
    run_sql_file(con, "sql/02_clean_orders.sql")

    # M1 Waterfall
    show(con, "M1 CLEANING WATERFALL", "SELECT * FROM cleaning_waterfall ORDER BY step;")

    # Verify duplicate pairs: 0 seconds diff after UTC -> IST conversion
    show(con, "AUDIT: Duplicate Pairs After IST Conversion", """
        SELECT
            COUNT(*) AS total_dup_order_ids,
            SUM(CASE WHEN ts_diff_seconds = 0 THEN 1 ELSE 0 END) AS zero_sec_diff_pairs,
            SUM(CASE WHEN ts_diff_seconds > 0 THEN 1 ELSE 0 END) AS nonzero_sec_diff_pairs,
            SUM(CASE WHEN n_canonical_cities > 1 THEN 1 ELSE 0 END) AS diff_canonical_city,
            SUM(CASE WHEN n_gmv > 1 THEN 1 ELSE 0 END) AS diff_gmv,
            SUM(CASE WHEN n_status > 1 THEN 1 ELSE 0 END) AS diff_status,
            SUM(CASE WHEN n_delivered_minutes > 1 THEN 1 ELSE 0 END) AS diff_delivered_minutes
        FROM audit_dup_pairs;
    """)

    # Q10 breakdown
    show(con, "Q10 BREAKDOWN: Duplicate Rows Removed", """
        SELECT
            CASE
                WHEN RIGHT(order_id, 2) = '-R' THEN 'Refund (-R) duplicates'
                WHEN is_test = true THEN 'Test order duplicates (is_test=true)'
                ELSE 'Non-refund, non-test order duplicates'
            END AS bucket,
            status,
            COUNT(*) AS rows_removed
        FROM audit_removed_duplicates
        GROUP BY 1, 2
        ORDER BY 1, 2;
    """)

    show(con, "Q10 TIE-BREAKER AUDIT: Which copy was kept?", """
        SELECT
            source_system AS removed_source_system,
            COUNT(*) AS rows_removed
        FROM audit_removed_duplicates
        GROUP BY 1
        ORDER BY 1;
    """)

    # Orphan refunds
    show(con, "AUDIT: Orphan Refund Rows", "SELECT COUNT(*) AS orphan_refund_count FROM audit_orphan_refunds;")

    # Refund timestamp lag vs base order
    show(con, "AUDIT: Refund Timestamp vs Base Order (IST)", """
        SELECT
            COUNT(*) AS total_refunds,
            MIN(lag_minutes) AS min_lag_min,
            CAST(MEDIAN(lag_minutes) AS INT) AS p50_lag_min,
            MAX(lag_minutes) AS max_lag_min,
            SUM(CASE WHEN lag_minutes < 0 THEN 1 ELSE 0 END) AS refund_before_order,
            SUM(CASE WHEN base_is_night <> refund_is_night THEN 1 ELSE 0 END) AS flips_night_day,
            SUM(CASE WHEN base_since_launch <> refund_since_launch THEN 1 ELSE 0 END) AS flips_since_launch,
            SUM(CASE WHEN NOT same_city THEN 1 ELSE 0 END) AS city_mismatch
        FROM audit_refund_lag;
    """)

    # Inspect clean_orders schema, null check, impossible values, date range
    show(con, "CLEAN_ORDERS CHECK: Counts, Ranges, Nulls", """
        SELECT
            COUNT(*) AS total_rows,
            COUNT(DISTINCT order_id) AS distinct_order_ids,
            SUM(CASE WHEN customer_id IS NULL THEN 1 ELSE 0 END) AS null_customer,
            SUM(CASE WHEN city IS NULL THEN 1 ELSE 0 END) AS null_city,
            SUM(CASE WHEN experiment_group IS NULL THEN 1 ELSE 0 END) AS null_exp_group,
            SUM(CASE WHEN delivered_minutes <= 0 OR delivered_minutes > 60 THEN 1 ELSE 0 END) AS bad_delivered_min,
            SUM(CASE WHEN gmv <= 0 THEN 1 ELSE 0 END) AS bad_gmv,
            SUM(CASE WHEN refund_amount > gmv THEN 1 ELSE 0 END) AS refund_gt_gmv,
            SUM(CASE WHEN refund_amount > 0 THEN 1 ELSE 0 END) AS orders_with_refund,
            MIN(ordered_at_ist) AS min_ist,
            MAX(ordered_at_ist) AS max_ist,
            MIN(week) AS min_week,
            MAX(week) AS max_week
        FROM clean_orders;
    """)

    show(con, "CLEAN_ORDERS SAMPLE (3 rows)", "SELECT * FROM clean_orders LIMIT 3;")

    # Spot-check a refunded night order whose refund landed in a different night/day bucket
    show(con, "SANITY CHECK: Sample Refund Flipping Night/Day or Since-Launch", """
        SELECT
            r.base_order_id,
            r.refund_order_id,
            r.base_ordered_at_ist,
            r.refund_at_ist,
            r.lag_minutes,
            r.base_is_night,
            r.refund_is_night,
            r.base_since_launch,
            r.refund_since_launch,
            c.gmv,
            c.refund_amount,
            c.net_gmv
        FROM audit_refund_lag r
        JOIN clean_orders c ON r.base_order_id = c.order_id
        WHERE r.base_is_night <> r.refund_is_night
        ORDER BY r.base_ordered_at_ist
        LIMIT 3;
    """)

    # Spot-check one cross-system duplicate pair (O0000129)
    show(con, "SANITY CHECK: Cross-system Duplicate O0000129 (Raw vs Clean)", """
        SELECT order_id, source_system, created_at, city, gmv
        FROM raw_orders WHERE order_id = 'O0000129'
        ORDER BY source_system;
    """)
    show(con, "SANITY CHECK: O0000129 in clean_orders", """
        SELECT order_id, source_system, created_at_raw, ordered_at_ist, city, gmv, refund_amount, net_gmv
        FROM clean_orders WHERE order_id = 'O0000129';
    """)

    # Alternatives (run each statement in 03_phase1_alternatives.sql separately)
    alt_text = Path("sql/03_phase1_alternatives.sql").read_text(encoding="utf-8")
    stmts = [s.strip() for s in alt_text.split(";") if s.strip() and not all(line.strip().startswith("--") for line in s.strip().splitlines())]
    for i, stmt in enumerate(stmts, 1):
        show(con, f"ALTERNATIVE CHECK {i}", stmt)

    con.close()
    print(f"\nSaved DuckDB database to {DB_PATH.resolve()}")


if __name__ == "__main__":
    main()
