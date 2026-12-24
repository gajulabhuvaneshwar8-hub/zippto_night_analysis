"""
app/weekly_report.py
Automated Weekly KPI Digest & Safe Email Delivery (Feature A).
- Generates structured weekly comparisons (selected week vs prior week & Wks 9-16 avg)
  strictly from DuckDB views in app/data/.
- Renders mobile-friendly inline-CSS HTML, plain-text fallback, pure-Python ReportLab PDF
  (reusing cfo_pdf.sanitize_pdf_text), and standard RFC-compliant .eml / EmailMessage.
- SMTP sender defaults to dry_run=True and fails gracefully with zero uncaught errors
  when SMTP secrets are not configured.
"""

from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
from email.message import EmailMessage
from io import BytesIO
import html
import os
import re
import smtplib
import ssl
import duckdb
import pandas as pd

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
from reportlab.graphics.shapes import Drawing, String
from reportlab.graphics.charts.barcharts import VerticalBarChart

import alerts as alerts_mod
import cfo_pdf

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def _clean_header(text: str, max_len: int = 160) -> str:
    """Strip CR/LF to prevent email header injection and cap length."""
    cleaned = re.sub(r"[\r\n]+", " ", str(text or "")).strip()
    return cleaned[:max_len]


def _validate_emails(raw_list: list[str]) -> list[str]:
    return [e.strip() for e in raw_list if e and _EMAIL_RE.match(e.strip())]


def _get_secret_or_env(name: str, default: str = "") -> str:
    try:
        import streamlit as st
        if hasattr(st, "secrets") and name in st.secrets:
            val = str(st.secrets[name]).strip()
            if val:
                return val
    except Exception:
        pass
    return os.environ.get(name, default).strip()


def smtp_configured() -> bool:
    return bool(
        _get_secret_or_env("SMTP_HOST")
        and _get_secret_or_env("SMTP_USER")
        and _get_secret_or_env("SMTP_PASSWORD")
        and _get_secret_or_env("ALERT_FROM_EMAIL")
    )


def _week_kpis(con: duckdb.DuckDBPyConnection, week_sql: str) -> dict:
    row = con.execute(f"""
        WITH o AS (
            SELECT * FROM order_economics WHERE {week_sql}
        ),
        sn AS (
            SELECT store_id, order_date, SUM(cm_before_store_opt_a) - 2300.0 AS sn_profit
            FROM o WHERE is_night = true
            GROUP BY store_id, order_date
        )
        SELECT
            COUNT(*) AS total_orders,
            COALESCE(SUM(CASE WHEN is_night THEN 1 ELSE 0 END), 0) AS night_orders,
            COALESCE(SUM(CASE WHEN NOT is_night THEN 1 ELSE 0 END), 0) AS day_orders,
            COALESCE(SUM(CASE WHEN is_night AND experiment_group = 'free_delivery' THEN 1 ELSE 0 END), 0) AS night_free_orders,
            COALESCE(SUM(CASE WHEN is_night AND experiment_group = 'control' THEN 1 ELSE 0 END), 0) AS night_ctrl_orders,
            COALESCE(SUM(gmv), 0.0) AS gmv,
            COALESCE(SUM(CASE WHEN is_night THEN cm_before_store_opt_a ELSE 0.0 END), 0.0) AS night_pre_store_cm,
            (SELECT COUNT(*) FROM sn) * 2300.0 AS fixed_night_store_cost,
            (SELECT COALESCE(SUM(sn_profit), 0.0) FROM sn) AS night_net_profit,
            (SELECT COUNT(*) FROM sn) AS active_store_nights,
            (SELECT COALESCE(SUM(CASE WHEN sn_profit >= 0 THEN 1 ELSE 0 END), 0) FROM sn) AS profitable_store_nights,
            CASE WHEN COUNT(*) > 0 THEN 100.0 * SUM(CASE WHEN on_time THEN 1 ELSE 0 END) / COUNT(*) ELSE 0.0 END AS overall_ontime_pct,
            CASE WHEN SUM(CASE WHEN is_night THEN 1 ELSE 0 END) > 0
                 THEN 100.0 * SUM(CASE WHEN is_night AND on_time THEN 1 ELSE 0 END) / SUM(CASE WHEN is_night THEN 1 ELSE 0 END)
                 ELSE 0.0 END AS night_ontime_pct
        FROM o;
    """).df().iloc[0]
    n_ord = int(row["night_orders"])
    n_sn = int(row["active_store_nights"])
    return {
        "total_orders": int(row["total_orders"]),
        "night_orders": n_ord,
        "day_orders": int(row["day_orders"]),
        "night_free_orders": int(row["night_free_orders"]),
        "night_ctrl_orders": int(row["night_ctrl_orders"]),
        "gmv": float(row["gmv"]),
        "night_pre_store_cm": float(row["night_pre_store_cm"]),
        "fixed_night_store_cost": float(row["fixed_night_store_cost"]),
        "night_net_profit": float(row["night_net_profit"]),
        "night_profit_per_order": float(row["night_net_profit"]) / n_ord if n_ord > 0 else 0.0,
        "active_store_nights": n_sn,
        "profitable_store_nights": int(row["profitable_store_nights"]),
        "pct_profitable_sn": 100.0 * int(row["profitable_store_nights"]) / n_sn if n_sn > 0 else 0.0,
        "overall_ontime_pct": float(row["overall_ontime_pct"]),
        "night_ontime_pct": float(row["night_ontime_pct"]),
    }


def _status_badge(delta_pct: float | None, delta_abs: float, threshold: float, higher_is_better: bool = True, is_pp: bool = False) -> str:
    mag = abs(delta_abs) if is_pp else abs(delta_pct or 0.0)
    if mag < threshold:
        return "FLAT"
    good = (delta_abs > 0) if higher_is_better else (delta_abs < 0)
    return "IMPROVED" if good else "DETERIORATED"


def build_weekly_report_data(
    con: duckdb.DuckDBPyConnection,
    week: int | None = None,
    thresholds: alerts_mod.AlertThresholds | None = None,
) -> dict:
    """Build complete weekly KPI digest comparing `week` vs `week-1` and Wks 9-16 avg."""
    max_wk = int(con.execute("SELECT MAX(week) FROM order_economics WHERE since_launch = true;").fetchone()[0])
    sel_wk = int(week) if week is not None else max_wk
    prev_wk = sel_wk - 1

    cur = _week_kpis(con, f"week = {sel_wk}")
    prev = _week_kpis(con, f"week = {prev_wk}") if prev_wk >= 9 else cur
    base_all = _week_kpis(con, "since_launch = true")
    n_base_wks = int(con.execute("SELECT COUNT(DISTINCT week) FROM order_economics WHERE since_launch = true;").fetchone()[0]) or 1

    def row_metric(label: str, cur_v: float, prev_v: float, base_v: float, fmt: str, thresh: float, higher_good: bool = True, is_pp: bool = False) -> dict:
        d_abs = cur_v - prev_v
        d_pct = ((cur_v - prev_v) / abs(prev_v) * 100.0) if (not is_pp and prev_v != 0) else None
        status = _status_badge(d_pct, d_abs, thresh, higher_is_better=higher_good, is_pp=is_pp)
        return {
            "metric": label,
            "current": cur_v,
            "prior": prev_v,
            "baseline_avg": base_v,
            "delta_abs": round(d_abs, 2),
            "delta_pct": None if d_pct is None else round(d_pct, 2),
            "fmt": fmt,
            "status": status,
        }

    kpis = [
        row_metric("Total Orders", cur["total_orders"], prev["total_orders"], base_all["total_orders"] / n_base_wks, "int", 5.0),
        row_metric("Night Orders (00-04 IST)", cur["night_orders"], prev["night_orders"], base_all["night_orders"] / n_base_wks, "int", 5.0),
        row_metric("Day Orders", cur["day_orders"], prev["day_orders"], base_all["day_orders"] / n_base_wks, "int", 5.0),
        row_metric("Night — free_delivery", cur["night_free_orders"], prev["night_free_orders"], base_all["night_free_orders"] / n_base_wks, "int", 5.0),
        row_metric("Night — control (₹25)", cur["night_ctrl_orders"], prev["night_ctrl_orders"], base_all["night_ctrl_orders"] / n_base_wks, "int", 5.0),
        row_metric("Gross GMV", cur["gmv"], prev["gmv"], base_all["gmv"] / n_base_wks, "inr", 5.0),
        row_metric("Night Pre-Store CM", cur["night_pre_store_cm"], prev["night_pre_store_cm"], base_all["night_pre_store_cm"] / n_base_wks, "inr", 10.0),
        row_metric("Fixed Night Store Cost", cur["fixed_night_store_cost"], prev["fixed_night_store_cost"], base_all["fixed_night_store_cost"] / n_base_wks, "inr", 5.0, higher_good=False),
        row_metric("Night Net Profit", cur["night_net_profit"], prev["night_net_profit"], base_all["night_net_profit"] / n_base_wks, "inr", 10.0),
        row_metric("Night Profit / Order", cur["night_profit_per_order"], prev["night_profit_per_order"], base_all["night_profit_per_order"], "inr2", 10.0),
        row_metric("Profitable Store-Nights (%)", cur["pct_profitable_sn"], prev["pct_profitable_sn"], base_all["pct_profitable_sn"], "pct", 2.0, is_pp=True),
        row_metric("Night On-Time SLA (%)", cur["night_ontime_pct"], prev["night_ontime_pct"], base_all["night_ontime_pct"], "pct", 2.0, is_pp=True),
    ]

    # Store-level WoW movers (night profit delta)
    st_df = con.execute(f"""
        WITH cur_s AS (
            SELECT store_id, city, COUNT(*) AS orders, SUM(cm_before_store_opt_a) - (7 * 2300.0) AS profit
            FROM order_economics WHERE week = {sel_wk} AND is_night = true GROUP BY store_id, city
        ),
        prv_s AS (
            SELECT store_id, COUNT(*) AS orders, SUM(cm_before_store_opt_a) - (7 * 2300.0) AS profit
            FROM order_economics WHERE week = {prev_wk} AND is_night = true GROUP BY store_id
        )
        SELECT c.store_id, c.city, c.orders AS cur_orders, COALESCE(p.orders, 0) AS prev_orders,
               c.orders - COALESCE(p.orders, 0) AS delta_orders,
               ROUND(c.profit, 2) AS cur_profit,
               ROUND(c.profit - COALESCE(p.profit, 0.0), 2) AS delta_profit
        FROM cur_s c LEFT JOIN prv_s p ON c.store_id = p.store_id
        ORDER BY delta_profit DESC;
    """).df()
    top_improving = st_df.head(3).to_dict(orient="records")
    top_declining = st_df.tail(3).sort_values("delta_profit", ascending=True).to_dict(orient="records")

    active_alerts = alerts_mod.run_alerts(con, thresholds=thresholds, filter_where=None)
    crit_or_warn = [a for a in active_alerts if a.severity in ("CRITICAL", "WARNING")]

    return {
        "week": sel_wk,
        "prior_week": prev_wk,
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "kpis": kpis,
        "cur": cur,
        "prev": prev,
        "top_improving": top_improving,
        "top_declining": top_declining,
        "alerts": active_alerts,
        "has_high_alerts": len(crit_or_warn) > 0,
        "limitations": [
            "Post-launch window spans only 8 weeks (2026-09-28 to 2026-11-22 IST); seasonality, weather, holidays, and competitor promos are unmeasured.",
            "Hyd & Gur consolidation (4 -> 2 per city; 8 -> 4 total) assumes retained demand transfers cleanly.",
            "Global linear SLA slope (+0.00026 min/ord, p = 0.8912) may mask a non-linear queue cliff above 55+ ord/sn (78.54% on-time, n = 24).",
            "Option A primary margin follows cost_sheet.json literally (no refund deduction).",
        ],
    }


def _fmt_val(v: float, fmt: str) -> str:
    if fmt == "int":
        return f"{int(round(v)):,}"
    if fmt == "inr":
        return f"₹{v:,.0f}"
    if fmt == "inr2":
        return f"₹{v:,.2f}"
    return f"{v:.2f}%"


def render_weekly_text(report: dict) -> str:
    lines = [
        f"ZIPPTO NIGHT OWL - WEEKLY KPI REPORT (Week {report['week']} vs Week {report['prior_week']})",
        f"Generated: {report['generated_at_utc']}",
        "",
        "KPI SUMMARY:",
    ]
    for k in report["kpis"]:
        d_str = f"{k['delta_abs']:+.2f} pp" if k["delta_pct"] is None else f"{k['delta_pct']:+.2f}%"
        lines.append(f"  - {k['metric']}: {_fmt_val(k['current'], k['fmt'])} (prior {_fmt_val(k['prior'], k['fmt'])}, {d_str}) [{k['status']}]")
    lines += ["", "TOP IMPROVING STORES (Night Profit WoW):"]
    for s in report["top_improving"]:
        lines.append(f"  + {s['store_id']} ({s['city']}): {int(s['delta_orders']):+d} orders, ₹{s['delta_profit']:+,.2f}")
    lines += ["", "TOP DECLINING STORES (Night Profit WoW):"]
    for s in report["top_declining"]:
        lines.append(f"  - {s['store_id']} ({s['city']}): {int(s['delta_orders']):+d} orders, ₹{s['delta_profit']:+,.2f}")
    lines += ["", f"ACTIVE ALERTS ({len(report['alerts'])}):"]
    for a in report["alerts"]:
        lines.append(f"  [{a.severity}] {a.category}: {a.title}")
    lines += ["", "LIMITATIONS & ASSUMPTIONS:"]
    for lm in report["limitations"]:
        lines.append(f"  * {lm}")
    return "\n".join(lines)


def render_weekly_html(report: dict) -> str:
    badge_color = {
        "IMPROVED": "#009E73", "DETERIORATED": "#D55E00", "FLAT": "#64748B", "WATCH": "#E69F00",
        "CRITICAL": "#DC2626", "WARNING": "#D97706", "INFO": "#475569",
    }
    rows_html = []
    for k in report["kpis"]:
        d_str = f"{k['delta_abs']:+.2f} pp" if k["delta_pct"] is None else f"{k['delta_pct']:+.2f}%"
        sc = badge_color.get(k["status"], "#64748B")
        rows_html.append(
            f"<tr><td style='padding:6px 8px;border-bottom:1px solid #e2e8f0;'>{html.escape(k['metric'])}</td>"
            f"<td style='padding:6px 8px;border-bottom:1px solid #e2e8f0;text-align:right;font-weight:600;'>{html.escape(_fmt_val(k['current'], k['fmt']))}</td>"
            f"<td style='padding:6px 8px;border-bottom:1px solid #e2e8f0;text-align:right;color:#475569;'>{html.escape(_fmt_val(k['prior'], k['fmt']))}</td>"
            f"<td style='padding:6px 8px;border-bottom:1px solid #e2e8f0;text-align:right;'>{html.escape(d_str)}</td>"
            f"<td style='padding:6px 8px;border-bottom:1px solid #e2e8f0;text-align:center;'>"
            f"<span style='background:{sc};color:#fff;padding:2px 6px;border-radius:6px;font-size:10px;font-weight:600;'>{k['status']}</span></td></tr>"
        )
    alerts_html = "".join(
        f"<li style='margin:4px 0;'><span style='background:{badge_color.get(a.severity,'#475569')};color:#fff;padding:1px 5px;border-radius:4px;font-size:10px;'>{a.severity}</span> "
        f"<strong>{html.escape(a.category)}:</strong> {html.escape(a.title)}</li>"
        for a in report["alerts"][:8]
    )
    imp_html = "".join(
        f"<li><strong>{s['store_id']}</strong> ({s['city']}): {int(s['delta_orders']):+d} orders, ₹{s['delta_profit']:+,.0f}</li>"
        for s in report["top_improving"]
    )
    dec_html = "".join(
        f"<li><strong>{s['store_id']}</strong> ({s['city']}): {int(s['delta_orders']):+d} orders, ₹{s['delta_profit']:+,.0f}</li>"
        for s in report["top_declining"]
    )
    lim_html = "".join(f"<li>{html.escape(lm)}</li>" for lm in report["limitations"])
    return (
        "<!DOCTYPE html><html><body style='font-family:Arial,sans-serif;color:#0f172a;margin:0;padding:16px;background:#f8fafc;'>"
        "<div style='max-width:680px;margin:0 auto;background:#fff;border:1px solid #cbd5e1;border-radius:8px;padding:18px;'>"
        f"<h2 style='margin:0 0 4px 0;color:#0072B2;'>Zippto Night Owl — Weekly Report (Week {report['week']} vs Week {report['prior_week']})</h2>"
        f"<p style='margin:0 0 12px 0;font-size:12px;color:#475569;'>Generated: {html.escape(report['generated_at_utc'])} | Scope: clean_orders (Option A literal margin)</p>"
        "<table style='width:100%;border-collapse:collapse;font-size:12px;'>"
        "<thead><tr style='background:#0f172a;color:#fff;'>"
        "<th style='padding:6px 8px;text-align:left;'>Metric</th><th style='padding:6px 8px;text-align:right;'>Current</th>"
        "<th style='padding:6px 8px;text-align:right;'>Prior Wk</th><th style='padding:6px 8px;text-align:right;'>WoW Δ</th>"
        "<th style='padding:6px 8px;text-align:center;'>Status</th></tr></thead>"
        f"<tbody>{''.join(rows_html)}</tbody></table>"
        "<div style='display:flex;gap:16px;margin-top:14px;font-size:12px;'>"
        f"<div style='flex:1;'><strong>Top Improving Stores</strong><ul style='padding-left:18px;margin:4px 0;'>{imp_html}</ul></div>"
        f"<div style='flex:1;'><strong>Top Declining Stores</strong><ul style='padding-left:18px;margin:4px 0;'>{dec_html}</ul></div></div>"
        f"<h3 style='font-size:13px;margin:14px 0 4px 0;color:#0f172a;'>Active Alerts ({len(report['alerts'])})</h3>"
        f"<ul style='padding-left:18px;font-size:12px;margin:4px 0;'>{alerts_html}</ul>"
        "<div style='margin-top:14px;padding:8px 10px;background:#f1f5f9;border-left:3px solid #0072B2;font-size:11px;color:#334155;'>"
        f"<strong>Limitations &amp; Assumptions</strong><ul style='padding-left:16px;margin:4px 0 0 0;'>{lim_html}</ul></div>"
        "</div></body></html>"
    )


def render_weekly_pdf(report: dict) -> bytes:
    """Compact pure-Python ReportLab weekly report attachment (zero glyph issues)."""
    san = cfo_pdf.sanitize_pdf_text
    esc = lambda t: san(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=13 * mm, bottomMargin=13 * mm)
    st = getSampleStyleSheet()
    s_t = ParagraphStyle("WT", parent=st["Heading1"], fontName="Helvetica-Bold", fontSize=14, textColor=cfo_pdf.C_PRIMARY, spaceAfter=2)
    s_sub = ParagraphStyle("WS", parent=st["Normal"], fontSize=8, textColor=cfo_pdf.C_SLATE, spaceAfter=6)
    s_h2 = ParagraphStyle("WH2", parent=st["Heading2"], fontName="Helvetica-Bold", fontSize=10, textColor=cfo_pdf.C_BLUE, spaceBefore=8, spaceAfter=3)
    s_sm = ParagraphStyle("WSM", parent=st["Normal"], fontSize=7.4, leading=9.8, textColor=cfo_pdf.C_SLATE, spaceAfter=2)

    story = [
        Paragraph(esc(f"Zippto Night Owl - Weekly KPI Report (Week {report['week']} vs Week {report['prior_week']})"), s_t),
        Paragraph(esc(f"Generated: {report['generated_at_utc']} | Scope: clean_orders (Option A literal margin)"), s_sub),
        HRFlowable(width="100%", thickness=1.2, color=cfo_pdf.C_BLUE, spaceAfter=6),
    ]
    rows = [["Metric", f"Week {report['week']}", f"Week {report['prior_week']}", "WoW Delta", "Status"]]
    for k in report["kpis"]:
        d_str = f"{k['delta_abs']:+.2f} pp" if k["delta_pct"] is None else f"{k['delta_pct']:+.2f}%"
        rows.append([esc(k["metric"]), esc(_fmt_val(k["current"], k["fmt"])), esc(_fmt_val(k["prior"], k["fmt"])), esc(d_str), k["status"]])
    t = Table(rows, colWidths=[56 * mm, 32 * mm, 32 * mm, 30 * mm, 30 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), cfo_pdf.C_PRIMARY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.6),
        ("GRID", (0, 0), (-1, -1), 0.4, cfo_pdf.C_BORDER),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, cfo_pdf.C_BG]),
        ("PADDING", (0, 0), (-1, -1), 3.5),
    ]))
    story.append(t)

    # Compact native vector bar comparing free_delivery vs control night orders
    d = Drawing(460, 105)
    d.add(String(230, 93, f"Week {report['week']} vs Week {report['prior_week']} Night Orders by Group", textAnchor="middle", fontName="Helvetica-Bold", fontSize=8.5, fillColor=cfo_pdf.C_PRIMARY))
    bc = VerticalBarChart()
    bc.x, bc.y, bc.height, bc.width = 60, 16, 68, 340
    bc.data = [
        [report["cur"]["night_free_orders"], report["cur"]["night_ctrl_orders"]],
        [report["prev"]["night_free_orders"], report["prev"]["night_ctrl_orders"]],
    ]
    bc.categoryAxis.categoryNames = ["free_delivery", "control (INR 25)"]
    bc.categoryAxis.labels.fontSize = 7.5
    bc.valueAxis.valueMin = 0
    bc.bars[0].fillColor = cfo_pdf.C_ORANGE
    bc.bars[1].fillColor = cfo_pdf.C_BLUE
    d.add(bc)
    story.append(Spacer(1, 6))
    story.append(d)

    story.append(Paragraph(esc("Top Improving & Declining Stores (Night Profit WoW)"), s_h2))
    s_rows = [["Direction", "Store", "City", "Order Delta", "Profit Delta"]]
    for s in report["top_improving"]:
        s_rows.append(["Improving", s["store_id"], s["city"], f"{int(s['delta_orders']):+d}", esc(f"INR {s['delta_profit']:+,.0f}")])
    for s in report["top_declining"]:
        s_rows.append(["Declining", s["store_id"], s["city"], f"{int(s['delta_orders']):+d}", esc(f"INR {s['delta_profit']:+,.0f}")])
    ts = Table(s_rows, colWidths=[28 * mm, 28 * mm, 38 * mm, 36 * mm, 50 * mm])
    ts.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), cfo_pdf.C_PRIMARY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("GRID", (0, 0), (-1, -1), 0.4, cfo_pdf.C_BORDER),
        ("PADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(ts)

    story.append(Paragraph(esc(f"Active Alerts ({len(report['alerts'])})"), s_h2))
    for a in report["alerts"][:6]:
        story.append(Paragraph(esc(f"[{a.severity}] {a.category}: {a.title}"), s_sm))

    story.append(Paragraph(esc("Limitations & Assumptions"), s_h2))
    for lm in report["limitations"]:
        story.append(Paragraph(esc(f"- {lm}"), s_sm))

    doc.build(story)
    return buf.getvalue()


def build_email_message(
    report: dict,
    from_email: str = "analytics@zippto.example",
    to_emails: list[str] | None = None,
    attach_pdf: bool = True,
) -> EmailMessage:
    """Build standard multipart/alternative EmailMessage (+ optional PDF attachment)."""
    msg = EmailMessage()
    subject = _clean_header(f"[Zippto Night Owl] Weekly KPI Report — Week {report['week']} vs Week {report['prior_week']}")
    msg["Subject"] = subject
    msg["From"] = _clean_header(from_email)
    valid_to = _validate_emails(to_emails or ["leadership@zippto.example"])
    if not valid_to:
        valid_to = ["leadership@zippto.example"]
    msg["To"] = ", ".join(valid_to)
    msg.set_content(render_weekly_text(report))
    msg.add_alternative(render_weekly_html(report), subtype="html")
    if attach_pdf:
        pdf_bytes = render_weekly_pdf(report)
        msg.add_attachment(
            pdf_bytes,
            maintype="application",
            subtype="pdf",
            filename=f"zippto_weekly_report_wk{report['week']}.pdf",
        )
    return msg


def send_weekly_email(
    report: dict,
    to_emails: list[str] | None = None,
    attach_pdf: bool = True,
    dry_run: bool = True,
    alert_only: bool = False,
) -> dict:
    """Safely send (or dry-run) weekly email via stdlib smtplib."""
    if alert_only and not report.get("has_high_alerts"):
        return {"status": "skipped_no_alerts", "mode": "alert_only", "recipients": [], "subject": "", "message_bytes_len": 0, "error": ""}

    from_addr = _get_secret_or_env("ALERT_FROM_EMAIL", "analytics@zippto.example")
    env_to = [e.strip() for e in _get_secret_or_env("ALERT_TO_EMAILS").split(",") if e.strip()]
    recipients = _validate_emails(to_emails if to_emails else env_to)
    if not dry_run and not smtp_configured():
        return {
            "status": "skipped_no_credentials",
            "mode": "dry_run_fallback",
            "recipients": recipients,
            "subject": _clean_header(f"[Zippto Night Owl] Weekly KPI Report — Week {report['week']} vs Week {report['prior_week']}"),
            "message_bytes_len": 0,
            "error": "SMTP secrets not configured (SMTP_HOST, SMTP_USER, SMTP_PASSWORD, ALERT_FROM_EMAIL).",
        }
    if not dry_run and not recipients:
        return {"status": "invalid_recipients", "mode": "smtp", "recipients": [], "subject": "", "message_bytes_len": 0, "error": "No valid recipient email addresses provided."}

    msg = build_email_message(report, from_email=from_addr, to_emails=recipients or ["leadership@zippto.example"], attach_pdf=attach_pdf)
    raw_bytes = msg.as_bytes()
    if dry_run:
        return {
            "status": "dry_run_ok",
            "mode": "dry_run",
            "recipients": recipients or ["leadership@zippto.example"],
            "subject": msg["Subject"],
            "message_bytes_len": len(raw_bytes),
            "eml_bytes": raw_bytes,
            "error": "",
        }

    host = _get_secret_or_env("SMTP_HOST")
    port = int(_get_secret_or_env("SMTP_PORT", "587"))
    user = _get_secret_or_env("SMTP_USER")
    pwd = _get_secret_or_env("SMTP_PASSWORD")
    use_ssl = _get_secret_or_env("SMTP_USE_SSL", "").lower() in ("1", "true", "yes")
    try:
        ctx = ssl.create_default_context()
        if use_ssl:
            with smtplib.SMTP_SSL(host, port, context=ctx, timeout=20) as srv:
                srv.login(user, pwd)
                srv.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=20) as srv:
                srv.starttls(context=ctx)
                srv.login(user, pwd)
                srv.send_message(msg)
        return {"status": "sent", "mode": "smtp", "recipients": recipients, "subject": msg["Subject"], "message_bytes_len": len(raw_bytes), "error": ""}
    except Exception as exc:
        return {"status": "error", "mode": "smtp", "recipients": recipients, "subject": msg["Subject"], "message_bytes_len": len(raw_bytes), "error": f"{type(exc).__name__}: {exc}"}
