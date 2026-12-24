"""
scripts/send_weekly_report.py
CLI for generating & optionally emailing the Zippto Night Owl weekly KPI report.
Defaults to dry-run mode (saves .html, .pdf, .eml to --out-dir).
"""

from __future__ import annotations
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

import ai_analyst as analyst
import weekly_report as wr


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="Generate Zippto Night Owl weekly KPI report.")
    ap.add_argument("--week", default="latest", help="Week number (10..16) or 'latest'.")
    ap.add_argument("--out-dir", default="reports_out", help="Directory for .html, .pdf, and .eml outputs.")
    ap.add_argument("--alert-only", action="store_true", help="Skip email send unless CRITICAL/WARNING alerts fire.")
    ap.add_argument("--send-email", action="store_true", help="Actually send via SMTP (default is dry-run).")
    args = ap.parse_args()

    con = analyst.get_analyst_connection()
    wk = None if args.week == "latest" else int(args.week)
    report = wr.build_weekly_report_data(con, week=wk)

    out_dir = ROOT / args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"zippto_weekly_report_wk{report['week']}"

    html_path = out_dir / f"{stem}.html"
    pdf_path = out_dir / f"{stem}.pdf"
    eml_path = out_dir / f"{stem}.eml"

    html_path.write_text(wr.render_weekly_html(report), encoding="utf-8")
    pdf_bytes = wr.render_weekly_pdf(report)
    pdf_path.write_bytes(pdf_bytes)
    msg = wr.build_email_message(report, attach_pdf=True)
    eml_path.write_bytes(msg.as_bytes())

    res = wr.send_weekly_email(report, attach_pdf=True, dry_run=(not args.send_email), alert_only=args.alert_only)
    print(f"Week {report['week']} vs Week {report['prior_week']} | High alerts: {report['has_high_alerts']}")
    print(f"  HTML: {html_path} ({html_path.stat().st_size:,} bytes)")
    print(f"  PDF:  {pdf_path} ({pdf_path.stat().st_size:,} bytes)")
    print(f"  EML:  {eml_path} ({eml_path.stat().st_size:,} bytes)")
    print(f"  Email status: {res['status']} (mode={res['mode']})")


if __name__ == "__main__":
    main()
