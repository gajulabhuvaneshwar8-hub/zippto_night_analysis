"""
Zippto Night Owl — Streamlit Dashboard (M5, Hardened)
Reads ONLY compact parquet/CSV/JSON files in app/data/ via DuckDB using relative paths.
Deployable directly to Streamlit Community Cloud with Python 3.11 or 3.12.
"""

import json
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import ai_analyst as analyst
import alerts as alerts_mod
import analyst_charts as acharts
import analyst_context as actx
import auth
import auth_ui
import cfo_pdf
import ml_module as ml_mod
import queries as q
import streamlit.components.v1 as components
import voice_analyst as voice_mod
import weekly_report as wr_mod

st.set_page_config(
    page_title="Zippto Night Owl Analytics",
    page_icon="🌙",
    layout="wide",
)

# Auth gate runs BEFORE any Parquet/DuckDB loading (calls st.stop() when logged out).
current_user = auth_ui.render_auth_gate()

ALL_CITIES = ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]
NIGHT_BANDS = ["00-01", "01-02", "02-03", "03-04"]
ALL_BANDS = NIGHT_BANDS + ["06-11", "11-16", "16-22", "22-24"]
ALL_GROUPS = ["free_delivery", "control"]


@st.cache_resource
def get_db():
    return q.get_connection()


@st.cache_resource
def get_analyst_db():
    return analyst.get_analyst_connection()


@st.cache_data
def load_audit_json() -> dict:
    return json.loads(q.AUDIT_JSON.read_text(encoding="utf-8"))


@st.cache_data
def load_weekly_lift() -> pd.DataFrame:
    return pd.read_csv(q.WEEKLY_LIFT_CSV)


@st.cache_data
def load_waterfall() -> pd.DataFrame:
    if q.WATERFALL_CSV.exists():
        return pd.read_csv(q.WATERFALL_CSV)
    return pd.DataFrame()


@st.cache_data
def load_answers_csv() -> pd.DataFrame:
    return pd.read_csv(q.ANSWERS_CSV)


@st.cache_data
def cached_kpis(where_sql: str, margin_col: str) -> dict:
    return q.query_kpis(get_db(), where_sql, margin_col)


@st.cache_data
def cached_by_city(where_sql: str, margin_col: str) -> pd.DataFrame:
    return q.query_by_city(get_db(), where_sql, margin_col)


@st.cache_data
def cached_by_hour_band(where_sql: str, margin_col: str) -> pd.DataFrame:
    return q.query_by_hour_band(get_db(), where_sql, margin_col)


@st.cache_data
def cached_by_week(where_sql: str, margin_col: str) -> pd.DataFrame:
    return q.query_by_week(get_db(), where_sql, margin_col)


@st.cache_data
def cached_experiment(cities_tuple: tuple[str, ...], week_range: tuple[int, int]) -> pd.DataFrame:
    return q.query_experiment_summary(get_db(), list(cities_tuple), week_range)


@st.cache_data
def cached_reconciliation() -> pd.DataFrame:
    return q.run_reconciliation(get_db())


@st.cache_data
def cached_night_city_baseline() -> pd.DataFrame:
    return get_db().execute("""
        SELECT
            city,
            COUNT(*) AS night_orders,
            AVG(gmv) AS avg_gmv,
            AVG(discount) AS avg_discount,
            AVG(rider_cost) AS avg_rider_cost,
            AVG(packaging_cost) AS avg_pack_cost,
            COUNT(DISTINCT store_id) AS night_stores
        FROM order_economics
        WHERE since_launch = true AND is_night = true
        GROUP BY city
        ORDER BY night_orders DESC;
    """).df()


con = get_db()

# -----------------------------------------------------------------------------
# Sidebar Filters (defaults reproduce docs/answers_table.csv exactly)
# -----------------------------------------------------------------------------
st.sidebar.title("🌙 Zippto Night Owl")
st.sidebar.caption("Source: `clean_orders` / `order_economics` (Parquet + DuckDB)")
auth_ui.render_account_sidebar(current_user)

page_options = [
    "Overview & KPIs",
    "Drill-Down & Trends",
    "Experiment (M4)",
    "What-If Margin Simulator",
    "Alerts & CFO Report",
    "ML & Drift Monitor",
    "Data Quality & 12Q Recon",
    "AI Analyst",
]
if "nav_page" not in st.session_state:
    st.session_state["nav_page"] = "Overview & KPIs"
if st.session_state.get("switch_to_analyst"):
    st.session_state["nav_page"] = "AI Analyst"
    st.session_state["switch_to_analyst"] = False

page = st.sidebar.radio("Page", page_options, key="nav_page")

st.sidebar.markdown("---")
st.sidebar.subheader("Filters")

period_choice = st.sidebar.radio(
    "Period",
    ["Since launch (Weeks 9–16)", "All 16 weeks"],
    index=0,
)
since_launch_only = period_choice.startswith("Since launch")
min_wk = 9 if since_launch_only else 1
week_range = st.sidebar.slider("Week range", min_value=min_wk, max_value=16, value=(min_wk, 16))

cities = st.sidebar.multiselect("City", ALL_CITIES, default=ALL_CITIES)
hour_bands = st.sidebar.multiselect("Hour band (IST)", ALL_BANDS, default=ALL_BANDS)
exp_groups = st.sidebar.multiselect("Experiment group", ALL_GROUPS, default=ALL_GROUPS)

st.sidebar.markdown("---")
margin_label = st.sidebar.radio(
    "Margin per order view",
    list(q.MARGIN_COL_MAP.keys()),
    index=0,
    help="Option A is the cost-sheet literal (no refund deduction). Options B and C deduct refunds as sensitivities.",
)
margin_col = q.MARGIN_COL_MAP[margin_label]

where_sql = q.build_where(since_launch_only, cities, hour_bands, week_range, exp_groups)

# Warn clearly if a partial night hour-band slice is active
selected_night = [b for b in hour_bands if b in NIGHT_BANDS]
if 0 < len(selected_night) < len(NIGHT_BANDS):
    st.warning(
        "**Hour-band slicing note:** You selected only part of the night window "
        f"({', '.join(selected_night)}). Fixed store-night cost (₹2,300/store-night) applies to the "
        "full 00:00–04:00 IST window; allocated per-order margins do not reflect marginal savings from closing a single hour."
    )

# -----------------------------------------------------------------------------
# Page 1: Overview & KPIs
# -----------------------------------------------------------------------------
if page == "Overview & KPIs":
    st.title("Zippto Night Owl — Executive Overview")
    st.caption(
        f"**Active scope:** {period_choice}, Weeks {week_range[0]}–{week_range[1]} · "
        f"Margin view: **{margin_label}** · All ratios computed as `SUM / SUM`. "
        "*(Default view = **since launch (`2026-09-28` to `2026-11-22 IST`, Weeks 9–16): `173,726` delivered orders** — "
        "whereas **Q1 = `316,981`** covers **all 16 weeks (`2026-08-03` to `2026-11-22 IST`)**.)*"
    )

    k = cached_kpis(where_sql, margin_col)
    if k["orders"] == 0:
        st.warning("No orders match the current filters. Select at least one city, hour band, and experiment group.")
    else:
        # Compact top-of-overview alert badge
        ov_alerts = alerts_mod.run_alerts(get_analyst_db(), filter_where=None if (since_launch_only and len(cities) == 4 and len(hour_bands) == 8 and len(exp_groups) == 2 and week_range == (9, 16)) else where_sql)
        n_crit = sum(1 for a in ov_alerts if a.severity == "CRITICAL")
        n_warn = sum(1 for a in ov_alerts if a.severity == "WARNING")
        st.caption(f"🔔 **Active Alerts:** `{len(ov_alerts)}` total (`{n_crit}` CRITICAL · `{n_warn}` WARNING) — open **Alerts & CFO Report** to inspect rules or export PDF.")

        r1 = st.columns(4)
        r1[0].metric(
            "Delivered Orders",
            f"{k['orders']:,}",
            help="Default = since launch (2026-09-28..2026-11-22 IST, Wks 9–16: 173,726). Q1 = 316,981 covers all 16 weeks (2026-08-03..2026-11-22 IST).",
        )
        r1[1].metric("Gross GMV", f"₹{k['gmv']:,.0f}")
        r1[2].metric("Net GMV (GMV − Refunds)", f"₹{k['net_gmv']:,.0f}")
        r1[3].metric("AOV (Gross GMV)", f"₹{k['aov']:.2f}" if k["aov"] is not None else "N/A")

        r2 = st.columns(4)
        r2[0].metric("Margin / Order", f"₹{k['margin_per_order']:.2f}" if k["margin_per_order"] is not None else "N/A")
        r2[1].metric(
            "Night Repeat Rate",
            f"{k['night_repeat_rate_pct']:.2f}%" if k["night_repeat_rate_pct"] is not None else "N/A",
        )
        r2[2].metric("On-Time % (≤ promised)", f"{k['on_time_pct']:.2f}%" if k["on_time_pct"] is not None else "N/A")
        r2[3].metric("Refund Rate (Refund / GMV)", f"{k['refund_rate_pct']:.2f}%" if k["refund_rate_pct"] is not None else "N/A")

        st.info(
            "**Repeat rate definition:** Among customers with ≥1 **night** order (00:00–04:00 IST) "
            "inside the **currently selected filters**, the % who placed ≥2 **night** orders inside those same filters "
            f"({k['repeat_night_customers']:,} / {k['night_customers']:,}). "
            "At default filters (`Since launch`, all cities/bands/groups), this equals **Q8 (85.72%)**."
        )

        st.subheader("Margin per Order by Hour Band (IST)")
        hb = cached_by_hour_band(where_sql, margin_col)
        if not hb.empty:
            hb["Period"] = hb["is_night"].map({True: "Night (00–04)", False: "Day"})
            fig_hb = px.bar(
                hb, x="hour_band", y="margin_per_order", color="Period",
                color_discrete_map={"Night (00–04)": "#d97706", "Day": "#1f6feb"},
                text="margin_per_order",
                labels={"hour_band": "Hour Band (IST)", "margin_per_order": "Contribution Margin / Order (₹)"},
            )
            fig_hb.update_traces(texttemplate="₹%{text:.2f}", textposition="outside")
            fig_hb.add_hline(y=0, line_dash="dot", line_color="#111827")
            fig_hb.update_layout(height=380, margin=dict(t=20, b=20))
            st.plotly_chart(fig_hb, use_container_width=True)

            st.subheader("City Summary")
            st.dataframe(cached_by_city(where_sql, margin_col), use_container_width=True, hide_index=True)

# -----------------------------------------------------------------------------
# Page 2: Drill-Down & Trends
# -----------------------------------------------------------------------------
elif page == "Drill-Down & Trends":
    st.title("Drill-Down: City → Store → Hour & Weekly Trend")
    st.caption(f"Margin view: **{margin_label}**")

    city_df = cached_by_city(where_sql, margin_col)
    if city_df.empty:
        st.warning("No orders match the current filters. Adjust sidebar selections.")
    else:
        st.subheader("1. By City")
        col1, col2 = st.columns([1.2, 1])
        with col1:
            fig_c = px.bar(
                city_df, x="city", y="margin_per_order", color="city", text="margin_per_order",
                labels={"margin_per_order": "Margin / Order (₹)", "city": "City"},
            )
            fig_c.update_traces(texttemplate="₹%{text:.2f}", textposition="outside")
            fig_c.add_hline(y=0, line_dash="dot", line_color="#111827")
            fig_c.update_layout(showlegend=False, height=340, margin=dict(t=20, b=20))
            st.plotly_chart(fig_c, use_container_width=True)
        with col2:
            st.dataframe(city_df, use_container_width=True, hide_index=True)

        st.subheader("2. Drill Into Stores")
        sel_city = st.selectbox("Select city for store breakdown", city_df["city"].tolist())
        store_df = q.query_by_store(con, where_sql, margin_col, sel_city)
        fig_s = px.bar(
            store_df, x="store_id", y="margin_per_order", text="orders",
            labels={"store_id": "Store ID", "margin_per_order": "Margin / Order (₹)"},
            title=f"Stores in {sel_city} (bar label = orders)",
        )
        fig_s.add_hline(y=0, line_dash="dot", line_color="#111827")
        fig_s.update_layout(height=340, margin=dict(t=40, b=20))
        st.plotly_chart(fig_s, use_container_width=True)
        st.dataframe(store_df, use_container_width=True, hide_index=True)

        st.subheader("3. Drill Into Hours (IST)")
        store_opts = ["All stores in selection"] + store_df["store_id"].tolist()
        sel_store = st.selectbox("Select store (optional)", store_opts)
        hr_df = q.query_by_hour(
            con, where_sql, margin_col,
            None if sel_store == "All stores in selection" else sel_store,
        )
        if not hr_df.empty:
            fig_h = px.bar(
                hr_df, x="hour_ist", y="orders", color="margin_per_order",
                color_continuous_scale="RdYlGn",
                labels={"hour_ist": "Hour of Day (IST)", "orders": "Orders", "margin_per_order": "Margin/Order (₹)"},
                title=f"Orders & Margin by Hour — {sel_store}",
            )
            fig_h.update_layout(height=340, margin=dict(t=40, b=20))
            st.plotly_chart(fig_h, use_container_width=True)

        st.subheader("4. Weekly Trend")
        wk_df = cached_by_week(where_sql, margin_col)
        if not wk_df.empty:
            fig_w = px.line(
                wk_df, x="week", y="orders", color="period", markers=True,
                color_discrete_map={"Night": "#d97706", "Day": "#1f6feb"},
                labels={"week": "Week", "orders": "Orders", "period": "Period"},
            )
            fig_w.update_layout(height=340, margin=dict(t=20, b=20))
            st.plotly_chart(fig_w, use_container_width=True)

# -----------------------------------------------------------------------------
# Page 3: Experiment (M4)
# -----------------------------------------------------------------------------
elif page == "Experiment (M4)":
    st.title("Free-Delivery Experiment (ITT, Assigned Users)")
    st.caption("Denominator = ALL assigned users in the selected cities (including zero-order users).")

    exp_wk = (max(9, week_range[0]), max(9, week_range[1]))
    exp_df = cached_experiment(tuple(cities), exp_wk)
    if exp_df.empty:
        st.warning("Select at least one city to view experiment results.")
    else:
        if len(exp_df) == 2:
            f_row = exp_df.loc[exp_df["experiment_group"] == "free_delivery"].iloc[0]
            c_row = exp_df.loc[exp_df["experiment_group"] == "control"].iloc[0]
            lift = ((f_row["night_orders_per_user"] / c_row["night_orders_per_user"]) - 1) * 100 if c_row["night_orders_per_user"] > 0 else 0.0
            m_diff = f_row["pre_store_margin_per_user"] - c_row["pre_store_margin_per_user"]
            cols = st.columns(4)
            cols[0].metric("Free Delivery Ord/User", f"{f_row['night_orders_per_user']:.4f}")
            cols[1].metric("Control Ord/User", f"{c_row['night_orders_per_user']:.4f}")
            cols[2].metric("Order Lift vs Control", f"{lift:+.2f}%")
            cols[3].metric("Pre-Store Margin Δ / User", f"₹{m_diff:+.2f}")
        st.dataframe(exp_df, use_container_width=True, hide_index=True)

    st.subheader("Novelty Check: Weekly % Lift (All 42,000 Assigned Users, 95% CI)")
    wk_lift = load_weekly_lift()
    fig_l = go.Figure()
    fig_l.add_trace(go.Scatter(
        x=wk_lift["week"], y=wk_lift["pct_lift"],
        mode="lines+markers", name="Weekly % lift (n=21,098 vs 20,902)",
        line=dict(color="#1f6feb", width=2.5), marker=dict(size=8),
        error_y=dict(
            type="data", symmetric=False,
            array=wk_lift["ci95_hi_pct"] - wk_lift["pct_lift"],
            arrayminus=wk_lift["pct_lift"] - wk_lift["ci95_lo_pct"],
        ),
    ))
    fig_l.add_hline(y=0, line_dash="dot", line_color="#111827", annotation_text="0% (No effect)")
    fig_l.add_hline(y=14.85, line_dash="dash", line_color="#d97706", annotation_text="8-wk pooled: +14.85%")
    fig_l.update_layout(
        xaxis_title="Week (Week 9 = Launch: 28 Sep 2026)",
        yaxis_title="% Lift in Night Orders / Assigned User",
        height=400, margin=dict(t=20, b=20),
    )
    st.plotly_chart(fig_l, use_container_width=True)
    st.dataframe(wk_lift, use_container_width=True, hide_index=True)

# -----------------------------------------------------------------------------
# Page 4: What-If Margin Simulator
# -----------------------------------------------------------------------------
elif page == "What-If Margin Simulator":
    st.title("What-If Night Margin Simulator (56-Night Window)")
    st.caption(
        "Interactive scenario model anchored to observed city baselines (`order_economics.parquet`). "
        "Assumes 100% demand transfer when reducing stores per city; use the volume slider to stress-test churn."
    )
    base = cached_night_city_baseline()
    c1, c2, c3, c4 = st.columns(4)
    sim_fee = c1.slider("Delivery fee (₹/order)", 0, 40, 25, step=5)
    vol_pct = c2.slider("Volume change vs actual (%)", -25, 40, -7, step=1, help="Observed pooled drop when ending waiver: −6.94%")
    rider_shift = c3.slider("Rider cost shift (₹/order)", -15, 15, 0, step=1)
    store_cost_night = c4.slider("Store cost / store-night (₹)", 1000, 3000, 2300, step=100)

    consolidate_hh = st.checkbox("Consolidate Hyderabad & Gurugram: 4 → 2 per city (8 → 4 total)", value=True)
    rows = []
    for _, r in base.iterrows():
        city = r["city"]
        stores = 2 if (consolidate_hh and city in ("Hyderabad", "Gurugram")) else int(r["night_stores"])
        sim_orders = r["night_orders"] * (1.0 + vol_pct / 100.0)
        sim_rider = r["avg_rider_cost"] + rider_shift
        pre_cm_ord = 0.22 * (r["avg_gmv"] - r["avg_discount"]) + sim_fee - sim_rider - r["avg_pack_cost"]
        fixed_sc = stores * 56 * store_cost_night
        net_profit = sim_orders * pre_cm_ord - fixed_sc
        rows.append({
            "City": city,
            "Night Stores": stores,
            "Est. Orders (56 nights)": round(sim_orders),
            "Pre-Store CM / Ord (₹)": round(pre_cm_ord, 2),
            "Fixed Store Cost (₹)": round(fixed_sc, 0),
            "Net Profit (56 nights, ₹)": round(net_profit, 0),
            "Net CM / Order (₹)": round(net_profit / sim_orders, 2) if sim_orders > 0 else 0.0,
        })
    sim_df = pd.DataFrame(rows)
    tot_net = float(sim_df["Net Profit (56 nights, ₹)"].sum())
    tot_ord = float(sim_df["Est. Orders (56 nights)"].sum())
    m1, m2, m3 = st.columns(3)
    m1.metric("Simulated 56-Night Profit", f"₹{tot_net:,.0f}", delta=f"₹{tot_net - (-631513):+,.0f} vs actual")
    m2.metric("Simulated CM / Order", f"₹{tot_net / tot_ord:.2f}" if tot_ord > 0 else "N/A")
    m3.metric("Annualized Run-Rate (×6.5)", f"₹{tot_net * (365 / 56):,.0f}")

    fig_sim = px.bar(
        sim_df, x="City", y="Net Profit (56 nights, ₹)",
        color=sim_df["Net Profit (56 nights, ₹)"].apply(lambda v: "Profitable" if v >= 0 else "Loss-making"),
        color_discrete_map={"Profitable": "#16a34a", "Loss-making": "#dc2626"},
        text="Net Profit (56 nights, ₹)",
    )
    fig_sim.update_traces(texttemplate="₹%{text:,.0f}", textposition="outside")
    fig_sim.add_hline(y=0, line_dash="dot", line_color="#111827")
    fig_sim.update_layout(showlegend=False, height=360, margin=dict(t=20, b=20))
    st.plotly_chart(fig_sim, use_container_width=True)
    st.dataframe(sim_df, use_container_width=True, hide_index=True)

# -----------------------------------------------------------------------------
# Page 5: Alerts & CFO Report Generator (PDF)
# -----------------------------------------------------------------------------
elif page == "Alerts & CFO Report":
    st.title("🔔 Automated Business Alerts & CFO Report (PDF)")
    st.caption(
        "Deterministic anomaly/risk monitoring and on-demand pure-Python PDF generation "
        "(ReportLab vector charts — zero headless browser dependencies)."
    )

    # 1. Configurable Thresholds
    with st.expander("⚙️ Alert Thresholds", expanded=False):
        tc = st.columns(4)
        th_wow = tc[0].slider("WoW order drop ≥ (%)", 2.0, 20.0, 5.0, 0.5)
        th_prof = tc[1].slider("Min profitable nights (%)", 5.0, 50.0, 25.0, 5.0)
        th_decl = tc[2].slider("Store half-period drop ≥ (%)", 5.0, 30.0, 10.0, 1.0)
        th_sla = tc[3].slider("Target night on-time ≥ (%)", 70.0, 95.0, 85.0, 1.0)
    thresholds = alerts_mod.AlertThresholds(
        wow_drop_pct=th_wow,
        min_profitable_sn_pct=th_prof,
        store_decline_pct=th_decl,
        target_ontime_pct=th_sla,
    )

    alert_scope_mode = st.radio(
        "Scope for Alerts & PDF",
        ["Full post-launch (Weeks 9–16)", "Active sidebar filters"],
        horizontal=True,
    )
    a_where = None if alert_scope_mode.startswith("Full") else where_sql
    a_label = (
        "Full post-launch (Weeks 9-16: 2026-09-28 to 2026-11-22 IST)"
        if a_where is None
        else f"Filtered ({period_choice}, Wks {week_range[0]}-{week_range[1]}, Cities: {', '.join(cities) or 'None'})"
    )

    # 2. CFO PDF Report Generator
    st.subheader("📄 On-Demand Executive CFO Report (PDF)")
    pc = st.columns(3)
    inc_alerts = pc[0].checkbox("Include Automated Alerts", value=True)
    inc_pilot = pc[1].checkbox("Include Action Plan & Pilot", value=True)
    inc_audit = pc[2].checkbox("Include Data Audit Snapshot", value=True)

    pdf_bytes, pdf_meta = cfo_pdf.build_cfo_pdf(
        get_analyst_db(),
        scope_label=a_label,
        filter_where=a_where,
        include_alerts=inc_alerts,
        include_pilot=inc_pilot,
        include_audit=inc_audit,
        alert_thresholds=thresholds,
    )
    if pdf_meta.get("status") == "ok":
        scope_slug = "full_post_launch" if a_where is None else "filtered"
        st.download_button(
            label=f"⬇️ Download CFO Report PDF ({pdf_meta['pages']} pages · {pdf_meta['bytes']/1024:.0f} KB)",
            data=pdf_bytes,
            file_name=f"zippto_cfo_report_{scope_slug}.pdf",
            mime="application/pdf",
        )
        st.caption(
            f"Built live from DuckDB · `{pdf_meta['orders']:,}` orders · "
            f"`{pdf_meta['alerts_included']}` alert(s) included · Generated `{pdf_meta['generated_at_utc']}`."
        )
    else:
        st.warning(pdf_meta.get("message", "No data available for PDF export."))

    # 3. Alerts Feed
    st.subheader("Active Alerts")
    sev_filter = st.multiselect("Filter by severity", ["CRITICAL", "WARNING", "WATCH", "INFO"], default=["CRITICAL", "WARNING", "WATCH", "INFO"])
    all_alerts = alerts_mod.run_alerts(get_analyst_db(), thresholds=thresholds, filter_where=a_where)
    shown = [a for a in all_alerts if a.severity in sev_filter]
    if not shown:
        st.info("No alerts match the selected severities and thresholds.")
    sev_colors = {"CRITICAL": "#dc2626", "WARNING": "#d97706", "WATCH": "#0072B2", "INFO": "#475569"}
    for i, a in enumerate(shown):
        with st.container(border=True):
            top = st.columns([5, 1.5])
            with top[0]:
                col_hex = sev_colors.get(a.severity, "#475569")
                st.markdown(
                    f"<span style='background:{col_hex};color:#fff;padding:1px 7px;border-radius:8px;font-size:0.75em;font-weight:600;'>{a.severity}</span> "
                    f"**{a.category} — {a.title}**",
                    unsafe_allow_html=True,
                )
                st.write(a.metric_summary)
                st.caption(f"**Rule:** `{a.rule_formula}` · **Action:** {a.recommended_action}")
                st.caption(f"⚠️ *Caveat:* {a.caveat}")
            with top[1]:
                if st.button("Investigate in AI Analyst", key=f"inv_alert_{i}", use_container_width=True):
                    st.session_state["pending_analyst_prompt"] = a.drilldown_prompt
                    st.session_state["switch_to_analyst"] = True
                    st.rerun()

    # 4. Automated Weekly Reports & Safe Email Dispatch
    st.markdown("---")
    st.subheader("📧 Weekly KPI Digest & Email Delivery")
    wr_wk = st.selectbox("Select report week (WoW comparison)", list(range(16, 9, -1)), index=0)
    w_rep = wr_mod.build_weekly_report_data(get_analyst_db(), week=wr_wk, thresholds=thresholds)
    smtp_ok = wr_mod.smtp_configured()
    badge_bg = "#009E73" if smtp_ok else "#0072B2"
    badge_txt = "SMTP Configured" if smtp_ok else "Dry-Run / Preview Mode (no SMTP secrets set)"
    st.markdown(
        f"Status: <span style='background:{badge_bg};color:#fff;padding:2px 8px;border-radius:10px;font-size:0.8em;'>{badge_txt}</span>",
        unsafe_allow_html=True,
    )
    wr_html = wr_mod.render_weekly_html(w_rep)
    wr_pdf = wr_mod.render_weekly_pdf(w_rep)
    wr_eml = wr_mod.build_email_message(w_rep, attach_pdf=True).as_bytes()

    dc1, dc2, dc3 = st.columns(3)
    dc1.download_button(f"⬇️ Weekly PDF (Wk {wr_wk})", data=wr_pdf, file_name=f"zippto_weekly_wk{wr_wk}.pdf", mime="application/pdf", use_container_width=True)
    dc2.download_button(f"⬇️ Weekly HTML (Wk {wr_wk})", data=wr_html.encode("utf-8"), file_name=f"zippto_weekly_wk{wr_wk}.html", mime="text/html", use_container_width=True)
    dc3.download_button(f"⬇️ Draft Email (.eml)", data=wr_eml, file_name=f"zippto_weekly_wk{wr_wk}.eml", mime="message/rfc822", use_container_width=True)

    with st.expander("Preview Formatted HTML Email", expanded=False):
        components.html(wr_html, height=480, scrolling=True)

    can_send_live = auth.can_access(current_user.get("role", "guest"), "send_live_email")
    ec1, ec2 = st.columns([2.5, 1.5])
    recip_raw = ec1.text_input(
        "Recipients (comma-separated)",
        placeholder="cfo@example.com, ops@example.com",
        disabled=not (smtp_ok and can_send_live),
    )
    inc_w_pdf = ec2.checkbox("Attach PDF to email", value=True)
    only_high = ec2.checkbox("Send only if CRITICAL/WARNING", value=False)
    if not can_send_live:
        st.caption(
            f"Role `{str(current_user.get('role', 'guest')).upper()}`: Dry-Run Preview and PDF/HTML/`.eml` "
            "downloads are enabled. Live SMTP sending requires `analyst` or `admin` role."
        )
    bc1, bc2 = st.columns(2)
    if bc1.button("Generate Dry-Run Preview", use_container_width=True):
        res = wr_mod.send_weekly_email(w_rep, to_emails=[r.strip() for r in recip_raw.split(",") if r.strip()], attach_pdf=inc_w_pdf, dry_run=True, alert_only=only_high)
        st.success(f"Dry-run OK — {res['message_bytes_len']:,} bytes prepared (Subject: `{res['subject']}`). No email sent.")
    if bc2.button("Send Test Email", use_container_width=True, disabled=not (smtp_ok and can_send_live)):
        if not can_send_live:
            st.error("Insufficient role permission: live SMTP sending requires analyst or admin.")
        else:
            res = wr_mod.send_weekly_email(w_rep, to_emails=[r.strip() for r in recip_raw.split(",") if r.strip()], attach_pdf=inc_w_pdf, dry_run=False, alert_only=only_high)
            if res["status"] == "sent":
                st.success(f"Sent to {', '.join(res['recipients'])}")
            else:
                st.warning(f"Status: `{res['status']}` — {res['error']}")

# -----------------------------------------------------------------------------
# Page 6: ML Prediction & Drift Monitor
# -----------------------------------------------------------------------------
elif page == "ML & Drift Monitor":
    st.title("📈 ML Prediction & Drift Monitor")
    ml_meta = ml_mod.load_ml_metadata()
    st.caption(
        f"Strictly temporal splits (**{ml_meta['temporal_split_note']}**) · "
        f"Zero post-outcome leakage · Compact artifacts: **`{ml_meta['artifacts_size_kb']} KB`**."
    )
    t_dem, t_prof, t_del, t_drf = st.tabs([
        "Demand Forecast", "Store Profitability", "Delivery Delay Risk", "Accuracy & Drift Monitor",
    ])

    with t_dem:
        st.subheader("Store-Night Order Demand (Test Wks 15–16, n = 224)")
        dlb = ml_mod.load_ml_csv("ml_demand_leaderboard.csv")
        st.dataframe(dlb, use_container_width=True, hide_index=True)
        dh = ml_mod.load_ml_csv("ml_demand_holdout.csv")
        df_fc = ml_mod.load_ml_csv("ml_demand_forecast_wk17_20.csv")
        sel_c_ml = st.selectbox("Filter city", ["All cities"] + ALL_CITIES, key="ml_dem_city")
        dh_v = dh if sel_c_ml == "All cities" else dh[dh["city"] == sel_c_ml]
        fc_v = df_fc if sel_c_ml == "All cities" else df_fc[df_fc["city"] == sel_c_ml]
        wk_fc = fc_v.groupby("week", as_index=False)[["forecast_orders", "pi80_lo", "pi80_hi", "pi95_lo", "pi95_hi"]].sum()
        fig_fc = go.Figure()
        fig_fc.add_trace(go.Scatter(x=wk_fc["week"], y=wk_fc["pi95_hi"], mode="lines", line=dict(width=0), showlegend=False))
        fig_fc.add_trace(go.Scatter(x=wk_fc["week"], y=wk_fc["pi95_lo"], fill="tonexty", fillcolor="rgba(0,114,178,0.12)", line=dict(width=0), name="95% PI"))
        fig_fc.add_trace(go.Scatter(x=wk_fc["week"], y=wk_fc["pi80_hi"], mode="lines", line=dict(width=0), showlegend=False))
        fig_fc.add_trace(go.Scatter(x=wk_fc["week"], y=wk_fc["pi80_lo"], fill="tonexty", fillcolor="rgba(0,114,178,0.24)", line=dict(width=0), name="80% PI"))
        fig_fc.add_trace(go.Scatter(x=wk_fc["week"], y=wk_fc["forecast_orders"], mode="lines+markers", line=dict(color="#0072B2", width=2.4), name="Forecast Orders/Wk"))
        fig_fc.update_layout(title=f"Weeks 17–20 Demand Forecast ({sel_c_ml})", height=340, xaxis_title="Week", yaxis_title="Weekly Night Orders")
        st.plotly_chart(fig_fc, use_container_width=True)
        st.caption(f"Holdout winner: **`{ml_meta['demand_winner']}`** · Note: 8-week night history only; no holiday/seasonality calendar.")

    with t_prof:
        st.subheader("Store-Level Night Profitability (Direct ML vs Decomposed Unit-Econ Baseline)")
        st.dataframe(ml_mod.load_ml_csv("ml_profit_leaderboard.csv"), use_container_width=True, hide_index=True)
        out_df = ml_mod.load_ml_csv("ml_store_profit_outlook.csv")
        show_pw = st.toggle("Show Post-Waiver Scenario (₹25 fee, pooled −6.94% drop)", value=False)
        pcol = "scenario_post_waiver_wk_profit_inr" if show_pw else "expected_weekly_profit_inr"
        fig_p = acharts.build_profit_bar_chart(out_df, "store_id", pcol, title="Predicted Weekly Profit by Store (₹)", extra_hover_cols=["city", "prob_profitable_night"])
        if fig_p:
            st.plotly_chart(fig_p, use_container_width=True)
        st.dataframe(out_df, use_container_width=True, hide_index=True)

    with t_del:
        st.subheader("Delivery-Delay Risk Classifier (Dispatch-Time Features Only)")
        d_lb = ml_mod.load_ml_csv("ml_delay_leaderboard.csv")
        st.dataframe(d_lb, use_container_width=True, hide_index=True)
        st.info(
            "**Honest result:** `Baseline: City x hour-band rate` ties `LogisticRegression` on Brier score (`0.2126`) "
            "because the dominant dispatch-time signal is day (10-min SLA, ~33.5% late) vs night (15-min SLA, ~19.7% late). "
            "Real-time rider queue, traffic, and weather features are not available in this dataset."
        )
        c_cal, c_fi = st.columns(2)
        cal_df = ml_mod.load_ml_csv("ml_delay_calibration.csv")
        fig_cal = go.Figure()
        fig_cal.add_trace(go.Scatter(x=[0, 1], y=[0, 1], mode="lines", line=dict(dash="dot", color="#64748B"), name="Perfect"))
        fig_cal.add_trace(go.Scatter(x=cal_df["mean_pred"], y=cal_df["actual_rate"], mode="lines+markers", line=dict(color="#0072B2"), name="Model"))
        fig_cal.update_layout(title="Calibration Curve (Holdout Wks 15–16)", xaxis_title="Mean Predicted P(late)", yaxis_title="Actual Late Rate", height=300)
        c_cal.plotly_chart(fig_cal, use_container_width=True)
        fi_df = ml_mod.load_ml_csv("ml_delay_feature_importance.csv").head(10)
        fig_fi = px.bar(fi_df.sort_values("importance_mean"), x="importance_mean", y="feature", orientation="h", title="Top Permutation Importances (ROC-AUC)")
        fig_fi.update_layout(height=300)
        c_fi.plotly_chart(fig_fi, use_container_width=True)
        st.dataframe(ml_mod.load_ml_csv("ml_delay_thresholds.csv"), use_container_width=True, hide_index=True)

        st.markdown("#### Interactive Single-Order Delay Risk Scorer")
        sc1, sc2, sc3, sc4 = st.columns(4)
        s_city = sc1.selectbox("City", ALL_CITIES, key="sc_city")
        s_pref = {"Bengaluru": "SBEN", "Mumbai": "SMUM", "Gurugram": "SGUR", "Hyderabad": "SHYD"}[s_city]
        s_store = sc2.selectbox("Store", [f"{s_pref}0{i}" for i in range(7)], key="sc_store")
        s_hr = sc3.slider("Order Hour (IST)", 0, 23, 1, key="sc_hr")
        s_gmv = sc4.number_input("Basket GMV (₹)", min_value=10.0, max_value=10000.0, value=480.0, step=20.0)
        res_s = ml_mod.score_single_order_delay_risk(ml_mod.load_delay_pipeline(), s_city, s_store, s_hr, 5, s_gmv)
        st.metric("Predicted Late Probability", f"{res_s['late_pct']:.1f}%", delta=f"Tier: {res_s['risk_tier']} (SLA {res_s['promised_minutes']} min)")
        if res_s["out_of_range_warning"]:
            st.warning("Input GMV falls outside observed training range (₹53–₹4,088); interpret cautiously.")

    with t_drf:
        st.subheader("Covariate & Target Drift (Ref Wks 9–12 vs Cur Wks 13–16)")
        drf = ml_mod.load_ml_csv("ml_drift_metrics.csv")
        fig_dr = px.bar(drf.sort_values("psi"), x="psi", y="feature", color="status", orientation="h",
                        color_discrete_map={"STABLE": "#009E73", "WATCH": "#E69F00", "RETRAIN": "#D55E00"},
                        title="Population Stability Index (PSI) — Thresholds: 0.10 Watch, 0.25 Retrain")
        fig_dr.add_vline(x=0.10, line_dash="dot", line_color="#E69F00")
        fig_dr.add_vline(x=0.25, line_dash="dash", line_color="#D55E00")
        fig_dr.update_layout(height=340)
        st.plotly_chart(fig_dr, use_container_width=True)
        st.dataframe(drf, use_container_width=True, hide_index=True)
        st.markdown("**Target Drift Summary**")
        st.dataframe(ml_mod.load_ml_csv("ml_target_drift.csv"), use_container_width=True, hide_index=True)
        st.markdown("**Rolling Weekly Demand Accuracy (Expanding Wks 12–16)**")
        st.dataframe(ml_mod.load_ml_csv("ml_rolling_accuracy.csv"), use_container_width=True, hide_index=True)
        with st.expander("🔍 Strict Feature Leakage Audit"):
            st.dataframe(ml_mod.load_ml_csv("ml_leakage_audit.csv"), use_container_width=True, hide_index=True)
        st.info("**Limitations:** Only 8 post-launch night weeks exist; static offline models require periodic retraining when PSI ≥ 0.25 or rolling MAE worsens >20%; external traffic/weather/holiday shocks are unmeasured.")

# -----------------------------------------------------------------------------
# Page 7: Data Quality & 12Q Reconciliation
# -----------------------------------------------------------------------------
elif page == "Data Quality & 12Q Recon":
    st.title("Data Quality & 12Q Reconciliation")
    st.caption(
        "Recomputes Q1–Q9 and Q12 live in DuckDB from `app/data/*.parquet`. "
        "**Q10 and Q11** are read from stored `app/data/audit_summary.json` "
        "(produced from raw/audit tables in Phase 1). This verifies **self-consistency** against `answers_table.csv`."
    )
    st.info(
        "**Scope note:** Default Overview KPIs cover **Since launch (Weeks 9–16: 173,726 orders)**, "
        "whereas **Q1 (316,981 orders)** covers **all 16 weeks**."
    )

    # 1. Automated DQ assertions from audit_summary.json
    audit = load_audit_json()
    st.subheader(f"Automated Data-Quality Checks ({audit.get('checks_passed', 0)}/{audit.get('checks_total', 0)} {audit.get('overall_status', 'N/A')})")
    if audit.get("checks"):
        chk_df = pd.DataFrame(audit["checks"])
        st.dataframe(chk_df, use_container_width=True, hide_index=True)
        st.caption(f"Generated at: `{audit.get('generated_at_utc', 'N/A')}` by `{audit.get('source_script', 'N/A')}`")

    # 2. Cleaning waterfall
    wf_df = load_waterfall()
    if not wf_df.empty:
        st.subheader("M1 Cleaning Waterfall")
        st.dataframe(wf_df, use_container_width=True, hide_index=True)

    # 3. Searchable 12Q Reconciliation + CSV download
    st.subheader("12-Question Reconciliation")
    rec = cached_reconciliation()
    search_q = st.text_input("Search questions or answers (e.g. 'margin', 'Q11', 'Hyderabad')")
    rec_view = rec[rec.apply(lambda r: search_q.lower() in (" ".join(r.astype(str))).lower(), axis=1)] if search_q else rec
    n_pass = int((rec["Status"] == "✅ Match").sum())
    if n_pass == 12:
        st.success(f"All {n_pass}/12 answers match `answers_table.csv` exactly!")
    else:
        st.error(f"{12 - n_pass} mismatches found ({n_pass}/12 match).")
    st.dataframe(rec_view, use_container_width=True, hide_index=True)

    ans_raw = load_answers_csv()
    st.download_button(
        label="⬇️ Download answers_table.csv",
        data=ans_raw.to_csv(index=False).encode("utf-8"),
        file_name="answers_table.csv",
        mime="text/csv",
    )

# -----------------------------------------------------------------------------
# Page 6: AI Business Analyst Assistant
# -----------------------------------------------------------------------------
else:
    st.title("🤖 AI Business Analyst")
    mode_lbl = analyst.active_mode_label()
    badge_color = "#16a34a" if mode_lbl.startswith("LLM") else "#1f6feb"
    st.markdown(
        f"Ask natural-language business questions grounded strictly in verified DuckDB views (`app/data/`). "
        f"<span style='background:{badge_color};color:#fff;padding:2px 8px;border-radius:10px;font-size:0.8em;'>"
        f"{mode_lbl}</span>",
        unsafe_allow_html=True,
    )
    use_sidebar_filters = st.toggle(
        "Use active sidebar filters",
        value=False,
        help="Default OFF queries the full post-launch dataset so answers reconcile with the CFO memo.",
    )
    active_filter = where_sql if use_sidebar_filters else None

    if "analyst_history" not in st.session_state:
        st.session_state["analyst_history"] = []
    if "analyst_context" not in st.session_state:
        st.session_state["analyst_context"] = actx.ConversationContext()

    ctx_obj: actx.ConversationContext = st.session_state["analyst_context"]

    top_cols = st.columns([4.2, 1.2, 1.0])
    with top_cols[0]:
        st.caption(
            f"**Context active:** `{ctx_obj.pill_text()}` · "
            + ("Scope: **Active sidebar filters**" if use_sidebar_filters
               else "Scope: **Full dataset** (`since_launch = true`, Wks 9–16)")
        )
    with top_cols[1]:
        if st.button("Reset context", use_container_width=True):
            ctx_obj.reset()
            st.rerun()
    with top_cols[2]:
        if st.button("Clear chat", use_container_width=True):
            st.session_state["analyst_history"] = []
            ctx_obj.reset()
            st.rerun()

    STARTERS = [
        "Why did late-night orders decrease?",
        "Which city and stores are losing the most money?",
        "Should we end the free-delivery waiver?",
        "Compare profitability by hour band (with fixed-cost caveat)",
        "What happens if we consolidate Hyderabad & Gurugram (4 → 2 per city)?",
        "Did the free-delivery waiver boost daytime orders?",
    ]
    st.caption("Try a starter question (or ask a follow-up like *'What about Bengaluru?'*, *'Break that down by hour band'*, *'What are the assumptions?'*):")
    chip_cols = st.columns(3)
    queued_q = st.session_state.pop("pending_analyst_prompt", None)
    for idx, prompt_txt in enumerate(STARTERS):
        if chip_cols[idx % 3].button(prompt_txt, key=f"starter_{idx}", use_container_width=True):
            queued_q = prompt_txt

    # Compact Voice Controls (routed 100% through verified ai_analyst.answer_question)
    with st.expander("🎙️ Ask by Voice (Browser Mic + Optional Audio Recorder)", expanded=False):
        vc1, vc2 = st.columns([1.2, 2.8])
        mic_lang = vc1.selectbox("Mic language", ["en-IN", "en-US"], key="voice_lang")
        tts_rate = vc1.slider("Speech speed", 0.9, 1.25, 1.0, 0.05, key="tts_rate")
        vc2.markdown("Quick voice-demo prompts:")
        qv1, qv2 = vc2.columns(2)
        if qv1.button("🎤 Which city is losing money?", use_container_width=True):
            queued_q = "Which city and stores are losing the most money?"
        if qv2.button("🎤 Show last week's order trends", use_container_width=True):
            queued_q = "Why did late-night orders decrease?"
        components.html(voice_mod.render_browser_stt_html(lang=mic_lang), height=118)
        if hasattr(st, "audio_input"):
            rec_audio = st.audio_input("Optional server-side recorder (requires GEMINI_API_KEY for transcription)")
            if rec_audio is not None:
                tr_txt, tr_msg = voice_mod.transcribe_audio_bytes(rec_audio.getvalue())
                if tr_txt:
                    edited = st.text_input("Confirm & edit voice transcript:", value=tr_txt, key="voice_confirm_txt")
                    if st.button("Run Voice Query"):
                        queued_q = edited
                else:
                    st.info(tr_msg)

    typed_q = st.chat_input("Ask a question or follow up (e.g., 'What about Bengaluru?', 'What are the assumptions?')...")
    user_q = typed_q or queued_q
    if user_q:
        resp = analyst.answer_question(
            get_analyst_db(), user_q, filter_where=active_filter, context=ctx_obj
        )
        st.session_state["analyst_history"].append({"question": user_q, "response": resp})

    for idx, item in enumerate(st.session_state["analyst_history"]):
        with st.chat_message("user"):
            st.markdown(item["question"])
        r = item["response"]
        with st.chat_message("assistant"):
            st.markdown(r.answer_md)
            st.caption(f"Mode: **{r.mode_used}** · Scope: {r.scope_note}")
            if r.caveats:
                for cv in r.caveats:
                    st.caption(f"⚠️ {cv}")
            # Interactive Plotly chart via shared app/analyst_charts.py
            fig_a = acharts.build_chart(r.dataframe, r.chart_spec)
            if fig_a is not None:
                st.plotly_chart(fig_a, use_container_width=True)
            # Spoken executive answer player on the latest assistant message
            if idx == len(st.session_state["analyst_history"]) - 1:
                spoken_txt = voice_mod.format_for_speech(r.answer_md, r.caveats)
                components.html(
                    voice_mod.render_browser_tts_html(spoken_txt, rate=st.session_state.get("tts_rate", 1.0), widget_id=f"tts_{idx}"),
                    height=44,
                )
                with st.expander("📝 Show spoken script", expanded=False):
                    st.write(spoken_txt)
            with st.expander("🔍 Show SQL, Data & Verification"):
                if r.sql_executed:
                    st.code(r.sql_executed, language="sql")
                if not r.dataframe.empty:
                    disp_df = r.dataframe.copy()
                    if "wow_pct_change" in disp_df.columns:
                        disp_df["wow_pct_change"] = disp_df["wow_pct_change"].apply(
                            lambda v: "—" if pd.isna(v) else f"{float(v):+.2f}%"
                        )
                    st.dataframe(disp_df, use_container_width=True, hide_index=True)
                    if r.csv_download_bytes:
                        st.download_button(
                            label="⬇️ Download result CSV",
                            data=r.csv_download_bytes,
                            file_name=f"analyst_result_{idx + 1}.csv",
                            mime="text/csv",
                            key=f"dl_analyst_{idx}",
                        )
                st.caption(f"Status: `{r.status}` · Rows returned: `{len(r.dataframe)}` · Grain/Scope: {r.scope_note}")
