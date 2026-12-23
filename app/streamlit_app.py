"""
Zippto Night Owl — Streamlit Dashboard (M5)
Reads ONLY compact parquet files in app/data/ via DuckDB using relative paths.
Deployable directly to Streamlit Community Cloud with app/requirements.txt.
"""

from pathlib import Path
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import queries as q

st.set_page_config(
    page_title="Zippto Night Owl Analytics",
    page_icon="🌙",
    layout="wide",
)

ALL_CITIES = ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]
ALL_BANDS = ["00-01", "01-02", "02-03", "03-04", "06-11", "11-16", "16-22", "22-24"]
ALL_GROUPS = ["free_delivery", "control"]


@st.cache_resource
def get_db():
    return q.get_connection()


con = get_db()

# -----------------------------------------------------------------------------
# Sidebar Filters (defaults reproduce docs/answers_table.csv exactly)
# -----------------------------------------------------------------------------
st.sidebar.title("🌙 Zippto Night Owl")
st.sidebar.caption("Source: `clean_orders` / `order_economics` (Parquet + DuckDB)")

page = st.sidebar.radio(
    "Page",
    ["Overview & KPIs", "Drill-Down & Trends", "Experiment (M4)", "Reconciliation (12 Qs)"],
)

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

# -----------------------------------------------------------------------------
# Page 1: Overview & KPIs
# -----------------------------------------------------------------------------
if page == "Overview & KPIs":
    st.title("Zippto Night Owl — Executive Overview")
    st.caption(
        f"**Active scope:** {period_choice}, Weeks {week_range[0]}–{week_range[1]} · "
        f"Margin view: **{margin_label}** · All ratios computed as `SUM / SUM`. "
        "*(Note: Default KPI view is **since launch** — Weeks 9–16, 173,726 orders — "
        "while **Q1 = 316,981** covers **all 16 weeks**; switch Period to 'All 16 weeks' to view Q1.)*"
    )

    k = q.query_kpis(con, where_sql, margin_col)

    r1 = st.columns(4)
    r1[0].metric("Delivered Orders", f"{k['orders']:,}")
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

    # Margin by hour band chart
    st.subheader("Margin per Order by Hour Band (IST)")
    hb = q.query_by_hour_band(con, where_sql, margin_col)
    if not hb.empty:
        hb["Period"] = hb["is_night"].map({True: "Night (00–04)", False: "Day"})
        fig_hb = px.bar(
            hb,
            x="hour_band",
            y="margin_per_order",
            color="Period",
            color_discrete_map={"Night (00–04)": "#d97706", "Day": "#1f6feb"},
            text="margin_per_order",
            labels={"hour_band": "Hour Band (IST)", "margin_per_order": "Contribution Margin / Order (₹)"},
        )
        fig_hb.update_traces(texttemplate="₹%{text:.2f}", textposition="outside")
        fig_hb.add_hline(y=0, line_dash="dot", line_color="#111827")
        fig_hb.update_layout(height=380, margin=dict(t=20, b=20))
        st.plotly_chart(fig_hb, use_container_width=True)

        st.subheader("City Summary")
        city_df = q.query_by_city(con, where_sql, margin_col)
        st.dataframe(city_df, use_container_width=True, hide_index=True)
    else:
        st.warning("No orders match the current filters.")

# -----------------------------------------------------------------------------
# Page 2: Drill-Down & Trends
# -----------------------------------------------------------------------------
elif page == "Drill-Down & Trends":
    st.title("Drill-Down: City → Store → Hour & Weekly Trend")
    st.caption(f"Margin view: **{margin_label}**")

    city_df = q.query_by_city(con, where_sql, margin_col)
    if city_df.empty:
        st.warning("No orders match the current filters.")
    else:
        # 1. City
        st.subheader("1. By City")
        col1, col2 = st.columns([1.2, 1])
        with col1:
            fig_c = px.bar(
                city_df, x="city", y="margin_per_order", color="city",
                text="margin_per_order",
                labels={"margin_per_order": "Margin / Order (₹)", "city": "City"},
            )
            fig_c.update_traces(texttemplate="₹%{text:.2f}", textposition="outside")
            fig_c.add_hline(y=0, line_dash="dot", line_color="#111827")
            fig_c.update_layout(showlegend=False, height=340, margin=dict(t=20, b=20))
            st.plotly_chart(fig_c, use_container_width=True)
        with col2:
            st.dataframe(city_df, use_container_width=True, hide_index=True)

        # 2. Store drill-down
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

        # 3. Hour drill-down
        st.subheader("3. Drill Into Hours (IST)")
        store_opts = ["All stores in selection"] + store_df["store_id"].tolist()
        sel_store = st.selectbox("Select store (optional)", store_opts)
        hr_df = q.query_by_hour(
            con, where_sql, margin_col,
            None if sel_store == "All stores in selection" else sel_store,
        )
        fig_h = px.bar(
            hr_df, x="hour_ist", y="orders", color="margin_per_order",
            color_continuous_scale="RdYlGn",
            labels={"hour_ist": "Hour of Day (IST)", "orders": "Orders", "margin_per_order": "Margin/Order (₹)"},
            title=f"Orders & Margin by Hour — {sel_store}",
        )
        fig_h.update_layout(height=340, margin=dict(t=40, b=20))
        st.plotly_chart(fig_h, use_container_width=True)

        # 4. Week trend
        st.subheader("4. Weekly Trend")
        wk_df = q.query_by_week(con, where_sql, margin_col)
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
    exp_df = q.query_experiment_summary(con, cities, exp_wk)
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
    wk_lift = pd.read_csv(q.WEEKLY_LIFT_CSV)
    fig_l = go.Figure()
    fig_l.add_trace(go.Scatter(
        x=wk_lift["week"],
        y=wk_lift["pct_lift"],
        mode="lines+markers",
        name="Weekly % lift",
        line=dict(color="#1f6feb", width=2.5),
        marker=dict(size=8),
        error_y=dict(
            type="data",
            symmetric=False,
            array=wk_lift["ci95_hi_pct"] - wk_lift["pct_lift"],
            arrayminus=wk_lift["pct_lift"] - wk_lift["ci95_lo_pct"],
        ),
    ))
    fig_l.add_hline(y=0, line_dash="dot", line_color="#111827", annotation_text="0% (No effect)")
    fig_l.add_hline(y=14.85, line_dash="dash", line_color="#d97706", annotation_text="8-wk overall: +14.85%")
    fig_l.update_layout(
        xaxis_title="Week (Week 9 = Launch: 28 Sep 2026)",
        yaxis_title="% Lift in Night Orders / Assigned User",
        height=400,
        margin=dict(t=20, b=20),
    )
    st.plotly_chart(fig_l, use_container_width=True)
    st.dataframe(wk_lift, use_container_width=True, hide_index=True)

# -----------------------------------------------------------------------------
# Page 4: Reconciliation (12 Questions)
# -----------------------------------------------------------------------------
else:
    st.title("Reconciliation — All 12 Answers (Self-Consistency Check)")
    st.caption(
        "Recomputes Q1–Q9 and Q12 live in DuckDB from `app/data/*.parquet`. "
        "**Q10 and Q11** are read from the stored `app/data/audit_summary.json` "
        "(produced in Phase 1 from the raw/audit tables), because raw `orders.csv` is not bundled for deployment. "
        "This check verifies **self-consistency** against the saved `answers_table.csv`."
    )
    st.info(
        "**Scope note:** Default dashboard KPIs show **Since launch (Weeks 9–16: 173,726 orders)**, "
        "whereas **Q1 (316,981 orders)** covers **all 16 weeks**."
    )
    rec = q.run_reconciliation(con)
    n_pass = int((rec["Status"] == "✅ Match").sum())
    if n_pass == 12:
        st.success(f"All {n_pass}/12 answers match `answers_table.csv` exactly!")
    else:
        st.error(f"{12 - n_pass} mismatches found ({n_pass}/12 match).")
    st.dataframe(rec, use_container_width=True, hide_index=True)
