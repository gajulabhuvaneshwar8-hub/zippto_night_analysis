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
import cfo_pdf
import queries as q

st.set_page_config(
    page_title="Zippto Night Owl Analytics",
    page_icon="🌙",
    layout="wide",
)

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

page_options = [
    "Overview & KPIs",
    "Drill-Down & Trends",
    "Experiment (M4)",
    "What-If Margin Simulator",
    "Alerts & CFO Report",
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

# -----------------------------------------------------------------------------
# Page 6: Data Quality & 12Q Reconciliation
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
