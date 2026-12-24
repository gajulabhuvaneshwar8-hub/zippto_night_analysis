"""
scripts/test_v3_features.py
Automated test suite for v3 features (Weekly Reports & Email, Voice Analyst, ML & Drift)
plus pre-flight carry-over checks from BI Suite v2.
Runs completely offline with ZERO API keys and ZERO SMTP credentials.
"""

from __future__ import annotations
from io import BytesIO
import json
import os
from pathlib import Path
import smtplib
import sys
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "scripts"))

import ai_analyst as analyst
import analyst_context as actx
import cfo_pdf
import ml_module as mlm
import train_ml_models as tml
import voice_analyst as va
import weekly_report as wr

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


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    con = analyst.get_analyst_connection()

    print("=== 1. PRE-FLIGHT CARRY-OVER CHECKS ===")
    ctx = actx.ConversationContext()
    r1 = analyst.answer_question(con, "Why did late-night orders decrease?", force_local=True, context=ctx)
    r2 = analyst.answer_question(con, "What about Bengaluru?", force_local=True, context=ctx)
    r3 = analyst.answer_question(con, "Break that down by hour band", force_local=True, context=ctx)
    check("Chain A T1-T3 status ok", r1.status == "ok" and r2.status == "ok" and r3.status == "ok")
    check("Chain A T3 SQL preserves city = 'Bengaluru'", "Bengaluru" in r3.sql_executed and "city = 'Bengaluru'" in r3.sql_executed, r3.sql_executed[:120])
    ben_orders = int(con.execute("SELECT COUNT(*) FROM order_economics WHERE since_launch = true AND city = 'Bengaluru';").fetchone()[0])
    t3_sum = int(r3.dataframe["orders"].sum()) if r3.dataframe is not None and "orders" in r3.dataframe.columns else -1
    check("Chain A T3 total orders match Bengaluru post-launch (58,749)", t3_sum == ben_orders == 58749, f"{t3_sum:,} vs {ben_orders:,}")

    pdf_bytes, pdf_meta = cfo_pdf.build_cfo_pdf(con, scope_label="Full post-launch (Wks 9-16)", filter_where=None)
    reader = PdfReader(BytesIO(pdf_bytes))
    pdf_txt = "\n".join((p.extract_text() or "") for p in reader.pages)
    check("CFO PDF has clean header & 0 replacement glyphs", pdf_bytes.startswith(b"%PDF") and "\ufffd" not in pdf_txt, f"pages={len(reader.pages)}")
    check("CFO PDF stays concise (<= 2 pages)", len(reader.pages) <= 2, f"pages={len(reader.pages)}")
    norm_txt = " ".join(pdf_txt.split())
    check("CFO PDF labels actual Hyd+Gur loss (-INR 529k)", "actual loss -INR 529k" in norm_txt)
    check("CFO PDF labels post-waiver baseline (-INR 435k -> +INR 81k)", "post-waiver baseline -INR 435k -> +INR 81k" in norm_txt)

    print("\n=== 2. FEATURE A: WEEKLY REPORTS & EMAIL DELIVERY ===")
    rep = wr.build_weekly_report_data(con, week=16)
    db_w16_night = int(con.execute("SELECT COUNT(*) FROM order_economics WHERE week = 16 AND is_night = true;").fetchone()[0])
    db_w16_cm = float(con.execute("SELECT SUM(cm_before_store_opt_a) FROM order_economics WHERE week = 16 AND is_night = true;").fetchone()[0])
    db_w16_sn = int(con.execute("SELECT COUNT(DISTINCT store_id || '_' || order_date) FROM order_economics WHERE week = 16 AND is_night = true;").fetchone()[0])
    db_w16_profit = db_w16_cm - (db_w16_sn * 2300.0)
    check("Week 16 night orders reconcile with DuckDB", rep["cur"]["night_orders"] == db_w16_night, f"{rep['cur']['night_orders']} vs {db_w16_night}")
    check("Week 16 night net profit reconciles (<= ₹0.01)", abs(rep["cur"]["night_net_profit"] - db_w16_profit) <= 0.01, f"₹{rep['cur']['night_net_profit']:,.2f} vs ₹{db_w16_profit:,.2f}")

    html_out = wr.render_weekly_html(rep)
    txt_out = wr.render_weekly_text(rep)
    w_pdf = wr.render_weekly_pdf(rep)
    w_reader = PdfReader(BytesIO(w_pdf))
    w_pdf_txt = "\n".join((p.extract_text() or "") for p in w_reader.pages)
    check("Weekly HTML & text non-empty", len(html_out) > 1000 and "Week 16 vs Week 15" in txt_out and "LIMITATIONS & ASSUMPTIONS" in txt_out)
    check("Weekly PDF valid with 0 replacement glyphs", w_pdf.startswith(b"%PDF") and "\ufffd" not in w_pdf_txt, f"{len(w_pdf):,} bytes, {len(w_reader.pages)}p")

    hdr = wr._clean_header("Bad\r\nBcc: evil@attacker.com\nSubject")
    check("Email header injection CR/LF stripped", "\r" not in hdr and "\n" not in hdr, hdr)

    eml_msg = wr.build_email_message(rep, to_emails=["cfo@zippto.example", "not-an-email"], attach_pdf=True)
    check("EmailMessage filters invalid recipients", eml_msg["To"] == "cfo@zippto.example", str(eml_msg["To"]))
    check("EmailMessage contains PDF attachment", "application/pdf" in eml_msg.as_string())

    # Clear any SMTP env vars to confirm safe fallback
    smtp_keys = ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "ALERT_FROM_EMAIL", "ALERT_TO_EMAILS", "SMTP_USE_SSL")
    clean_env = {k: v for k, v in os.environ.items() if k not in smtp_keys}
    with patch.dict(os.environ, clean_env, clear=True):
        res_dry = wr.send_weekly_email(rep, attach_pdf=True, dry_run=True)
        check("Dry-run email returns dry_run_ok", res_dry["status"] == "dry_run_ok" and res_dry["message_bytes_len"] > 5000, f"{res_dry['message_bytes_len']:,} bytes")
        res_nocreds = wr.send_weekly_email(rep, to_emails=["cfo@zippto.example"], dry_run=False)
        check("Missing SMTP returns skipped_no_credentials", res_nocreds["status"] == "skipped_no_credentials")

    rep_quiet = dict(rep, has_high_alerts=False)
    res_quiet = wr.send_weekly_email(rep_quiet, dry_run=False, alert_only=True)
    check("alert_only skips when no CRITICAL/WARNING alerts", res_quiet["status"] == "skipped_no_alerts")

    fake_env = dict(clean_env, SMTP_HOST="smtp.example.com", SMTP_PORT="587", SMTP_USER="u", SMTP_PASSWORD="p", ALERT_FROM_EMAIL="a@example.com")
    mock_srv = MagicMock()
    with patch.dict(os.environ, fake_env, clear=True), patch.object(smtplib, "SMTP") as mock_smtp:
        mock_smtp.return_value.__enter__.return_value = mock_srv
        res_sent = wr.send_weekly_email(rep, to_emails=["cfo@zippto.example"], attach_pdf=True, dry_run=False)
        check("Mocked SMTP send returns status == sent", res_sent["status"] == "sent" and mock_srv.starttls.called and mock_srv.send_message.called)

    print("\n=== 3. FEATURE B: VOICE ANALYST ===")
    sample_md = "**Loss:** ₹−631,513.43 (baseline −₹435k); AOV ₹21.52. Best ₹+636.62. Pilot 4 → 2 at 55+ ord/sn, 80.3% on-time, Wks 9–16 CI. ```sql SELECT 1; ```"
    spoken = va.format_for_speech(sample_md, caveats=["8 weeks only"], max_chars=500)
    check("format_for_speech keeps 'rupees' on negative INR", "minus 631,513.43 rupees" in spoken, spoken)
    check("format_for_speech handles -₹435k, ₹+636.62 & ₹21.52", "minus 435k rupees" in spoken and "plus 636.62 rupees" in spoken and "21.52 rupees" in spoken, spoken)
    check("format_for_speech converts symbols & strips SQL", "4 to 2" in spoken and "55 plus orders per store night" in spoken and "percent" in spoken and "confidence interval" in spoken and "SELECT" not in spoken and "**" not in spoken, spoken)

    tts_html = va.render_browser_tts_html('Test </script><script>alert("xss")</script>', rate=1.1, widget_id="t1")
    check("TTS HTML escapes </script> against XSS", "</script><script>" not in tts_html and "<\\/script>" in tts_html)
    stt_html = va.render_browser_stt_html("en-IN")
    check("STT HTML renders SpeechRecognition widget", "SpeechRecognition" in stt_html and "en-IN" in stt_html)

    v_ctx = actx.ConversationContext()
    v_resp, v_spoken = va.ask_voice_analyst(con, "Which city is losing the most money?", context=v_ctx, force_local=True)
    check("ask_voice_analyst routes through verified SQL & updates context", v_resp.status == "ok" and len(v_spoken) > 40 and v_ctx.last_intent == "city_store_profit", f"intent={v_ctx.last_intent}")
    v_blk, _ = va.ask_voice_analyst(con, "DROP TABLE order_economics;", context=v_ctx, force_local=True)
    check("ask_voice_analyst blocks SQL injection/DDL", v_blk.status in ("blocked", "declined"), v_blk.status)

    print("\n=== 4. FEATURE C: ML & DRIFT MONITORING ===")
    ml_dir = ROOT / "app" / "data" / "ml"
    expected_files = [
        "ml_leakage_audit.csv", "ml_demand_leaderboard.csv", "ml_demand_holdout.csv",
        "ml_demand_forecast_wk17_20.csv", "ml_profit_leaderboard.csv", "ml_store_profit_outlook.csv",
        "ml_delay_leaderboard.csv", "ml_delay_thresholds.csv", "ml_delay_calibration.csv",
        "ml_delay_feature_importance.csv", "delay_risk_pipeline.joblib", "ml_drift_metrics.csv",
        "ml_target_drift.csv", "ml_rolling_accuracy.csv", "ml_metadata.json",
    ]
    missing = [f for f in expected_files if not (ml_dir / f).exists()]
    check("All 15 ML artifacts exist in app/data/ml/", len(missing) == 0, str(missing))
    total_sz = sum(p.stat().st_size for p in ml_dir.iterdir() if p.is_file())
    check("ML artifacts total size < 3 MB", total_sz < 3 * 1024 * 1024, f"{total_sz/1024:.1f} KB")

    meta = mlm.load_ml_metadata()
    check("Strict temporal split (train_max_date < test_min_date)", meta["train_max_date"] < meta["test_min_date"], f"{meta['train_max_date']} < {meta['test_min_date']}")

    leak_df = mlm.load_ml_csv("ml_leakage_audit.csv")
    check("Leakage audit flags forbidden targets", (leak_df["status"].str.contains("FORBIDDEN")).sum() >= 5)

    bundle = mlm.load_delay_pipeline()
    pre = bundle["pipeline"].named_steps["pre"]
    used_cols = []
    for _, _, cols in pre.transformers:
        used_cols.extend(list(cols))
    forbidden = {"delivered_minutes", "on_time", "is_late", "refund_amount", "net_gmv", "rider_cost", "cm_opt_a", "cm_before_store_opt_a"}
    overlap = set(used_cols) & forbidden
    check("Delay pipeline contains ZERO forbidden columns", len(overlap) == 0, f"used={used_cols}")

    nan_files = []
    for cname in ("ml_demand_leaderboard.csv", "ml_demand_forecast_wk17_20.csv", "ml_profit_leaderboard.csv", "ml_store_profit_outlook.csv", "ml_delay_leaderboard.csv", "ml_drift_metrics.csv"):
        df = mlm.load_ml_csv(cname)
        num = df.select_dtypes(include=[np.number])
        if not np.all(np.isfinite(num.to_numpy(dtype=float))):
            nan_files.append(cname)
    check("Zero NaN/Inf across ML leaderboards, forecasts & drift CSVs", len(nan_files) == 0, str(nan_files))

    d_lb = mlm.load_ml_csv("ml_demand_leaderboard.csv")
    p_lb = mlm.load_ml_csv("ml_profit_leaderboard.csv")
    l_lb = mlm.load_ml_csv("ml_delay_leaderboard.csv")
    check("All 3 leaderboards include Baseline benchmarks",
          d_lb["model"].str.contains("Baseline").any()
          and p_lb["model"].str.contains("Baseline").any()
          and l_lb["model"].str.contains("Baseline").any())

    rng = np.random.default_rng(7)
    x_ref = rng.normal(0, 1, 1000)
    x_shift = rng.normal(1.5, 1, 1000)
    psi_id = tml.compute_psi(x_ref, x_ref)
    psi_sh = tml.compute_psi(x_ref, x_shift)
    check("compute_psi identity < 1e-9", psi_id < 1e-9, f"{psi_id:.2e}")
    check("compute_psi shifted > 0.25", psi_sh > 0.25, f"{psi_sh:.4f}")

    scored = mlm.score_single_order_delay_risk(bundle, "Bengaluru", "SBEN00", 18, 5, 500.0, "control")
    scored_oor = mlm.score_single_order_delay_risk(bundle, "Bengaluru", "SBEN00", 1, 2, 9999.0, "free_delivery")
    check("Single-order scorer returns valid prob & tier", 0.0 <= scored["late_probability"] <= 1.0 and scored["risk_tier"] in ("LOW", "MEDIUM", "HIGH") and not scored["out_of_range_warning"], str(scored))
    check("Single-order scorer flags extreme GMV out-of-range", scored_oor["out_of_range_warning"] is True)

    print(f"\n=== SUMMARY: {passed} PASSED, {failed} FAILED ===")
    if failed > 0:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
