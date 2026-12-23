"""
Exports compact Parquet datasets from zippto.duckdb into app/data/ for the
Streamlit Community Cloud dashboard (M5). Also writes app/data/audit_summary.json
(Q10/Q11 metadata from raw/audit tables) and copies docs/answers_table.csv so
the app deploys self-contained using relative paths only.
"""

from pathlib import Path
import json
import shutil
import duckdb

DB_PATH = Path("zippto.duckdb")
OUT_DIR = Path("app/data")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB_PATH))

    # 1. Compact order_economics parquet (only columns needed by dashboard)
    con.execute(f"""
        COPY (
            SELECT
                order_id,
                customer_id,
                store_id,
                city,
                order_date,
                hour_ist,
                is_night,
                hour_band,
                week,
                since_launch,
                gmv,
                discount,
                delivery_fee,
                refund_amount,
                net_gmv,
                promised_minutes,
                delivered_minutes,
                on_time,
                experiment_group,
                rider_cost,
                packaging_cost,
                night_store_cost_allocated,
                net_rev_opt_a,
                cm_before_store_opt_a,
                cm_opt_a,
                cm_opt_b,
                cm_opt_c
            FROM order_economics
        ) TO '{(OUT_DIR / "order_economics.parquet").as_posix()}'
        (FORMAT PARQUET, COMPRESSION ZSTD);
    """)

    # 2. store_night_calendar parquet (896 rows)
    con.execute(f"""
        COPY (
            SELECT store_id, city, night_date, store_night_cost, night_orders
            FROM store_night_calendar
        ) TO '{(OUT_DIR / "store_night_calendar.parquet").as_posix()}'
        (FORMAT PARQUET, COMPRESSION ZSTD);
    """)

    # 3. experiment_users parquet (42,000 rows — needed for ITT denominators)
    con.execute(f"""
        COPY (
            SELECT
                customer_id,
                experiment_group,
                city,
                post_night_orders,
                converted_night,
                post_night_cm_before_store,
                post_day_orders
            FROM user_experiment_table
        ) TO '{(OUT_DIR / "experiment_users.parquet").as_posix()}'
        (FORMAT PARQUET, COMPRESSION ZSTD);
    """)

    # 4. Small JSON metadata for Q10 & Q11 on the Reconciliation page
    q10 = con.execute("SELECT * FROM audit_removed_duplicates;").df()
    q11 = con.execute("""
        SELECT
            COUNT(*) AS raw_total_rows,
            SUM(CASE WHEN RIGHT(created_at, 1) = 'Z' THEN 1 ELSE 0 END) AS utc_timestamp_rows
        FROM raw_orders;
    """).df().iloc[0]
    audit = {
        "raw_total_rows": int(q11["raw_total_rows"]),
        "q11_utc_rows": int(q11["utc_timestamp_rows"]),
        "q10_total": int(len(q10)),
        "q10_non_refund_non_test": int(((~q10["order_id"].str.endswith("-R")) & (~q10["is_test"])).sum()),
        "q10_refund_dash_r": int(q10["order_id"].str.endswith("-R").sum()),
        "q10_test_rows": int(q10["is_test"].sum()),
    }
    (OUT_DIR / "audit_summary.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")

    # 5. Copy answers_table.csv and weekly lift csv into app/data/
    shutil.copy2("docs/answers_table.csv", OUT_DIR / "answers_table.csv")
    shutil.copy2("docs/m4_weekly_lift.csv", OUT_DIR / "m4_weekly_lift.csv")

    con.close()

    total_bytes = 0
    print("Exported files in app/data/:")
    for p in sorted(OUT_DIR.iterdir()):
        sz = p.stat().st_size
        total_bytes += sz
        print(f"  {p.name:30s} {sz/1024:8.1f} KB")
    print(f"Total size: {total_bytes/1024/1024:.2f} MB")


if __name__ == "__main__":
    main()
