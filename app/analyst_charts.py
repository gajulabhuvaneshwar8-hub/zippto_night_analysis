"""
app/analyst_charts.py
Reusable, colorblind-friendly Plotly chart builders shared by the AI Analyst tab
and analytical views. Gracefully returns None on empty / 1-row / invalid inputs.
"""

from __future__ import annotations
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

# Colorblind-safe Okabe-Ito-inspired palette
BLUE = "#0072B2"      # control / primary positive / day
ORANGE = "#D55E00"    # free_delivery / night / loss
GREEN = "#009E73"     # profit / favorable
AMBER = "#E69F00"     # warning / reference
SKY = "#56B4E9"       # secondary series
SLATE = "#4B5563"     # neutral reference line


def _valid_df(df: pd.DataFrame | None, required: list[str], min_rows: int = 2) -> bool:
    if df is None or not isinstance(df, pd.DataFrame) or len(df) < min_rows:
        return False
    return all(c in df.columns for c in required)


def build_trend_chart(
    df: pd.DataFrame,
    x_col: str,
    y_cols: list[str],
    title: str = "Weekly Order Trend",
    show_wow_col: str | None = None,
    annotation_text: str | None = None,
) -> go.Figure | None:
    cols_present = [c for c in y_cols if c in (df.columns if df is not None else [])]
    if not _valid_df(df, [x_col]) or not cols_present:
        return None
    colors = [ORANGE, BLUE, GREEN, SKY]
    fig = go.Figure()
    for i, col in enumerate(cols_present):
        label = col.replace("_", " ").title()
        hover = f"Week %{{x}}<br>{label}: %{{y:,.0f}}"
        custom = None
        if show_wow_col and show_wow_col in df.columns and i == 0:
            wow_txt = df[show_wow_col].apply(lambda v: "—" if pd.isna(v) else f"{float(v):+.2f}%")
            custom = wow_txt
            hover += "<br>Total WoW: %{customdata}"
        fig.add_trace(go.Scatter(
            x=df[x_col],
            y=df[col],
            mode="lines+markers",
            name=label,
            line=dict(color=colors[i % len(colors)], width=2.4),
            marker=dict(size=7),
            customdata=custom,
            hovertemplate=hover + "<extra></extra>",
        ))
    fig.update_layout(
        title=title,
        xaxis_title=x_col.replace("_", " ").title(),
        yaxis_title="Orders",
        height=340,
        margin=dict(t=48, b=36, l=45, r=20),
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1),
        hovermode="x unified",
    )
    if annotation_text:
        fig.add_annotation(
            text=annotation_text, xref="paper", yref="paper",
            x=0.01, y=0.02, showarrow=False,
            font=dict(size=10, color=SLATE),
            bgcolor="rgba(248,250,252,0.85)", bordercolor="#CBD5E1", borderwidth=1,
        )
    return fig


def build_profit_bar_chart(
    df: pd.DataFrame,
    label_col: str,
    value_col: str,
    title: str = "Profitability (₹, Option A)",
    horizontal: bool = True,
    extra_hover_cols: list[str] | None = None,
) -> go.Figure | None:
    if not _valid_df(df, [label_col, value_col], min_rows=2):
        return None
    d = df.sort_values(value_col, ascending=True).copy()
    d["_status"] = d[value_col].apply(lambda v: "Profitable (>= ₹0)" if float(v) >= 0 else "Loss-making (< ₹0)")
    hover_data = {c: True for c in (extra_hover_cols or []) if c in d.columns}
    if horizontal:
        fig = px.bar(
            d, y=label_col, x=value_col, color="_status", orientation="h",
            color_discrete_map={"Profitable (>= ₹0)": GREEN, "Loss-making (< ₹0)": ORANGE},
            title=title, hover_data=hover_data,
            labels={value_col: "INR (₹)", label_col: "", "_status": ""},
        )
        fig.add_vline(x=0, line_dash="dot", line_color=SLATE, line_width=1.2)
    else:
        fig = px.bar(
            d, x=label_col, y=value_col, color="_status",
            color_discrete_map={"Profitable (>= ₹0)": GREEN, "Loss-making (< ₹0)": ORANGE},
            title=title, hover_data=hover_data,
            labels={value_col: "INR (₹)", label_col: "", "_status": ""},
        )
        fig.add_hline(y=0, line_dash="dot", line_color=SLATE, line_width=1.2)
    fig.update_layout(
        height=max(320, min(520, 26 * len(d) + 110)) if horizontal else 340,
        margin=dict(t=46, b=36, l=45, r=20),
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1),
    )
    return fig


def build_experiment_ci_chart(
    df: pd.DataFrame,
    x_col: str,
    y_col: str,
    ci_lo_col: str,
    ci_hi_col: str,
    title: str = "Weekly % Lift (Free Delivery vs Control, 95% CI)",
    ref_line: float | None = 14.85,
    ref_label: str = "8-wk pooled: +14.85%",
) -> go.Figure | None:
    if not _valid_df(df, [x_col, y_col, ci_lo_col, ci_hi_col], min_rows=2):
        return None
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=df[x_col], y=df[ci_hi_col], mode="lines", line=dict(width=0),
        showlegend=False, hoverinfo="skip",
    ))
    fig.add_trace(go.Scatter(
        x=df[x_col], y=df[ci_lo_col], mode="lines", line=dict(width=0),
        fill="tonexty", fillcolor="rgba(0,114,178,0.14)", name="95% CI ribbon",
        hoverinfo="skip",
    ))
    fig.add_trace(go.Scatter(
        x=df[x_col], y=df[y_col], mode="lines+markers",
        name="Effect estimate (95% CI)",
        line=dict(color=BLUE, width=2.4), marker=dict(size=7),
        error_y=dict(
            type="data", symmetric=False,
            array=df[ci_hi_col] - df[y_col],
            arrayminus=df[y_col] - df[ci_lo_col],
            color=SLATE, thickness=1.2,
        ),
    ))
    fig.add_hline(y=0, line_dash="dot", line_color="#111827", annotation_text="0% (No effect)")
    if ref_line is not None:
        fig.add_hline(y=ref_line, line_dash="dash", line_color=AMBER, annotation_text=ref_label)
    fig.update_layout(
        title=title, xaxis_title=x_col.replace("_", " ").title(),
        yaxis_title="% Lift", height=360,
        margin=dict(t=46, b=36, l=45, r=20),
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1),
    )
    return fig


def build_hour_band_chart(
    df: pd.DataFrame,
    x_col: str = "hour_band",
    y_col: str = "cm_before_store",
    period_col: str | None = "is_night",
    title: str = "Pre-Store Margin / Order by Hour Band (₹)",
) -> go.Figure | None:
    if not _valid_df(df, [x_col, y_col], min_rows=2):
        return None
    d = df.copy()
    if period_col and period_col in d.columns:
        d["_period"] = d[period_col].map({True: "Night (00–04)", False: "Day (06–24)"}).fillna(d[period_col].astype(str))
        fig = px.bar(
            d, x=x_col, y=y_col, color="_period",
            color_discrete_map={"Night (00–04)": ORANGE, "Day (06–24)": BLUE},
            title=title, labels={x_col: "Hour Band (IST)", y_col: "INR (₹) / Order", "_period": ""},
        )
    else:
        fig = px.bar(d, x=x_col, y=y_col, title=title, color_discrete_sequence=[BLUE])
    fig.add_hline(y=0, line_dash="dot", line_color=SLATE)
    fig.add_annotation(
        text="Fixed store-night cost (₹2,300) is NOT cleanly allocatable to single hours.",
        xref="paper", yref="paper", x=0.5, y=1.08, showarrow=False,
        font=dict(size=10, color=ORANGE),
    )
    fig.update_layout(height=355, margin=dict(t=62, b=36, l=45, r=20))
    return fig


def build_sla_stress_chart(
    df: pd.DataFrame,
    title: str = "Store-Night Volume vs Profit & On-Time SLA",
) -> go.Figure | None:
    needed = ["volume_bin", "avg_store_night_profit_inr", "on_time_pct"]
    if not _valid_df(df, needed, min_rows=2):
        return None
    labels = [
        f"{r['volume_bin']} (n={int(r['store_nights'])})" if "store_nights" in df.columns else str(r["volume_bin"])
        for _, r in df.iterrows()
    ]
    colors = [GREEN if float(v) >= 0 else ORANGE for v in df["avg_store_night_profit_inr"]]
    fig = go.Figure()
    fig.add_trace(go.Bar(x=labels, y=df["avg_store_night_profit_inr"], name="Avg Store-Night Profit (₹)", marker_color=colors))
    fig.add_trace(go.Scatter(
        x=labels, y=df["on_time_pct"], name="On-Time % (<=15 min)",
        yaxis="y2", mode="lines+markers", line=dict(color=BLUE, width=2.4), marker=dict(size=7),
    ))
    fig.update_layout(
        title=title,
        yaxis=dict(title="Avg Profit (₹)"),
        yaxis2=dict(title="On-Time %", overlaying="y", side="right", range=[70, 90]),
        height=360, margin=dict(t=46, b=36, l=45, r=45),
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1),
    )
    return fig


def build_chart(df: pd.DataFrame | None, chart_spec: dict | None) -> go.Figure | None:
    """Dynamic dispatcher from AnalystResponse.chart_spec -> Plotly Figure (or None)."""
    if not chart_spec or df is None or len(df) < 2:
        return None
    ctype = chart_spec.get("type", "")
    title = chart_spec.get("title", "")
    if ctype == "trend":
        return build_trend_chart(
            df, chart_spec["x"], chart_spec["y"], title=title,
            show_wow_col=chart_spec.get("wow_col"),
            annotation_text=chart_spec.get("annotation"),
        )
    if ctype == "profit_bar":
        return build_profit_bar_chart(
            df, chart_spec["x"], chart_spec["y"], title=title,
            horizontal=chart_spec.get("horizontal", True),
            extra_hover_cols=chart_spec.get("hover_cols"),
        )
    if ctype == "experiment_ci":
        return build_experiment_ci_chart(
            df, chart_spec["x"], chart_spec["y"], chart_spec["ci_lo"], chart_spec["ci_hi"],
            title=title, ref_line=chart_spec.get("ref_line", 14.85),
        )
    if ctype == "hour_band":
        return build_hour_band_chart(df, chart_spec["x"], chart_spec["y"], chart_spec.get("color"), title=title)
    if ctype == "sla_stress":
        return build_sla_stress_chart(df, title=title)
    if ctype == "line":
        y_cols = chart_spec["y"] if isinstance(chart_spec["y"], list) else [chart_spec["y"]]
        return build_trend_chart(df, chart_spec["x"], y_cols, title=title)
    if ctype == "bar":
        if not _valid_df(df, [chart_spec["x"], chart_spec["y"]], min_rows=2):
            return None
        kwargs = {"x": chart_spec["x"], "y": chart_spec["y"], "title": title}
        if chart_spec.get("color") and chart_spec["color"] in df.columns:
            kwargs["color"] = chart_spec["color"]
        fig = px.bar(df, **kwargs, color_discrete_sequence=[BLUE, ORANGE, GREEN, SKY])
        fig.update_layout(height=340, margin=dict(t=46, b=36, l=45, r=20))
        return fig
    return None
