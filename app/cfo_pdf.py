"""
app/cfo_pdf.py
Pure-Python Executive CFO Report Generator (ReportLab + reportlab.graphics vector charts).
Zero headless browser, Playwright, WeasyPrint, wkhtmltopdf, or Kaleido dependencies —
100% safe on Streamlit Community Cloud (Python 3.11 / 3.12).
"""

from __future__ import annotations
from datetime import datetime, timezone
from io import BytesIO
import json
from pathlib import Path
import duckdb
import pandas as pd

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable, PageBreak
from reportlab.graphics.shapes import Drawing, String, Line
from reportlab.graphics.charts.lineplots import LinePlot
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.widgets.markers import makeMarker

import alerts as alerts_mod

DATA_DIR = Path(__file__).resolve().parent / "data"

# Palette matching analyst_charts.py
C_PRIMARY = colors.HexColor("#0F172A")
C_BLUE = colors.HexColor("#0072B2")
C_ORANGE = colors.HexColor("#D55E00")
C_GREEN = colors.HexColor("#009E73")
C_SLATE = colors.HexColor("#475569")
C_BG = colors.HexColor("#F1F5F9")
C_BORDER = colors.HexColor("#CBD5E1")


def sanitize_pdf_text(text: str) -> str:
    """Replace Unicode characters missing in standard PDF Helvetica with clean ASCII."""
    if text is None:
        return ""
    repls = {
        "₹": "INR ",
        "\u2212": "-",  # minus sign
        "\u2013": "-",  # en dash
        "\u2014": "-",  # em dash
        "\u2192": "->", # right arrow
        "\u2264": "<=", # <=
        "\u2265": ">=", # >=
        "\u00d7": "x",  # multiplication
        "\u00b7": "|",  # middle dot
        "\u2018": "'", "\u2019": "'",
        "\u201c": '"', "\u201d": '"',
        "\u2026": "...",
        "\u2248": "~",
        "\u2022": "-",
        "\u0394": "delta ",
    }
    s = str(text)
    for k, v in repls.items():
        s = s.replace(k, v)
    return s.encode("latin-1", "replace").decode("latin-1")


def _esc(text: str) -> str:
    s = sanitize_pdf_text(text)
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _make_trend_drawing(wk_df: pd.DataFrame) -> Drawing | None:
    if wk_df is None or len(wk_df) < 2:
        return None
    d = Drawing(490, 145)
    d.add(String(245, 132, "Weekly Night Orders: Free Delivery vs Control", textAnchor="middle", fontName="Helvetica-Bold", fontSize=9, fillColor=C_PRIMARY))
    xs = [float(w) for w in wk_df["week"].tolist()]
    fd = list(zip(xs, [float(v) for v in wk_df["fd_ord"].tolist()]))
    ct = list(zip(xs, [float(v) for v in wk_df["ct_ord"].tolist()]))
    all_y = [p[1] for p in fd] + [p[1] for p in ct]
    y_min = max(0, min(all_y) * 0.88)
    y_max = max(all_y) * 1.08

    lp = LinePlot()
    lp.x, lp.y, lp.height, lp.width = 45, 22, 98, 420
    lp.data = [fd, ct]
    lp.lines[0].strokeColor = C_ORANGE
    lp.lines[0].strokeWidth = 2.0
    lp.lines[0].symbol = makeMarker("FilledCircle", size=4, fillColor=C_ORANGE)
    lp.lines[1].strokeColor = C_BLUE
    lp.lines[1].strokeWidth = 2.0
    lp.lines[1].symbol = makeMarker("FilledCircle", size=4, fillColor=C_BLUE)
    lp.xValueAxis.valueMin = min(xs) - 0.3
    lp.xValueAxis.valueMax = max(xs) + 0.3
    lp.xValueAxis.valueStep = 1
    lp.xValueAxis.labelTextFormat = "W%d"
    lp.xValueAxis.labels.fontSize = 7
    lp.yValueAxis.valueMin = y_min
    lp.yValueAxis.valueMax = y_max
    lp.yValueAxis.labels.fontSize = 7
    d.add(lp)
    # Compact legend
    d.add(Line(315, 122, 330, 122, strokeColor=C_ORANGE, strokeWidth=2))
    d.add(String(334, 119, "free_delivery", fontSize=7, fillColor=C_PRIMARY))
    d.add(Line(395, 122, 410, 122, strokeColor=C_BLUE, strokeWidth=2))
    d.add(String(414, 119, "control (INR 25)", fontSize=7, fillColor=C_PRIMARY))
    return d


def _make_city_profit_drawing(city_df: pd.DataFrame) -> Drawing | None:
    if city_df is None or len(city_df) < 1:
        return None
    d = Drawing(490, 140)
    d.add(String(245, 127, "Night Net Profit by City (INR Thousands, Option A)", textAnchor="middle", fontName="Helvetica-Bold", fontSize=9, fillColor=C_PRIMARY))
    names = [sanitize_pdf_text(str(c)) for c in city_df["city"].tolist()]
    vals = [float(v) / 1000.0 for v in city_df["total_profit"].tolist()]
    bc = VerticalBarChart()
    bc.x, bc.y, bc.height, bc.width = 50, 22, 92, 410
    bc.data = [vals]
    bc.categoryAxis.categoryNames = names
    bc.categoryAxis.labels.fontSize = 7.5
    bc.valueAxis.labels.fontSize = 7
    v_min = min(min(vals), 0.0) * 1.15
    v_max = max(max(vals), 0.0) * 1.15
    if v_max == v_min:
        v_max = v_min + 10.0
    bc.valueAxis.valueMin = v_min
    bc.valueAxis.valueMax = v_max
    for i, val in enumerate(vals):
        bc.bars[(0, i)].fillColor = C_GREEN if val >= 0 else C_ORANGE
    d.add(bc)
    return d


def build_cfo_pdf(
    con: duckdb.DuckDBPyConnection,
    scope_label: str = "Full post-launch (Weeks 9-16: 2026-09-28 to 2026-11-22 IST)",
    filter_where: str | None = None,
    include_alerts: bool = True,
    include_pilot: bool = True,
    include_audit: bool = True,
    alert_thresholds: alerts_mod.AlertThresholds | None = None,
) -> tuple[bytes, dict]:
    """
    Generate an executive 2-3 page pure-Python PDF report from live DuckDB views.
    Returns (pdf_bytes, meta_dict). On empty filtered scope, returns (b"", {"status": "empty", ...}).
    """
    where_sql = filter_where.strip() if (filter_where and filter_where.strip()) else "since_launch = true"
    is_full = not (filter_where and filter_where.strip())

    # 1. Core KPI query (strictly SUM/SUM)
    kpi_row = con.execute(f"""
        SELECT
            COUNT(*) AS orders,
            COALESCE(SUM(CASE WHEN is_night THEN 1 ELSE 0 END), 0) AS night_orders,
            COALESCE(SUM(gmv), 0.0) AS gmv,
            COALESCE(SUM(net_rev_opt_a), 0.0) AS net_rev,
            COALESCE(SUM(cm_before_store_opt_a), 0.0) AS pre_store_cm,
            COALESCE(SUM(cm_opt_a), 0.0) AS total_cm,
            CASE WHEN COUNT(*) > 0 THEN SUM(cm_opt_a) / COUNT(*) ELSE NULL END AS cm_per_order,
            CASE WHEN SUM(CASE WHEN is_night THEN 1 ELSE 0 END) > 0
                 THEN SUM(CASE WHEN is_night THEN cm_opt_a ELSE 0 END) / SUM(CASE WHEN is_night THEN 1 ELSE 0 END)
                 ELSE NULL END AS night_cm_per_order,
            CASE WHEN SUM(CASE WHEN is_night THEN 1 ELSE 0 END) > 0
                 THEN SUM(CASE WHEN is_night THEN cm_opt_a ELSE 0 END)
                 ELSE 0.0 END AS night_total_profit,
            CASE WHEN COUNT(*) > 0 THEN 100.0 * SUM(CASE WHEN on_time THEN 1 ELSE 0 END) / COUNT(*) ELSE NULL END AS on_time_pct,
            CASE WHEN SUM(CASE WHEN is_night THEN 1 ELSE 0 END) > 0
                 THEN 100.0 * SUM(CASE WHEN is_night AND on_time THEN 1 ELSE 0 END) / SUM(CASE WHEN is_night THEN 1 ELSE 0 END)
                 ELSE NULL END AS night_on_time_pct
        FROM order_economics
        WHERE ({where_sql});
    """).df().iloc[0]

    n_orders = int(kpi_row["orders"])
    if n_orders == 0:
        return b"", {"status": "empty", "message": "No orders match the active filters. Widen filters before exporting the PDF."}

    night_orders = int(kpi_row["night_orders"])
    if is_full:
        sn_all = con.execute("SELECT profitable_store_nights, store_nights, pct_profitable_actual, total_profit_inr FROM m2_actual_store_night_profit WHERE city = 'ALL CITIES'").df().iloc[0]
        fixed_sc = float(con.execute("SELECT SUM(store_night_cost) FROM store_night_calendar").fetchone()[0])
        prof_sn_txt = f"{int(sn_all['profitable_store_nights'])} / {int(sn_all['store_nights'])} ({sn_all['pct_profitable_actual']:.2f}%)"
        night_profit = float(sn_all["total_profit_inr"])
        city_df = con.execute("SELECT city, total_profit_inr AS total_profit FROM m2_actual_store_night_profit WHERE city <> 'ALL CITIES' ORDER BY total_profit_inr DESC").df()
    else:
        fixed_sc = float(con.execute(f"SELECT COALESCE(SUM(night_store_cost_allocated), 0.0) FROM order_economics WHERE ({where_sql}) AND is_night = true").fetchone()[0])
        prof_sn_txt = "Filtered slice (see full view for 896-night P&L)"
        night_profit = float(kpi_row["night_total_profit"])
        city_df = con.execute(f"""
            SELECT city, SUM(cm_opt_a) AS total_profit
            FROM order_economics WHERE ({where_sql}) AND is_night = true
            GROUP BY city ORDER BY total_profit DESC
        """).df()

    wk_df = con.execute(f"""
        SELECT week,
               SUM(CASE WHEN experiment_group = 'free_delivery' THEN 1 ELSE 0 END) AS fd_ord,
               SUM(CASE WHEN experiment_group = 'control' THEN 1 ELSE 0 END) AS ct_ord
        FROM order_economics
        WHERE ({where_sql}) AND is_night = true
        GROUP BY week ORDER BY week;
    """).df()

    # Read verified summary artifacts
    eff = con.execute("SELECT * FROM m4_experiment_effects").df()
    m_eff = eff[eff["metric"].str.contains("Night pre-store margin / user")].iloc[0]
    c_eff = eff[eff["metric"].str.contains("Conversion")].iloc[0]
    d_eff = eff[eff["metric"].str.contains("Day orders")].iloc[0]
    lift_df = con.execute("SELECT week, pct_lift, p_value FROM m4_weekly_lift ORDER BY week").df()
    ss = con.execute("SELECT * FROM m4_steady_state_counterfactual WHERE scenario_8wk_runrate_from_wk1516 LIKE '100% free%'").df().iloc[0]
    be = con.execute("SELECT * FROM bonus_waiver_breakeven_and_sla").df().iloc[0]
    did = con.execute("SELECT * FROM bonus_day_habit_did").df()
    audit = json.loads((DATA_DIR / "audit_summary.json").read_text(encoding="utf-8"))

    # Build ReportLab document
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=13 * mm, bottomMargin=13 * mm)
    styles = getSampleStyleSheet()
    s_title = ParagraphStyle("TitleX", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=15, textColor=C_PRIMARY, spaceAfter=3)
    s_sub = ParagraphStyle("SubX", parent=styles["Normal"], fontSize=8, textColor=C_SLATE, spaceAfter=6)
    s_h2 = ParagraphStyle("H2X", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=10.5, textColor=C_BLUE, spaceBefore=8, spaceAfter=3)
    s_body = ParagraphStyle("BodyX", parent=styles["Normal"], fontSize=8.3, leading=11.2, textColor=C_PRIMARY, spaceAfter=4)
    s_small = ParagraphStyle("SmallX", parent=styles["Normal"], fontSize=7.4, leading=9.8, textColor=C_SLATE, spaceAfter=3)

    ts_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    story = []

    # Page 1: Header & Decision
    story.append(Paragraph(_esc("Zippto Night Owl - Executive CFO Report"), s_title))
    story.append(Paragraph(_esc(f"Generated: {ts_utc} | Scope: {scope_label} | Delivered Orders: {n_orders:,} ({night_orders:,} night)"), s_sub))
    story.append(HRFlowable(width="100%", thickness=1.5, color=C_BLUE, spaceAfter=6))

    story.append(Paragraph(_esc("Executive Decision"), s_h2))
    decision_txt = (
        "Keep night delivery (00:00-04:00 IST) with conditions - END the INR 25 free-delivery waiver immediately "
        "across all 4 cities. Keep Bengaluru at 4 stores, monitor Mumbai (about break-even, uncertain), and run "
        "a 4-week consolidation pilot reducing Hyderabad & Gurugram 4 -> 2 per city (8 -> 4 total) with a hard stop rule."
    )
    dec_tbl = Table([[Paragraph(_esc(decision_txt), s_body)]], colWidths=[180 * mm])
    dec_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), C_BG),
        ("LINEBEFORE", (0, 0), (0, -1), 3, C_BLUE),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(dec_tbl)

    # KPI Scorecard
    story.append(Paragraph(_esc("KPI Scorecard (Option A - Cost-Sheet Literal Margin)"), s_h2))
    kpi_data = [
        ["Metric", "Value", "Metric", "Value"],
        ["Delivered Orders", f"{n_orders:,}", "Night Orders", f"{night_orders:,}"],
        ["Gross GMV", _esc(f"INR {kpi_row['gmv']:,.0f}"), "Net Revenue (Opt A)", _esc(f"INR {kpi_row['net_rev']:,.0f}")],
        ["Pre-Store CM (All)", _esc(f"INR {kpi_row['pre_store_cm']:,.0f}"), "Fixed Night Store Cost", _esc(f"INR {fixed_sc:,.0f}")],
        ["Night Net Profit", _esc(f"INR {night_profit:,.2f}"), "Night CM / Order", _esc(f"INR {kpi_row['night_cm_per_order']:.2f}" if pd.notna(kpi_row["night_cm_per_order"]) else "N/A")],
        ["Profitable Store-Nights", _esc(prof_sn_txt), "Night On-Time % (<=15m)", _esc(f"{kpi_row['night_on_time_pct']:.2f}%" if pd.notna(kpi_row["night_on_time_pct"]) else "N/A")],
    ]
    t_kpi = Table(kpi_data, colWidths=[45 * mm, 45 * mm, 45 * mm, 45 * mm])
    t_kpi.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), C_PRIMARY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.8),
        ("GRID", (0, 0), (-1, -1), 0.4, C_BORDER),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, C_BG]),
        ("PADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t_kpi)
    story.append(Spacer(1, 6))

    # Pure-Python Vector Charts
    ch_trend = _make_trend_drawing(wk_df)
    if ch_trend:
        story.append(ch_trend)
        story.append(Spacer(1, 4))
    ch_city = _make_city_profit_drawing(city_df)
    if ch_city:
        story.append(ch_city)

    # Page 2: Key Findings, Experiment, Alerts, Action Plan
    story.append(PageBreak())
    story.append(Paragraph(_esc("Key Findings & Experiment Summary (n = 42,000 Assigned Users)"), s_h2))
    did_main = did[did["test"].str.contains("Main")].iloc[0]
    did_plc = did[did["test"].str.contains("Placebo")].iloc[0]
    bullets = [
        f"Free delivery margin effect (ITT): INR {m_eff['abs_diff']:.2f}/user ({m_eff['pct_lift']:.2f}%, 95% CI [INR {m_eff['ci95_lo']:.2f}, INR {m_eff['ci95_hi']:.2f}], p = {m_eff['p_value']:.2e}).",
        f"Conversion (>=1 night order): {c_eff['free_delivery']*100:.2f}% vs {c_eff['control']*100:.2f}% (p = {c_eff['p_value']:.3f}, NS). Day orders/user: {d_eff['free_delivery']:.4f} vs {d_eff['control']:.4f} (p = {d_eff['p_value']:.3f}, NS).",
        f"Novelty decay: Free-delivery lift fell from +{lift_df.iloc[0]['pct_lift']:.2f}% (Wk {int(lift_df.iloc[0]['week'])}) to {lift_df.iloc[-1]['pct_lift']:+.2f}% (Wk {int(lift_df.iloc[-1]['week'])}, p = {lift_df.iloc[-1]['p_value']:.3f}).",
        f"Steady-state (Wks 15-16 x 4): 100% free delivery loses INR {abs(ss['delta_vs_ctrl_inr']):,.0f} more per 8 weeks than 100% control (95% CI [INR {ss['delta_95ci_lo_inr']:,.0f}, INR {ss['delta_95ci_hi_inr']:,.0f}]).",
        f"Waiver break-even: Night volume must fall {be['max_tolerable_vol_drop_pct']:.2f}% before ending the waiver hurts pre-store margin - vs pooled Wks 9-16 {be['pooled_8wk_vol_drop_pct']:.2f}% (95% CI [{be['pooled_8wk_ci95_lo']:.2f}%, {be['pooled_8wk_ci95_hi']:.2f}%]) and Wks 15-16 {be['wk1516_vol_drop_pct']:.2f}%.",
        f"Daytime DiD: {did_main['estimate_per_cust_wk']:+.5f}/cust-wk (95% CI [{did_main['ci95_lo']:+.5f}, {did_main['ci95_hi']:+.5f}], p = {did_main['p_value']:.4f}, NS); pre-treatment placebo p = {did_plc['p_value']:.4f}.",
    ]
    for b in bullets:
        story.append(Paragraph(_esc(f"- {b}"), s_body))

    # City counterfactual table (Holm-Bonferroni)
    city_cf = con.execute("SELECT city, pooled_cf_nm_inr, pooled_cf_cm_ord, p_margin_holm, assessment FROM m4_drop_waiver_city_ci_and_pooled ORDER BY pooled_cf_nm_inr DESC").df()
    cf_rows = [["City", "Pooled INR 25 Profit", "CM / Order", "Holm p (Margin)", "Assessment"]]
    for _, r in city_cf.iterrows():
        cf_rows.append([
            _esc(r["city"]),
            _esc(f"INR {r['pooled_cf_nm_inr']:,.0f}"),
            _esc(f"INR {r['pooled_cf_cm_ord']:.2f}"),
            _esc(f"{r['p_margin_holm']:.2e}"),
            _esc(r["assessment"]),
        ])
    t_cf = Table(cf_rows, colWidths=[30 * mm, 36 * mm, 26 * mm, 32 * mm, 56 * mm])
    t_cf.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), C_PRIMARY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.6),
        ("GRID", (0, 0), (-1, -1), 0.4, C_BORDER),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, C_BG]),
        ("PADDING", (0, 0), (-1, -1), 3.5),
    ]))
    story.append(Spacer(1, 3))
    story.append(t_cf)

    # Automated Alerts Snapshot
    active_alerts = []
    if include_alerts:
        story.append(Paragraph(_esc("Automated Business Alerts Snapshot"), s_h2))
        active_alerts = alerts_mod.run_alerts(con, thresholds=alert_thresholds, filter_where=filter_where)
        a_rows = [["Severity", "Category", "Finding"]]
        for a in active_alerts[:6]:
            a_rows.append([_esc(a.severity), _esc(a.category), Paragraph(_esc(f"{a.title} ({a.metric_summary})"), s_small)])
        t_a = Table(a_rows, colWidths=[22 * mm, 34 * mm, 124 * mm])
        t_a.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), C_PRIMARY),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 7.4),
            ("GRID", (0, 0), (-1, -1), 0.4, C_BORDER),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("PADDING", (0, 0), (-1, -1), 3),
        ]))
        story.append(t_a)

    # Action Plan & Kill Triggers
    if include_pilot:
        story.append(Paragraph(_esc("Action Plan & Kill / Rollback Triggers"), s_h2))
        ap_rows = [
            ["Action", "Est. Impact (Mo / Yr)", "Owner", "Timeline", "Kill / Rollback Trigger"],
            [Paragraph(_esc("1. End INR 25 waiver (all 4 cities)"), s_small), Paragraph(_esc("+INR 141k-360k/mo (+1.72M-4.38M/yr)"), s_small), "Growth & Pricing", "Day 1", "Volume drop > 21.4%"],
            [Paragraph(_esc("2. Keep Bengaluru (4 stores, INR 25)"), s_small), Paragraph(_esc("+INR 34k/mo (+418k/yr)"), s_small), "Ops - South", "Ongoing", "2 wks profit < INR 0"],
            [Paragraph(_esc("3. Watch Mumbai (4 stores, INR 25)"), s_small), Paragraph(_esc("+INR 1.0k/mo (+12.6k/yr, uncertain)"), s_small), "Ops - West", "4-wk review", "Profit < INR 0 -> trim"],
            [Paragraph(_esc("4. Hyd & Gur pilot: 4 -> 2 per city (8 -> 4 total)"), s_small), Paragraph(_esc("+INR 276k/mo cost saved (+3.36M/yr); actual loss -INR 529k (incl. waiver) vs post-waiver baseline -INR 435k -> +INR 81k"), s_small), "Ops - Hyd/NCR", "Weeks 1-4", "Profit < INR 0 at Wk 4"],
        ]
        t_ap = Table(ap_rows, colWidths=[49 * mm, 44 * mm, 26 * mm, 20 * mm, 41 * mm])
        t_ap.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), C_PRIMARY),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 7.2),
            ("GRID", (0, 0), (-1, -1), 0.4, C_BORDER),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, C_BG]),
            ("PADDING", (0, 0), (-1, -1), 3.2),
        ]))
        story.append(t_ap)

    # Limitations, Assumptions & Audit
    story.append(Paragraph(_esc("Limitations, Assumptions & Data Audit"), s_h2))
    lims = [
        "Only 8 post-launch weeks (2026-09-28 to 2026-11-22 IST); seasonality, holidays, weather, and competitor promos are unmeasured.",
        "SLA linear slope (+0.00026 min/ord, p = 0.8912) may mask a non-linear queue cliff above 55+ ord/sn (78.54% on-time, n = 24) and omits longer delivery radii after halving stores per city.",
        "Fixed store-night cost (INR 2,300/store-night) applies to the full 00:00-04:00 IST window; closing a single hour does not automatically save INR 575.",
        "Forecast backtest uses only 2 test weeks (Wks 15-16); 5-fold expanding check confirms OLS sensitivity to small n.",
        "Primary margin uses Option A (cost-sheet literal). Night refund rate is 2.72% vs 1.81% day; under Option C (-100% refund), night CM worsens to INR -34.44/order.",
    ]
    if include_audit:
        lims.append(
            f"Data-quality audit status: {audit['overall_status']} ({audit['checks_passed']}/{audit['checks_total']} automated checks). "
            f"Cleaned {audit['raw_total_rows']:,} raw rows -> {audit['clean_delivered_rows']:,} delivered orders "
            f"({audit['q10_total']:,} duplicates removed, {audit['q11_utc_rows']:,} UTC rows converted to IST, +{audit['refund_lag_minutes']} min refund lag fixed)."
        )
    for lm in lims:
        story.append(Paragraph(_esc(f"- {lm}"), s_small))

    doc.build(story)
    pdf_bytes = buf.getvalue()
    # Count exact pages cleanly via simple PDF /Type /Page marker (no extra runtime dependency)
    page_count = pdf_bytes.count(b"/Type /Page\n") + pdf_bytes.count(b"/Type /Page ")
    if page_count == 0:
        page_count = pdf_bytes.count(b"/Type /Page/")
    return pdf_bytes, {
        "status": "ok",
        "bytes": len(pdf_bytes),
        "pages": max(1, page_count),
        "orders": n_orders,
        "alerts_included": len(active_alerts),
        "generated_at_utc": ts_utc,
    }
