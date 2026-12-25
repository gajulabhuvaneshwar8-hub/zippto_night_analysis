"""
scripts/verify_submission.py
Automated end-to-end verification suite for the Zippto Night Owl repository.
Asserts:
  1. Cleaning waterfall balances & matches app/data/audit_summary.json (all checks PASS).
  2. Order economics & store-night P&L reconcile to Parquet within ₹0.01.
  3. Mirror files match byte-for-byte (docs/ vs app/data/ and root vs app/requirements.txt).
  4. Headline KPIs appear consistently in docs/cfo_memo.md & docs/report.md.
  5. app/queries.py passes default, single-city, single-hour-band, and empty-filter smoke tests with zero NaNs/crashes.
  6. Zero hardcoded local paths (e.g. C:\\, /Users/, /home/, OneDrive) in app/, sql/, notebooks/, scripts/.
"""

from pathlib import Path
import hashlib
import json
import py_compile
import re
import sys
import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import queries as q

passed = 0
failed = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"  [PASS] {name}" + (f" ({detail})" if detail else ""))
    else:
        failed += 1
        print(f"  [FAIL] {name}" + (f" — {detail}" if detail else ""))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print("=== 1. COMPILE CHECK ===")
    for pyf in [
        ROOT / "app" / "queries.py",
        ROOT / "app" / "analyst_sql_guard.py",
        ROOT / "app" / "analyst_charts.py",
        ROOT / "app" / "analyst_context.py",
        ROOT / "app" / "alerts.py",
        ROOT / "app" / "cfo_pdf.py",
        ROOT / "app" / "weekly_report.py",
        ROOT / "app" / "voice_analyst.py",
        ROOT / "app" / "ml_module.py",
        ROOT / "app" / "auth.py",
        ROOT / "app" / "auth_ui.py",
        ROOT / "scripts" / "migrate_auth_sqlite_to_postgres.py",
        ROOT / "app" / "ai_analyst.py",
        ROOT / "app" / "streamlit_app.py",
    ]:
        try:
            py_compile.compile(str(pyf), doraise=True)
            check(f"py_compile {pyf.relative_to(ROOT)}", True)
        except py_compile.PyCompileError as e:
            check(f"py_compile {pyf.relative_to(ROOT)}", False, str(e))

    print("\n=== 2. WATERFALL & AUDIT_SUMMARY.JSON ===")
    audit = json.loads((ROOT / "app" / "data" / "audit_summary.json").read_text(encoding="utf-8"))
    check("audit_summary.json overall_status == PASS", audit.get("overall_status") == "PASS",
          f"{audit.get('checks_passed')}/{audit.get('checks_total')}")
    wf = pd.read_csv(ROOT / "docs" / "m1_cleaning_waterfall.csv")
    calc_final = int(wf.loc[wf["step"] == 1, "rows_remaining"].iloc[0]) - int(wf["rows_removed"].sum())
    actual_final = int(wf.loc[wf["step"] == 6, "rows_remaining"].iloc[0])
    check("Waterfall arithmetic balances", calc_final == actual_final, f"{calc_final:,} == {actual_final:,}")
    check("Waterfall matches audit_summary clean_delivered_rows",
          actual_final == audit.get("clean_delivered_rows"), f"{actual_final:,} vs {audit.get('clean_delivered_rows')}")

    print("\n=== 3. UNIT ECONOMICS & PARQUET RECONCILIATION (<= ₹0.01) ===")
    con_app = q.get_connection()
    pq_night_cm = float(con_app.execute("SELECT SUM(cm_opt_a) FROM order_economics WHERE since_launch AND is_night;").fetchone()[0])
    pq_sc_alloc = float(con_app.execute("SELECT SUM(night_store_cost_allocated) FROM order_economics WHERE since_launch AND is_night;").fetchone()[0])
    pq_snc_tot = float(con_app.execute("SELECT SUM(store_night_cost) FROM store_night_calendar;").fetchone()[0])
    sn_profit = pd.read_csv(ROOT / "docs" / "m2_actual_store_night_profit.csv")
    doc_night_cm = float(sn_profit.loc[sn_profit["city"] == "ALL CITIES", "total_profit_inr"].iloc[0])
    check("Allocated store cost == calendar total (<= ₹0.01)", abs(pq_sc_alloc - pq_snc_tot) <= 0.01,
          f"₹{pq_sc_alloc:,.2f} vs ₹{pq_snc_tot:,.2f}")
    check("Parquet night CM == m2_actual_store_night_profit (<= ₹0.01)", abs(pq_night_cm - doc_night_cm) <= 0.01,
          f"₹{pq_night_cm:,.2f} vs ₹{doc_night_cm:,.2f}")

    if (ROOT / "zippto.duckdb").exists():
        con_db = duckdb.connect(str(ROOT / "zippto.duckdb"), read_only=True)
        db_cnt = int(con_db.execute("SELECT COUNT(*) FROM clean_orders;").fetchone()[0])
        pq_cnt = int(con_app.execute("SELECT COUNT(*) FROM order_economics;").fetchone()[0])
        check("Parquet rows == zippto.duckdb clean_orders", db_cnt == pq_cnt, f"{pq_cnt:,} vs {db_cnt:,}")
        con_db.close()

    print("\n=== 4. MIRROR BYTE-FOR-BYTE PARITY ===")
    pairs = [
        ("docs/answers_table.csv", "app/data/answers_table.csv"),
        ("docs/m4_weekly_lift.csv", "app/data/m4_weekly_lift.csv"),
        ("docs/m1_cleaning_waterfall.csv", "app/data/m1_cleaning_waterfall.csv"),
        ("docs/m2_actual_store_night_profit.csv", "app/data/m2_actual_store_night_profit.csv"),
        ("docs/m2_breakeven_by_city.csv", "app/data/m2_breakeven_by_city.csv"),
        ("docs/m4_experiment_effects.csv", "app/data/m4_experiment_effects.csv"),
        ("docs/m4_drop_waiver_city_ci_and_pooled.csv", "app/data/m4_drop_waiver_city_ci_and_pooled.csv"),
        ("docs/m4_steady_state_counterfactual.csv", "app/data/m4_steady_state_counterfactual.csv"),
        ("docs/bonus_day_habit_did.csv", "app/data/bonus_day_habit_did.csv"),
        ("docs/bonus_forecast_backtest.csv", "app/data/bonus_forecast_backtest.csv"),
        ("docs/bonus_forecast_wk17_20.csv", "app/data/bonus_forecast_wk17_20.csv"),
        ("docs/bonus_forecast_margin_wk17_20.csv", "app/data/bonus_forecast_margin_wk17_20.csv"),
        ("docs/bonus_consolidation_sla_stress.csv", "app/data/bonus_consolidation_sla_stress.csv"),
        ("docs/bonus_waiver_breakeven_and_sla.csv", "app/data/bonus_waiver_breakeven_and_sla.csv"),
        ("requirements.txt", "app/requirements.txt"),
    ]
    for a, b in pairs:
        pa, pb = ROOT / a, ROOT / b
        ok = pa.exists() and pb.exists() and (sha256(pa) == sha256(pb))
        check(f"Mirror parity: {a} == {b}", ok)

    print("\n=== 5. HEADLINE KPI PARITY IN MEMO & REPORT ===")
    memo = (ROOT / "docs" / "cfo_memo.md").read_text(encoding="utf-8")
    report = (ROOT / "docs" / "report.md").read_text(encoding="utf-8")
    for token in ["₹−631,513", "₹−21.52", "15.74%", "₹−12.48", "−0.03%", "−21.42%"]:
        check(f"cfo_memo.md contains verified KPI '{token}'", token in memo)
    for token in ["316,981", "3,702", "102,224", "85.72%", "₹−631,513.43", "₹−12.48", "p = 0.7860", "−21.42%"]:
        check(f"report.md contains verified KPI '{token}'", token in report)

    print("\n=== 6. DASHBOARD QUERIES SMOKE TESTS ===")
    rec = q.run_reconciliation(con_app)
    n_rec_ok = int((rec["Status"] == "✅ Match").sum())
    check("Reconciliation 12/12 exact matches", n_rec_ok == 12, f"{n_rec_ok}/12")

    all_cities = ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]
    all_bands = ["00-01", "01-02", "02-03", "03-04", "06-11", "11-16", "16-22", "22-24"]
    # Default state
    w_def = q.build_where(True, all_cities, all_bands, (9, 16), ["free_delivery", "control"])
    k_def = q.query_kpis(con_app, w_def, "cm_opt_a")
    check("Default KPI orders == 173,726", k_def["orders"] == 173726, str(k_def["orders"]))
    # Single city
    w_c = q.build_where(True, ["Bengaluru"], all_bands, (9, 16), ["free_delivery", "control"])
    k_c = q.query_kpis(con_app, w_c, "cm_opt_a")
    check("Single-city query (Bengaluru) valid", k_c["orders"] > 0 and k_c["aov"] is not None, str(k_c["orders"]))
    check("query_by_store returns rows", len(q.query_by_store(con_app, w_c, "cm_opt_a", "Bengaluru")) == 7)
    check("query_by_hour returns rows", len(q.query_by_hour(con_app, w_c, "cm_opt_a", "SBEN00")) > 0)
    # Single hour band
    w_h = q.build_where(True, all_cities, ["00-01"], (9, 16), ["control"])
    k_h = q.query_kpis(con_app, w_h, "cm_opt_b")
    check("Single-hour-band query (00-01, control) valid", k_h["orders"] > 0 and k_h["margin_per_order"] is not None, str(k_h["orders"]))
    # Empty filter state (must NOT raise ZeroDivisionError or crash)
    w_emp = q.build_where(True, [], all_bands, (9, 16), ["control"])
    k_emp = q.query_kpis(con_app, w_emp, "cm_opt_a")
    check("Empty-filter KPIs return 0 / None safely", k_emp["orders"] == 0 and k_emp["aov"] is None and k_emp["margin_per_order"] is None)
    check("Empty-filter query_by_city empty DF", q.query_by_city(con_app, w_emp, "cm_opt_a").empty)
    check("Empty-filter query_experiment_summary empty DF", q.query_experiment_summary(con_app, [], (9, 16)).empty)

    print("\n=== 7. HARDCODED LOCAL PATH SCAN ===")
    pat = re.compile(r"(?:[A-Za-z]:\\(?:Users|Program Files|Windows|Temp|OneDrive)|/Users/|/home/|OneDrive)", re.I)
    offenders = []
    for folder in ["app", "sql", "notebooks", "scripts"]:
        for f in sorted((ROOT / folder).rglob("*")):
            if f.is_file() and f.suffix in (".py", ".sql", ".txt", ".md"):
                if f.name == "verify_submission.py":
                    continue
                txt = f.read_text(encoding="utf-8", errors="ignore")
                for i, line in enumerate(txt.splitlines(), 1):
                    if pat.search(line):
                        offenders.append(f"{f.relative_to(ROOT)}:L{i}: {line.strip()[:80]}")
    check("Zero hardcoded local paths in app/, sql/, notebooks/, scripts/", len(offenders) == 0, "; ".join(offenders))

    print("\n=== 8. AI BUSINESS ANALYST EVAL SUITE ===")
    import os
    import subprocess
    sub_env = os.environ.copy()
    sub_env["PYTHONUTF8"] = "1"
    sub_env["PYTHONIOENCODING"] = "utf-8"
    try:
        t_res = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "test_ai_analyst.py")],
            cwd=str(ROOT),
            env=sub_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        out_tail = "\n".join(t_res.stdout.strip().splitlines()[-3:]) if t_res.stdout.strip() else "(no stdout)"
        if t_res.returncode == 0:
            check("scripts/test_ai_analyst.py exits 0", True, f"stdout tail: {t_res.stdout.strip().splitlines()[-1]}")
        else:
            check(
                "scripts/test_ai_analyst.py exits 0",
                False,
                f"returncode={t_res.returncode}\nSTDERR:\n{t_res.stderr.strip()}\nSTDOUT TAIL:\n{out_tail}",
            )
    except Exception as exc:
        check("scripts/test_ai_analyst.py exits 0", False, f"{type(exc).__name__}: {exc}")

    print("\n=== 9. BI SUITE V2 EVAL (CHARTS, FOLLOW-UPS, ALERTS, PDF) ===")
    try:
        b_res = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "test_bi_suite.py")],
            cwd=str(ROOT),
            env=sub_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        b_tail = "\n".join(b_res.stdout.strip().splitlines()[-3:]) if b_res.stdout.strip() else "(no stdout)"
        if b_res.returncode == 0:
            check("scripts/test_bi_suite.py exits 0", True, f"stdout tail: {b_res.stdout.strip().splitlines()[-1]}")
        else:
            check(
                "scripts/test_bi_suite.py exits 0",
                False,
                f"returncode={b_res.returncode}\nSTDERR:\n{b_res.stderr.strip()}\nSTDOUT TAIL:\n{b_tail}",
            )
    except Exception as exc:
        check("scripts/test_bi_suite.py exits 0", False, f"{type(exc).__name__}: {exc}")

    print("\n=== 10. V3 FEATURES EVAL (WEEKLY REPORT, VOICE, ML & DRIFT) ===")
    try:
        v_res = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "test_v3_features.py")],
            cwd=str(ROOT),
            env=sub_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        v_tail = "\n".join(v_res.stdout.strip().splitlines()[-3:]) if v_res.stdout.strip() else "(no stdout)"
        if v_res.returncode == 0:
            check("scripts/test_v3_features.py exits 0", True, f"stdout tail: {v_res.stdout.strip().splitlines()[-1]}")
        else:
            check(
                "scripts/test_v3_features.py exits 0",
                False,
                f"returncode={v_res.returncode}\nSTDERR:\n{v_res.stderr.strip()}\nSTDOUT TAIL:\n{v_tail}",
            )
    except Exception as exc:
        check("scripts/test_v3_features.py exits 0", False, f"{type(exc).__name__}: {exc}")

    print("\n=== 11. AUTHENTICATION & RBAC EVAL SUITE ===")
    try:
        a_res = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "test_auth.py")],
            cwd=str(ROOT),
            env=sub_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        a_tail = "\n".join(a_res.stdout.strip().splitlines()[-3:]) if a_res.stdout.strip() else "(no stdout)"
        if a_res.returncode == 0:
            check("scripts/test_auth.py exits 0", True, f"stdout tail: {a_res.stdout.strip().splitlines()[-1]}")
        else:
            check(
                "scripts/test_auth.py exits 0",
                False,
                f"returncode={a_res.returncode}\nSTDERR:\n{a_res.stderr.strip()}\nSTDOUT TAIL:\n{a_tail}",
            )
    except Exception as exc:
        check("scripts/test_auth.py exits 0", False, f"{type(exc).__name__}: {exc}")

    print("\n=== 11b. POSTGRESQL AUTH & MIGRATION EVAL SUITE ===")
    try:
        pg_res = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "test_auth_postgres.py")],
            cwd=str(ROOT),
            env=sub_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        pg_tail = "\n".join(pg_res.stdout.strip().splitlines()[-3:]) if pg_res.stdout.strip() else "(no stdout)"
        if pg_res.returncode == 0:
            check("scripts/test_auth_postgres.py exits 0", True, f"stdout tail: {pg_res.stdout.strip().splitlines()[-1]}")
        else:
            check(
                "scripts/test_auth_postgres.py exits 0",
                False,
                f"returncode={pg_res.returncode}\nSTDERR:\n{pg_res.stderr.strip()}\nSTDOUT TAIL:\n{pg_tail}",
            )
    except Exception as exc:
        check("scripts/test_auth_postgres.py exits 0", False, f"{type(exc).__name__}: {exc}")

    print("\n=== 12. TRACKED SECRETS & DB SAFETY CHECK ===")
    try:
        g_res = subprocess.run(
            ["git", "ls-files"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        tracked = [ln.strip() for ln in g_res.stdout.splitlines() if ln.strip()]
        bad_tracked = [
            f for f in tracked
            if f.endswith((".db", ".sqlite", ".sqlite3"))
            or f.endswith(".streamlit/secrets.toml")
            or f == ".env"
            or f.startswith(".auth_local/")
        ]
        check("No .db / .sqlite / secrets.toml / .env tracked in git", g_res.returncode == 0 and len(bad_tracked) == 0, str(bad_tracked))
    except Exception as exc:
        check("No .db / .sqlite / secrets.toml / .env tracked in git", False, f"{type(exc).__name__}: {exc}")

    print(f"\n=== SUMMARY: {passed} PASSED, {failed} FAILED ===")
    if failed > 0:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
