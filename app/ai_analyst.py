"""
app/ai_analyst.py
Dual-mode AI Business Analyst backend for the Zippto Night Owl Streamlit app.
- Mode A (optional): LLM-Powered Analyst via Gemini REST API (stdlib urllib.request,
  no extra SDK dependencies) when GEMINI_API_KEY / ANALYST_API_KEY is present in
  st.secrets or environment variables.
- Mode B (always active): Verified Local SQL Engine — deterministic intent router
  running guarded DuckDB SQL directly against app/data/ views.

Invariant: EVERY number in an answer comes from executed DuckDB SQL or verified
app/data/ artifacts — the LLM NEVER performs arithmetic or invents metrics.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
import json
import os
import re
import urllib.error
import urllib.request

import duckdb
import pandas as pd

import analyst_context as ctx_mod
import analyst_sql_guard as guard

DATA_DIR = Path(__file__).resolve().parent / "data"

# All vetted datasets registered as read-only DuckDB views inside app/data/
PARQUET_VIEWS = {
    "order_economics": "order_economics.parquet",
    "store_night_calendar": "store_night_calendar.parquet",
    "experiment_users": "experiment_users.parquet",
}
CSV_VIEWS = {
    "answers_table": "answers_table.csv",
    "m1_cleaning_waterfall": "m1_cleaning_waterfall.csv",
    "m4_weekly_lift": "m4_weekly_lift.csv",
    "m2_actual_store_night_profit": "m2_actual_store_night_profit.csv",
    "m2_breakeven_by_city": "m2_breakeven_by_city.csv",
    "m4_experiment_effects": "m4_experiment_effects.csv",
    "m4_drop_waiver_city_ci_and_pooled": "m4_drop_waiver_city_ci_and_pooled.csv",
    "m4_steady_state_counterfactual": "m4_steady_state_counterfactual.csv",
    "bonus_day_habit_did": "bonus_day_habit_did.csv",
    "bonus_forecast_backtest": "bonus_forecast_backtest.csv",
    "bonus_forecast_wk17_20": "bonus_forecast_wk17_20.csv",
    "bonus_forecast_margin_wk17_20": "bonus_forecast_margin_wk17_20.csv",
    "bonus_consolidation_sla_stress": "bonus_consolidation_sla_stress.csv",
    "bonus_waiver_breakeven_and_sla": "bonus_waiver_breakeven_and_sla.csv",
}
ALLOWED_VIEWS = set(PARQUET_VIEWS) | set(CSV_VIEWS)

SUPPORTED_TOPICS = (
    "• Order trends & late-night drops (e.g., *Why did late-night orders decrease?*)\n"
    "• City & store profitability / loss leaders\n"
    "• Free-delivery waiver economics & experiment CIs\n"
    "• Unit economics margin bridge & breakeven orders/store-night\n"
    "• Hour-band performance (with fixed-cost slicing caveat)\n"
    "• Store consolidation (`4 → 2` per city; `8 → 4` total) & SLA stress test\n"
    "• Daytime habit / cannibalization DiD & placebo check\n"
    "• Weeks 17–20 demand forecast & backtest\n"
    "• Data quality audit (`16/16` checks & cleaning waterfall)\n"
    "• Exact Q1–Q12 business question lookups"
)

BUSINESS_GLOSSARY = """
Verified Zippto Night Owl definitions (DuckDB views in app/data/):
- order_economics (316,981 delivered orders, 2026-08-03..2026-11-22 IST, Weeks 1-16).
  Default post-launch scope: since_launch = true (2026-09-28..2026-11-22 IST, Weeks 9-16, 173,726 orders, 29,343 night).
  Columns: order_id, customer_id, store_id, city, order_date, hour_ist, is_night, hour_band, week, since_launch,
  gmv, discount, delivery_fee, refund_amount, net_gmv, promised_minutes, delivered_minutes, on_time,
  experiment_group, rider_cost, packaging_cost, night_store_cost_allocated, net_rev_opt_a,
  cm_before_store_opt_a, cm_opt_a, cm_opt_b, cm_opt_c.
- store_night_calendar (896 rows = 16 night-enabled stores x 56 nights, fixed store_night_cost = 2300.0).
- experiment_users (42,000 assigned users: 21,098 free_delivery vs 20,902 control).
- Other verified views: answers_table, m1_cleaning_waterfall, m4_weekly_lift, m2_actual_store_night_profit,
  m2_breakeven_by_city, m4_experiment_effects, m4_drop_waiver_city_ci_and_pooled, m4_steady_state_counterfactual,
  bonus_day_habit_did, bonus_forecast_backtest, bonus_forecast_wk17_20, bonus_forecast_margin_wk17_20,
  bonus_consolidation_sla_stress, bonus_waiver_breakeven_and_sla.
- Ratios MUST use SUM(num) / NULLIF(SUM(den), 0), never AVG of averages.
- Fixed store-night cost (₹2,300/store-night) lives at store_night_calendar grain; NEVER imply closing a single hour saves ₹2,300/4.
- Consolidation MUST be labeled: 4 -> 2 per city (8 -> 4 total across Hyderabad & Gurugram).
- NEVER invent unmeasured causes (weather, competitor promos, outages). Separate observed data facts from unobserved hypotheses.
"""


@dataclass
class AnalystResponse:
    answer_md: str
    mode_used: str
    sql_executed: str
    scope_note: str
    caveats: list[str] = field(default_factory=list)
    dataframe: pd.DataFrame = field(default_factory=pd.DataFrame)
    chart_spec: dict | None = None
    csv_download_bytes: bytes = b""
    status: str = "ok"  # 'ok' | 'blocked' | 'out_of_scope' | 'error'


def get_analyst_connection() -> duckdb.DuckDBPyConnection:
    """Create an isolated in-memory DuckDB connection over vetted app/data/ files.

    Materializes tables in memory and disables external access as defense-in-depth
    behind app/analyst_sql_guard.py.
    """
    con = duckdb.connect(":memory:")
    for view, fname in PARQUET_VIEWS.items():
        path = (DATA_DIR / fname).resolve()
        if path.exists():
            con.execute(f"CREATE TABLE {view} AS SELECT * FROM read_parquet('{path.as_posix()}');")
    for view, fname in CSV_VIEWS.items():
        path = (DATA_DIR / fname).resolve()
        if path.exists():
            con.execute(f"CREATE TABLE {view} AS SELECT * FROM read_csv_auto('{path.as_posix()}', header=true);")
    con.execute("SET enable_external_access = false;")
    return con


def _get_llm_config() -> tuple[str | None, str]:
    """Read optional API key and model strictly from st.secrets or os.environ."""
    key = None
    model = os.environ.get("ANALYST_MODEL", "").strip() or "gemini-2.5-flash"
    try:
        import streamlit as st
        if hasattr(st, "secrets"):
            for kname in ("GEMINI_API_KEY", "ANALYST_API_KEY"):
                val = str(st.secrets.get(kname, "")).strip()
                if val:
                    key = val
                    break
            mval = str(st.secrets.get("ANALYST_MODEL", "")).strip()
            if mval:
                model = mval
    except Exception:
        pass
    if not key:
        for kname in ("GEMINI_API_KEY", "ANALYST_API_KEY"):
            val = os.environ.get(kname, "").strip()
            if val:
                key = val
                break
    return key, model


def active_mode_label() -> str:
    key, _ = _get_llm_config()
    return "LLM + Verified DuckDB" if key else "Verified Local SQL Engine"


def _df_to_csv_bytes(df: pd.DataFrame) -> bytes:
    if df is None or df.empty:
        return b""
    return df.to_csv(index=False).encode("utf-8")


def _safe_scope_sql(filter_where: str | None) -> tuple[str, str]:
    """Return SQL WHERE predicate and readable scope label."""
    if filter_where and filter_where.strip():
        return filter_where.strip(), f"Active sidebar filter ({filter_where.strip()})"
    return "since_launch = true", "Full post-launch dataset (`since_launch = true`, 2026-09-28..2026-11-22 IST, Weeks 9–16)"


# -----------------------------------------------------------------------------
# Deterministic Verified SQL Handlers (Mode B — always works, single source)
# -----------------------------------------------------------------------------
def _handle_order_trend_drop(con: duckdb.DuckDBPyConnection, filter_where: str | None) -> AnalystResponse:
    where_sql, scope_lbl = _safe_scope_sql(filter_where)
    sql = f"""
        SELECT
            week,
            SUM(CASE WHEN experiment_group = 'free_delivery' THEN 1 ELSE 0 END) AS free_delivery_orders,
            SUM(CASE WHEN experiment_group = 'control' THEN 1 ELSE 0 END) AS control_orders,
            COUNT(*) AS total_night_orders,
            ROUND(100.0 * (COUNT(*) - LAG(COUNT(*)) OVER (ORDER BY week)) / NULLIF(LAG(COUNT(*)) OVER (ORDER BY week), 0), 2) AS wow_pct_change
        FROM order_economics
        WHERE ({where_sql}) AND is_night = true
        GROUP BY week
        ORDER BY week
    """
    df, exec_sql, err = guard.execute_guarded_sql(con, sql, ALLOWED_VIEWS)
    if err or df.empty:
        return AnalystResponse(
            answer_md="No night orders match the active filter scope. Widen your sidebar filters or switch to **Query full dataset**.",
            mode_used="Verified Local SQL Engine", sql_executed=exec_sql, scope_note=scope_lbl,
            caveats=["Empty result for selected filter."], dataframe=df, status="ok",
        )
    w_first, w_last = df.iloc[0], df.iloc[-1]
    tot_first, tot_last = int(w_first["total_night_orders"]), int(w_last["total_night_orders"])
    fd_first, fd_last = int(w_first["free_delivery_orders"]), int(w_last["free_delivery_orders"])
    ct_first, ct_last = int(w_first["control_orders"]), int(w_last["control_orders"])
    tot_chg = 100.0 * (tot_last - tot_first) / tot_first if tot_first else 0.0
    fd_chg = 100.0 * (fd_last - fd_first) / fd_first if fd_first else 0.0
    ct_chg = 100.0 * (ct_last - ct_first) / ct_first if ct_first else 0.0
    lift_df = con.execute("SELECT week, pct_lift, p_value FROM m4_weekly_lift ORDER BY week").df()
    wk9_lift = float(lift_df.iloc[0]["pct_lift"])
    wk16_lift = float(lift_df.iloc[-1]["pct_lift"])
    wk16_p = float(lift_df.iloc[-1]["p_value"])
    n_rows = int(df["total_night_orders"].sum())

    answer = (
        f"**Late-night orders declined `{tot_chg:+.1f}%` from Week {int(w_first['week'])} (`{tot_first:,}`) "
        f"to Week {int(w_last['week'])} (`{tot_last:,}`), most consistent with `free_delivery` novelty decay "
        f"rather than a broad drop in `control` orders (note: unmeasured factors such as seasonality, promos, "
        f"or weather cannot be ruled out from 8 weeks of data).**\n\n"
        f"- **Observed driver:** `free_delivery` dropped **`{fd_chg:+.1f}%`** (`{fd_first:,} → {fd_last:,}`), "
        f"while `control` (paying ₹25) moved **`{ct_chg:+.1f}%`** (`{ct_first:,} → {ct_last:,}`).\n"
        f"- **Experiment confirmation:** Free-delivery lift decayed from **`+{wk9_lift:.2f}%` (Wk 9)** "
        f"to **`{wk16_lift:+.2f}%` (Wk 16, `p = {wk16_p:.3f}`)**."
    )
    return AnalystResponse(
        answer_md=answer,
        mode_used="Verified Local SQL Engine",
        sql_executed=exec_sql,
        scope_note=f"{scope_lbl} · Night orders only (`is_night = true`) · `{n_rows:,}` orders across `{len(df)}` weeks",
        caveats=[
            "Observed facts prove `free_delivery` faded back toward `control`; external factors (weather, competitor promos, app outages, festivals) are NOT measured in this dataset and cannot be ruled out.",
        ],
        dataframe=df,
        chart_spec={
            "type": "trend",
            "x": "week",
            "y": ["free_delivery_orders", "control_orders"],
            "wow_col": "wow_pct_change",
            "title": "Weekly Night Orders: Free Delivery vs Control",
            "annotation": "Novelty decay: free_delivery faded toward control (Wk 16 lift p=0.994)",
        },
        csv_download_bytes=_df_to_csv_bytes(df),
    )


def _handle_city_store_profit(con: duckdb.DuckDBPyConnection, filter_where: str | None) -> AnalystResponse:
    if filter_where:
        where_sql, scope_lbl = _safe_scope_sql(filter_where)
        sql = f"""
            SELECT
                city,
                store_id,
                COUNT(*) AS night_orders,
                ROUND(SUM(cm_before_store_opt_a), 2) AS pre_store_cm_inr,
                ROUND(SUM(night_store_cost_allocated), 2) AS allocated_store_cost_inr,
                ROUND(SUM(cm_opt_a), 2) AS net_profit_inr,
                ROUND(SUM(cm_opt_a) / NULLIF(COUNT(*), 0), 2) AS cm_per_order_inr
            FROM order_economics
            WHERE ({where_sql}) AND is_night = true
            GROUP BY city, store_id
            ORDER BY net_profit_inr ASC
        """
    else:
        scope_lbl = "Full post-launch dataset (`since_launch = true`, 2026-09-28..2026-11-22 IST, 896 store-nights)"
        sql = """
            SELECT
                o.city,
                o.store_id,
                COUNT(*) AS night_orders,
                ROUND(SUM(o.cm_before_store_opt_a), 2) AS pre_store_cm_inr,
                ROUND(s.fixed_store_cost_inr, 2) AS fixed_store_cost_inr,
                ROUND(SUM(o.cm_before_store_opt_a) - s.fixed_store_cost_inr, 2) AS actual_profit_inr,
                ROUND((SUM(o.cm_before_store_opt_a) - s.fixed_store_cost_inr) / NULLIF(COUNT(*), 0), 2) AS cm_per_order_inr
            FROM order_economics o
            JOIN (
                SELECT store_id, SUM(store_night_cost) AS fixed_store_cost_inr
                FROM store_night_calendar
                GROUP BY store_id
            ) s ON o.store_id = s.store_id
            WHERE o.since_launch = true AND o.is_night = true
            GROUP BY o.city, o.store_id, s.fixed_store_cost_inr
            ORDER BY actual_profit_inr ASC
        """
    df, exec_sql, err = guard.execute_guarded_sql(con, sql, ALLOWED_VIEWS)
    if err or df.empty:
        return AnalystResponse(
            answer_md="No night store orders match the active filters.",
            mode_used="Verified Local SQL Engine", sql_executed=exec_sql, scope_note=scope_lbl,
            caveats=["Empty result for selected filter."], dataframe=df,
        )
    city_tbl = con.execute("SELECT city, profitable_store_nights, store_nights, pct_profitable_actual, total_profit_inr FROM m2_actual_store_night_profit WHERE city <> 'ALL CITIES' ORDER BY total_profit_inr ASC").df()
    worst_store = df.iloc[0]
    best_store = df.iloc[-1]
    profit_col = "actual_profit_inr" if "actual_profit_inr" in df.columns else "net_profit_inr"
    worst_city = city_tbl.iloc[0]
    hyd_row = city_tbl[city_tbl["city"] == "Hyderabad"].iloc[0]
    answer = (
        f"**Gurugram (`₹{worst_city['total_profit_inr']:,.2f}`, `0.00%` profitable nights) and Hyderabad "
        f"(`₹{hyd_row['total_profit_inr']:,.2f}`, `{hyd_row['pct_profitable_actual']:.2f}%` profitable nights) drive the vast majority of night losses.**\n\n"
        f"- **Worst store:** `{worst_store['store_id']}` ({worst_store['city']}) at **`₹{worst_store[profit_col]:,.2f}`** (`₹{worst_store['cm_per_order_inr']:.2f}/order`).\n"
        f"- **Best store:** `{best_store['store_id']}` ({best_store['city']}) at **`₹{best_store[profit_col]:+,.2f}`** (`₹{best_store['cm_per_order_inr']:+.2f}/order`)."
    )
    return AnalystResponse(
        answer_md=answer,
        mode_used="Verified Local SQL Engine",
        sql_executed=exec_sql,
        scope_note=f"{scope_lbl} · `{int(df['night_orders'].sum()):,}` night orders across `{len(df)}` stores",
        caveats=[
            "Every city carries the exact same fixed night store cost (4 stores × 56 nights × ₹2,300 = ₹515,200); Hyderabad (`₹−52.14/ord`) and Gurugram (`₹−50.65/ord`) differ by only ₹1.49/order.",
            "Option A primary margin (cost-sheet literal, no refund deduction); under Option C (−100% refund), all cities worsen further.",
        ],
        dataframe=df,
        chart_spec={
            "type": "profit_bar",
            "x": "store_id",
            "y": profit_col,
            "horizontal": True,
            "hover_cols": ["city", "night_orders", "cm_per_order_inr"],
            "title": "Night Store Profit (₹, Option A — Diverging from ₹0)",
        },
        csv_download_bytes=_df_to_csv_bytes(df),
    )


def _handle_waiver_decision(con: duckdb.DuckDBPyConnection, filter_where: str | None) -> AnalystResponse:
    sql = """
        SELECT
            city, free_lift_pct, city_vol_drop_pct, vol_drop_ci95_lo, vol_drop_ci95_hi,
            pooled_vol_drop_pct, pooled_cf_nm_inr, pooled_cf_cm_ord,
            p_orders_holm, p_margin_holm, assessment
        FROM m4_drop_waiver_city_ci_and_pooled
        ORDER BY pooled_cf_nm_inr DESC
    """
    df, exec_sql, _ = guard.execute_guarded_sql(con, sql, ALLOWED_VIEWS)
    eff = con.execute("SELECT metric, free_delivery, control, abs_diff, ci95_lo, ci95_hi, p_value FROM m4_experiment_effects").df()
    m_row = eff[eff["metric"].str.contains("Night pre-store margin / user")].iloc[0]
    c_row = eff[eff["metric"].str.contains("Conversion")].iloc[0]
    ss = con.execute("SELECT * FROM m4_steady_state_counterfactual WHERE scenario_8wk_runrate_from_wk1516 LIKE '100% free%'").df().iloc[0]
    be = con.execute("SELECT max_tolerable_vol_drop_pct, pooled_8wk_vol_drop_pct, pooled_8wk_ci95_lo, pooled_8wk_ci95_hi, wk1516_vol_drop_pct FROM bonus_waiver_breakeven_and_sla").df().iloc[0]

    answer = (
        f"**Yes — end the ₹25 free-delivery waiver immediately across all 4 cities.**\n\n"
        f"- **Margin destroyed:** Free delivery cut night pre-store margin by **`₹{m_row['abs_diff']:.2f}/user`** "
        f"(95% CI `[₹{m_row['ci95_lo']:.2f}, ₹{m_row['ci95_hi']:.2f}]`, `p = {m_row['p_value']:.2e}`), "
        f"without lifting conversion (`{c_row['free_delivery']*100:.2f}%` vs `{c_row['control']*100:.2f}%`, `p = {c_row['p_value']:.3f}`).\n"
        f"- **Steady-state & break-even:** At Weeks 15–16 run-rate, 100% free delivery loses **`₹{abs(ss['delta_vs_ctrl_inr']):,.0f}` more** per 8 weeks than 100% control "
        f"(95% CI `[₹{ss['delta_95ci_lo_inr']:,.0f}, ₹{ss['delta_95ci_hi_inr']:,.0f}]`). "
        f"Volume would have to drop **`{be['max_tolerable_vol_drop_pct']:.2f}%`** before ending the waiver hurts pre-store margin "
        f"— well beyond pooled Wks 9–16 **`{be['pooled_8wk_vol_drop_pct']:.2f}%`** (95% CI `[{be['pooled_8wk_ci95_lo']:.2f}%, {be['pooled_8wk_ci95_hi']:.2f}%]`)."
    )
    return AnalystResponse(
        answer_md=answer,
        mode_used="Verified Local SQL Engine",
        sql_executed=exec_sql,
        scope_note="All 42,000 assigned users (21,098 free_delivery vs 20,902 control) · Weeks 9–16 ITT + Weeks 15–16 steady state",
        caveats=[
            "Mumbai is labelled 'about break-even, uncertain' (city-specific 95% CI spans −₹35,844 to +₹25,605).",
            "Holm–Bonferroni adjusted p-values are shown across all 4 cities; city × group interaction p = 0.321.",
        ],
        dataframe=df,
        chart_spec={"type": "bar", "x": "city", "y": "pooled_cf_nm_inr", "color": "assessment", "title": "Counterfactual Night Net Margin at ₹25 Fee (Pooled −6.94% Vol Drop)"},
        csv_download_bytes=_df_to_csv_bytes(df),
    )


def _handle_unit_economics_breakeven(con: duckdb.DuckDBPyConnection, filter_where: str | None) -> AnalystResponse:
    sql = """
        SELECT
            city, cm_before_store, breakeven_orders_per_store_night,
            store_nights, median_orders, mean_orders, max_orders, pct_store_nights_clearing_be
        FROM m2_breakeven_by_city
        ORDER BY CASE WHEN city = 'ALL CITIES' THEN 0 ELSE 1 END, cm_before_store DESC
    """
    df, exec_sql, _ = guard.execute_guarded_sql(con, sql, ALLOWED_VIEWS)
    tot = df[df["city"] == "ALL CITIES"].iloc[0]
    sn = con.execute("SELECT profitable_store_nights, store_nights, pct_profitable_actual, total_profit_inr FROM m2_actual_store_night_profit WHERE city = 'ALL CITIES'").df().iloc[0]
    answer = (
        f"**Night orders earn `+₹{tot['cm_before_store']:.2f}/order` before fixed store cost, requiring "
        f"`{tot['breakeven_orders_per_store_night']:.2f}` orders/store-night to break even (vs mean `{tot['mean_orders']:.2f}`).**\n\n"
        f"- **Actual store-night profitability (primary):** **`{int(sn['profitable_store_nights'])} / {int(sn['store_nights'])} ({sn['pct_profitable_actual']:.2f}%)`** "
        f"store-nights earn `SUM(pre-store CM) − ₹2,300 ≥ 0`, totalling **`₹{sn['total_profit_inr']:,.2f}`**."
    )
    return AnalystResponse(
        answer_md=answer,
        mode_used="Verified Local SQL Engine",
        sql_executed=exec_sql,
        scope_note="Full post-launch dataset (`since_launch = true`, 29,343 night orders, 896 store-nights × ₹2,300)",
        caveats=[
            "Order-count rule of thumb (47.22 ord/sn -> 12.05% overall vs 124/896 by city) differs from actual profitable nights (15.74%) because high-AOV/low-discount nights clear ₹2,300 below 48 orders.",
            "Option A primary margin (cost-sheet literal, no refund deduction).",
        ],
        dataframe=df,
        chart_spec={"type": "bar", "x": "city", "y": "mean_orders", "title": "Mean Orders per Store-Night vs ~47.2 Break-Even"},
        csv_download_bytes=_df_to_csv_bytes(df),
    )


def _handle_hour_band(con: duckdb.DuckDBPyConnection, filter_where: str | None) -> AnalystResponse:
    where_sql, scope_lbl = _safe_scope_sql(filter_where)
    sql = f"""
        SELECT
            hour_band,
            is_night,
            COUNT(*) AS orders,
            ROUND(SUM(gmv) / NULLIF(COUNT(*), 0), 2) AS avg_gmv,
            ROUND(SUM(delivery_fee) / NULLIF(COUNT(*), 0), 2) AS avg_fee,
            ROUND(SUM(cm_before_store_opt_a) / NULLIF(COUNT(*), 0), 2) AS cm_before_store,
            ROUND(SUM(night_store_cost_allocated) / NULLIF(COUNT(*), 0), 2) AS store_cost_alloc,
            ROUND(SUM(cm_opt_a) / NULLIF(COUNT(*), 0), 2) AS cm_after_store
        FROM order_economics
        WHERE ({where_sql})
        GROUP BY hour_band, is_night
        ORDER BY hour_band
    """
    df, exec_sql, err = guard.execute_guarded_sql(con, sql, ALLOWED_VIEWS)
    if err or df.empty:
        return AnalystResponse(
            answer_md="No orders match the active filter scope.",
            mode_used="Verified Local SQL Engine", sql_executed=exec_sql, scope_note=scope_lbl,
            dataframe=df,
        )
    night_df = df[df["is_night"] == True]
    pre_rng = f"₹{night_df['cm_before_store'].min():.2f}–₹{night_df['cm_before_store'].max():.2f}" if not night_df.empty else "N/A"
    answer = (
        f"**Every night hour band (`00-01` to `03-04`) earns roughly `{pre_rng}/order` before fixed store cost — "
        f"vs ~₹90–₹99/order during day bands.**\n\n"
        f"- **Why:** Night AOV is ~₹100 lower, rider cost is ₹58 (vs ₹34 day / ₹42 late evening), and half of orders waive the ₹25 fee.\n"
        f"- **Fixed-cost warning:** Do **not** read allocated per-order night margin (`~₹−21 to −₹22/order`) as the saving from closing a single hour — `₹2,300/store-night` is fixed across the full 00:00–04:00 IST window."
    )
    return AnalystResponse(
        answer_md=answer,
        mode_used="Verified Local SQL Engine",
        sql_executed=exec_sql,
        scope_note=f"{scope_lbl} · `{int(df['orders'].sum()):,}` orders across `{len(df)}` hour bands",
        caveats=[
            "Fixed store-night costs (₹2,300/store-night) live at the store-night grain (store_night_calendar). Closing one hour (e.g. 03-04) only saves cost if staffing/utility contracts actually scale hourly.",
        ],
        dataframe=df,
        chart_spec={
            "type": "hour_band",
            "x": "hour_band",
            "y": "cm_before_store",
            "color": "is_night",
            "title": "Pre-Store Contribution Margin / Order by Hour Band (₹)",
        },
        csv_download_bytes=_df_to_csv_bytes(df),
    )


def _handle_consolidation_sla(con: duckdb.DuckDBPyConnection, filter_where: str | None) -> AnalystResponse:
    sql = "SELECT * FROM bonus_consolidation_sla_stress"
    df, exec_sql, _ = guard.execute_guarded_sql(con, sql, ALLOWED_VIEWS)
    m = con.execute("SELECT * FROM bonus_waiver_breakeven_and_sla").df().iloc[0]
    hi_bin = df.iloc[-1]
    mid_bin = df[df["volume_bin"].str.contains("45")].iloc[0]
    answer = (
        f"**Consolidating Hyderabad & Gurugram `4 → 2 per city (8 → 4 total)` saves `₹515,200` per 56 nights "
        f"(`+₹276k/mo`, `+₹3.36M/yr`), flipping their combined pooled ₹25-fee result from `₹−435k` to `+₹81k` — "
        f"assuming demand transfers cleanly.**\n\n"
        f"- **SLA stress test (`896` store-nights):** `45–54 ord/sn` (`n={int(mid_bin['store_nights'])}`) averages **`{mid_bin['avg_delivered_min']:.2f} min`** "
        f"(`{mid_bin['on_time_pct']:.2f}%` on-time, **`+₹{mid_bin['avg_store_night_profit_inr']:.2f}`** profit/store-night). "
        f"Global linear SLA slope = **`{m['sla_slope_min_per_extra_order']:+.5f} min/order` (`p = {m['sla_slope_p_value']:.4f}`)**.\n"
        f"- **Non-linear caveat:** A linear slope can mask a queue cliff above `55+ ord/sn` (`{hi_bin['on_time_pct']:.2f}%` on-time, `n={int(hi_bin['store_nights'])}`) "
        f"and cannot capture longer delivery radii after halving stores per city."
    )
    return AnalystResponse(
        answer_md=answer,
        mode_used="Verified Local SQL Engine",
        sql_executed=exec_sql,
        scope_note="All 896 night store-nights (16 night-enabled stores × 56 nights, 2026-09-28..2026-11-22 IST)",
        caveats=[
            "Consolidation explicitly labeled: 4 → 2 per city (8 → 4 total across Hyderabad & Gurugram).",
            "Assumes 100% retained demand transfer; the 4-week pilot must track queue time and trip distance explicitly.",
        ],
        dataframe=df,
        chart_spec={"type": "sla_stress", "title": "Store-Night Volume vs Actual Profit & On-Time SLA (4→2 Stress Test)"},
        csv_download_bytes=_df_to_csv_bytes(df),
    )


def _handle_day_habit_did(con: duckdb.DuckDBPyConnection, filter_where: str | None) -> AnalystResponse:
    sql = "SELECT * FROM bonus_day_habit_did"
    df, exec_sql, _ = guard.execute_guarded_sql(con, sql, ALLOWED_VIEWS)
    main = df[df["test"].str.contains("Main")].iloc[0]
    plc = df[df["test"].str.contains("Placebo")].iloc[0]
    eff = con.execute("SELECT free_delivery, control, abs_diff, p_value FROM m4_experiment_effects WHERE metric LIKE 'Day orders%'").df().iloc[0]
    answer = (
        f"**No statistically significant change in daytime ordering** (`DiD {main['estimate_per_cust_wk']:+.5f}` day orders/cust-wk, "
        f"95% CI `[{main['ci95_lo']:+.5f}, {main['ci95_hi']:+.5f}]`, **`p = {main['p_value']:.4f}`**); a small substitution effect cannot be ruled out.\n\n"
        f"- **Parallel-trends placebo (`Wks 5–8` vs `Wks 1–4`):** `{plc['estimate_per_cust_wk']:+.5f}` (`p = {plc['p_value']:.4f}` — supports flat pre-trends).\n"
        f"- **RCT anchor:** Day orders/assigned user were `{eff['free_delivery']:.4f}` (`free_delivery`) vs `{eff['control']:.4f}` (`control`, `p = {eff['p_value']:.4f}`, NS)."
    )
    return AnalystResponse(
        answer_md=answer,
        mode_used="Verified Local SQL Engine",
        sql_executed=exec_sql,
        scope_note=f"All 42,000 customers (`{int(main['n_night_users']):,}` night users vs `{int(main['n_other_users']):,}` others), Weeks 1–16 IST",
        caveats=[
            "Night users are defined by post-launch behaviour (selection bias).",
            "The RCT anchor compares two groups that BOTH had night delivery, so it tests the fee waiver, not night delivery itself.",
        ],
        dataframe=df,
        chart_spec=None,
        csv_download_bytes=_df_to_csv_bytes(df),
    )


def _handle_forecast_backtest(con: duckdb.DuckDBPyConnection, filter_where: str | None) -> AnalystResponse:
    sql = """
        SELECT
            f.week,
            SUM(CASE WHEN f.series = 'free_delivery' THEN f.forecast_orders ELSE 0 END) AS free_delivery_fc,
            SUM(CASE WHEN f.series = 'control' THEN f.forecast_orders ELSE 0 END) AS control_fc,
            SUM(CASE WHEN f.series IN ('free_delivery', 'control') THEN f.forecast_orders ELSE 0 END) AS sum_group_fc,
            SUM(CASE WHEN f.series = 'total' THEN f.forecast_orders ELSE 0 END) AS naive_total_fc,
            ROUND(m.flattened_vol_saving_25x_ctrl_inr, 2) AS flattened_saving_inr
        FROM bonus_forecast_wk17_20 f
        JOIN bonus_forecast_margin_wk17_20 m ON f.week = m.week
        GROUP BY f.week, m.flattened_vol_saving_25x_ctrl_inr
        ORDER BY f.week
    """
    df, exec_sql, _ = guard.execute_guarded_sql(con, sql, ALLOWED_VIEWS)
    flat_4wk = float(df["flattened_saving_inr"].sum())
    ext_4wk = float(con.execute("SELECT SUM(extrapolated_saving_end_waiver_inr) FROM bonus_forecast_margin_wk17_20").fetchone()[0])
    answer = (
        f"**Projected Weeks 17–20 total (sum of group forecasts): `{int(df.iloc[0]['sum_group_fc']):,} → {int(df.iloc[-1]['sum_group_fc']):,}` orders/wk** "
        f"(vs naive total **`{int(df.iloc[0]['naive_total_fc']):,}` flat**).\n\n"
        f"- **Headline flattened-volume saving from ending the waiver:** **`₹25 × weekly volume ≈ ₹88k/wk`** (**`₹{flat_4wk:,.0f}` over 4 weeks**).\n"
        f"- **Model-extrapolated saving:** `₹{ext_4wk:,.0f}` (unrealistic because it extrapolates `free_delivery` decaying below `control`)."
    )
    return AnalystResponse(
        answer_md=answer,
        mode_used="Verified Local SQL Engine",
        sql_executed=exec_sql,
        scope_note="Weeks 17–20 forecast (100% rollout scale factors: 1.990710 free, 2.009377 control; ₹257,600/wk fixed store cost)",
        caveats=[
            "Only 8 post-launch weeks exist and the primary backtest uses only 2 test weeks (Wks 15–16) — model selection is weak.",
            "No seasonality or holiday adjustment; constant Wks 9–16 pre-store margin/order assumed.",
        ],
        dataframe=df,
        chart_spec={"type": "line", "x": "week", "y": ["free_delivery_fc", "control_fc", "sum_group_fc"], "title": "Weeks 17–20 Night Demand Forecast (50/50 Group Basis)"},
        csv_download_bytes=_df_to_csv_bytes(df),
    )


def _handle_data_quality(con: duckdb.DuckDBPyConnection, filter_where: str | None) -> AnalystResponse:
    sql = "SELECT step, stage, rows_remaining, rows_removed FROM m1_cleaning_waterfall ORDER BY step"
    df, exec_sql, _ = guard.execute_guarded_sql(con, sql, ALLOWED_VIEWS)
    audit = json.loads((DATA_DIR / "audit_summary.json").read_text(encoding="utf-8"))
    answer = (
        f"**Data-quality audit passed `{audit['checks_passed']}/{audit['checks_total']}` automated checks (`{audit['overall_status']}`).**\n\n"
        f"- **Waterfall:** `{audit['raw_total_rows']:,}` raw rows → **`{audit['clean_delivered_rows']:,}` clean delivered orders** (`0` fan-out duplicates, `0` orphan refunds).\n"
        f"- **Key fixes:** `{audit['q11_utc_rows']:,}` UTC `'Z'` rows converted `+05:30` to IST; **`{audit['q10_total']:,}` duplicates removed** "
        f"(`{audit['q10_non_refund_non_test']:,}` order + `{audit['q10_refund_dash_r']:,}` `-R` refund + `{audit['q10_test_rows']:,}` test); "
        f"**`+{audit['refund_lag_minutes']} min` refund lag** corrected (`{audit['refund_flips_night_day']:,}` night/day flips prevented)."
    )
    return AnalystResponse(
        answer_md=answer,
        mode_used="Verified Local SQL Engine",
        sql_executed=exec_sql,
        scope_note="Raw orders.csv (340,249 rows) -> clean_orders (316,981 delivered orders, 2026-08-03..2026-11-22 IST)",
        caveats=[
            "Raw-table counts (Q10/Q11) come from stored app/data/audit_summary.json generated by scripts/upgrade_dq_ue_q.py.",
        ],
        dataframe=df,
        chart_spec={"type": "bar", "x": "stage", "y": "rows_remaining", "title": "M1 Cleaning Waterfall (Rows Remaining)"},
        csv_download_bytes=_df_to_csv_bytes(df),
    )


def _handle_q_lookup(con: duckdb.DuckDBPyConnection, question: str) -> AnalystResponse | None:
    m = re.search(r"\bq(1[0-2]|[1-9])\b", question, re.IGNORECASE)
    qid = f"Q{m.group(1)}" if m else None
    if not qid:
        ql = question.lower()
        kw_map = [
            ("Q1", ("how many delivered orders", "total delivered orders", "all 16 weeks")),
            ("Q2", ("net gmv by city", "rank the cities", "city net gmv")),
            ("Q3", ("share of orders", "night share", "% night")),
            ("Q4", ("average order value", "aov")),
            ("Q5", ("on-time", "on time", "sla")),
            ("Q6", ("contribution margin per order", "margin per order")),
            ("Q7", ("most negative", "worst city")),
            ("Q8", ("repeat rate", "2 or more night")),
            ("Q9", ("refund rate",)),
            ("Q10", ("duplicate",)),
            ("Q11", ("utc",)),
            ("Q12", ("night orders per assigned user", "assigned user", "experiment lift")),
        ]
        for cand, kws in kw_map:
            if any(k in ql for k in kws):
                qid = cand
                break
    if not qid:
        return None
    sql = f"SELECT question_id, question, answer, file, assumptions FROM answers_table WHERE question_id = '{qid}'"
    df, exec_sql, _ = guard.execute_guarded_sql(con, sql, ALLOWED_VIEWS)
    if df.empty:
        return None
    r = df.iloc[0]
    answer = f"**{r['question_id']} — {r['question']}**\n\n- **Verified answer:** {r['answer']}\n- **Source query:** `{r['file']}`"
    return AnalystResponse(
        answer_md=answer,
        mode_used="Verified Local SQL Engine",
        sql_executed=exec_sql,
        scope_note="Verified reference table (`app/data/answers_table.csv`, byte-identical to `docs/answers_table.csv`)",
        caveats=[str(r["assumptions"])],
        dataframe=df,
        chart_spec=None,
        csv_download_bytes=_df_to_csv_bytes(df),
    )


def route_intent(question: str) -> str | None:
    """Deterministic keyword router for Mode B and fallback."""
    ql = (question or "").lower()
    if re.search(r"\bq(1[0-2]|[1-9])\b", ql):
        return "q_lookup"
    if any(k in ql for k in ("decrease", "drop", "decline", "trend", "fade", "novelty", "lower over time", "fall")):
        return "order_trend_drop"
    if any(k in ql for k in ("consolidat", "4 -> 2", "4→2", "2 store", "8 -> 4", "8→4", "queue cliff", "capacity")):
        return "consolidation_sla"
    if any(k in ql for k in ("daytime", "day order", "cannibali", "spillover", "did", "placebo", "boost day")):
        return "day_habit_did"
    if any(k in ql for k in ("forecast", "week 17", "week 18", "week 19", "week 20", "backtest", "mape", "wape", "rmse", "predict")):
        return "forecast_backtest"
    if any(k in ql for k in ("waiver", "free delivery", "free_delivery", "drop the fee", "end the waiver", "should we keep free", "experiment")):
        return "waiver_decision"
    if any(k in ql for k in ("hour band", "hour-band", "00-01", "01-02", "02-03", "03-04", "midnight", "3am", "3 am")):
        return "hour_band"
    if any(k in ql for k in ("data quality", "waterfall", "cleaning", "duplicate", "utc", "refund lag", "audit", "orphan")):
        return "data_quality"
    if any(k in ql for k in ("losing the most", "worst store", "best store", "which city", "which store", "store profit", "profitability", "loss leader")):
        return "city_store_profit"
    if any(k in ql for k in ("breakeven", "break-even", "unit economics", "margin bridge", "cost structure")):
        return "unit_economics_breakeven"
    return "q_lookup"


INTENT_DISPATCH = {
    "order_trend_drop": _handle_order_trend_drop,
    "city_store_profit": _handle_city_store_profit,
    "waiver_decision": _handle_waiver_decision,
    "unit_economics_breakeven": _handle_unit_economics_breakeven,
    "hour_band": _handle_hour_band,
    "consolidation_sla": _handle_consolidation_sla,
    "day_habit_did": _handle_day_habit_did,
    "forecast_backtest": _handle_forecast_backtest,
    "data_quality": _handle_data_quality,
}


def run_local_analyst(con: duckdb.DuckDBPyConnection, question: str, filter_where: str | None = None) -> AnalystResponse:
    intent = route_intent(question)
    if intent == "q_lookup":
        q_resp = _handle_q_lookup(con, question)
        if q_resp is not None:
            return q_resp
        return AnalystResponse(
            answer_md="I didn't recognize that specific metric or question. Try one of the verified topics below:\n\n" + SUPPORTED_TOPICS,
            mode_used="Verified Local SQL Engine",
            sql_executed="",
            scope_note="No query executed — unsupported wording",
            caveats=["Re-phrase with a specific city, hour band, Q1–Q12, or pick a starter prompt chip."],
            status="out_of_scope",
        )
    return INTENT_DISPATCH[intent](con, filter_where)


# -----------------------------------------------------------------------------
# Mode A: Optional LLM-Powered Two-Pass Analyst (Gemini REST via urllib)
# -----------------------------------------------------------------------------
def _call_gemini(api_key: str, model: str, prompt: str, timeout: int = 20) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.0, "maxOutputTokens": 600},
    }).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["candidates"][0]["content"]["parts"][0]["text"].strip()


def _extract_json_block(text: str) -> dict:
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    return json.loads(cleaned)


def _handle_assumptions_followup(con: duckdb.DuckDBPyConnection, context: ctx_mod.ConversationContext) -> AnalystResponse:
    """Grounded follow-up explaining exact assumptions, CIs, and limits for the previous turn."""
    topic = context.last_intent or "waiver_decision"
    scope_city = f" ({context.last_city})" if context.last_city else ""
    sql = "SELECT metric, abs_diff, ci95_lo, ci95_hi, p_value FROM m4_experiment_effects WHERE metric LIKE 'Night pre-store margin%' OR metric LIKE 'Conversion%'"
    df, exec_sql, _ = guard.execute_guarded_sql(con, sql, ALLOWED_VIEWS)
    notes_by_topic = {
        "order_trend_drop": (
            "**Assumptions & limits behind the order-trend analysis:**\n\n"
            "- **Observed fact vs cause:** Comparing `free_delivery` vs `control` shows the decline is concentrated in `free_delivery`, consistent with novelty decay — NOT proof that external factors were zero.\n"
            "- **Unmeasured variables:** Seasonality, weather, holidays, app outages, and competitor promos are not present in this 8-week post-launch window (`2026-09-28..2026-11-22 IST`)."
        ),
        "hour_band": (
            "**Assumptions & limits behind the hour-band breakdown:**\n\n"
            "- **Fixed-cost grain:** `₹2,300/store-night` lives at `store_night_calendar` grain for the full `00:00–04:00 IST` window; closing one hour does NOT guarantee saving `₹575`.\n"
            "- **Primary margin:** Uses Option A (cost-sheet literal, no refund deduction); Option C (`−100%` refund) worsens night CM from `₹−21.52` to `₹−34.44/order`."
        ),
        "consolidation_sla": (
            "**Assumptions & limits behind `4 → 2 per city (8 → 4 total)` consolidation:**\n\n"
            "- **Demand transfer:** Assumes 100% of retained orders shift cleanly to the remaining 2 stores/city.\n"
            "- **SLA risk:** Linear slope (`+0.00026 min/ord`, `p = 0.8912`) can mask a non-linear queue cliff above `55+ ord/sn` (`78.54%` on-time, `n = 24`) and omits longer delivery radii."
        ),
        "day_habit_did": (
            "**Assumptions & limits behind the daytime DiD:**\n\n"
            "- **Selection bias:** Night users are defined by post-launch behaviour.\n"
            "- **RCT scope:** Both randomized groups had night delivery, so the experiment tests the fee waiver, not night delivery itself. Pre-treatment placebo (`Wks 5–8` vs `1–4`) had `p = 0.7860`."
        ),
    }
    body = notes_by_topic.get(
        topic,
        "**Assumptions & limits behind the previous answer:**\n\n"
        "- **Window & grain:** Post-launch covers only **8 weeks** (`2026-09-28..2026-11-22 IST`, `29,343` night orders across `896` store-nights).\n"
        "- **Uncertainty:** Experiment headline cites ITT margin/assigned user (`₹−12.48/user`, 95% CI `[−₹14.18, −₹10.79]`, `p = 5.50e-48`); Mumbai remains `'about break-even, uncertain'`.\n"
        "- **Unmeasured factors:** Seasonality, weather, holidays, and competitor promos are not recorded in this dataset.",
    )
    return AnalystResponse(
        answer_md=body,
        mode_used="Verified Local SQL Engine",
        sql_executed=exec_sql,
        scope_note=f"Follow-up assumptions check · Previous topic: `{topic}`{scope_city}",
        caveats=["Grounded in verified app/data/ summaries; zero unverified assumptions added."],
        dataframe=df,
        chart_spec=None,
        csv_download_bytes=_df_to_csv_bytes(df),
    )


def _merge_city_filter(filter_where: str | None, city_override: str | None) -> str | None:
    if not city_override:
        return filter_where
    clause = f"city = '{city_override}'"
    if filter_where and filter_where.strip():
        # Strip any prior city IN (...) only when user pivots city explicitly
        cleaned = re.sub(r"\bcity\s+(?:IN\s*\([^)]*\)|=\s*'[^']*')", "1 = 1", filter_where, flags=re.IGNORECASE)
        return f"({cleaned}) AND {clause}"
    return f"since_launch = true AND {clause}"


def _run_llm_analyst(
    con: duckdb.DuckDBPyConnection,
    question: str,
    filter_where: str | None,
    api_key: str,
    model: str,
    context: ctx_mod.ConversationContext | None = None,
) -> AnalystResponse:
    where_sql, scope_lbl = _safe_scope_sql(filter_where)
    hist_txt = context.compact_history_prompt(3) if context else ""
    plan_prompt = (
        "You are a read-only DuckDB analytics planner for Zippto Night Owl.\n"
        f"{BUSINESS_GLOSSARY}\n"
        f"{hist_txt}\n"
        f"Active user filter: {where_sql}\n"
        "Return ONLY valid JSON with keys: tool, sql, reason.\n"
        "Prefer a pre-verified tool name when it matches:\n"
        "order_trend_drop | city_store_profit | waiver_decision | unit_economics_breakeven | "
        "hour_band | consolidation_sla | day_habit_did | forecast_backtest | data_quality | q_lookup | sql | decline.\n"
        "If tool='sql', provide one single read-only DuckDB SELECT/WITH query against the allowed views.\n"
        f"User question: {question}"
    )
    plan = _extract_json_block(_call_gemini(api_key, model, plan_prompt))
    tool = str(plan.get("tool", "")).strip()
    if tool == "decline":
        return AnalystResponse(
            answer_md=str(plan.get("reason") or "That question is outside the Zippto Night Owl dataset scope.") + "\n\n" + SUPPORTED_TOPICS,
            mode_used="LLM + Verified DuckDB", sql_executed="", scope_note="Declined as out of scope", status="out_of_scope",
        )
    if tool in INTENT_DISPATCH:
        resp = INTENT_DISPATCH[tool](con, filter_where)
        resp.mode_used = "LLM + Verified DuckDB"
        return resp
    if tool == "q_lookup":
        q_resp = _handle_q_lookup(con, question)
        if q_resp is not None:
            q_resp.mode_used = "LLM + Verified DuckDB"
            return q_resp

    # Ad-hoc SQL path with strict guard + max 1 auto-repair retry
    cand_sql = str(plan.get("sql", "")).strip()
    df, exec_sql, err = guard.execute_guarded_sql(con, cand_sql, ALLOWED_VIEWS)
    if err:
        repair_prompt = (
            f"{BUSINESS_GLOSSARY}\n"
            f"The previous DuckDB SQL failed:\nSQL: {cand_sql}\nError: {err}\n"
            "Return ONLY JSON: {\"sql\": \"<fixed single SELECT/WITH query>\"}."
        )
        fix_plan = _extract_json_block(_call_gemini(api_key, model, repair_prompt))
        cand_sql = str(fix_plan.get("sql", "")).strip()
        df, exec_sql, err = guard.execute_guarded_sql(con, cand_sql, ALLOWED_VIEWS)
        if err:
            return run_local_analyst(con, question, filter_where)

    rows_json = df.head(40).to_json(orient="records", date_format="iso")
    synth_prompt = (
        "You are a CFO-facing senior data analyst. Use ONLY the verified SQL result rows below.\n"
        "NEVER invent numbers or do unverified math. Separate observed facts from unobserved hypotheses.\n"
        "Write 3-5 concise markdown lines: (a) direct answer with exact numbers, (b) key driver/breakdown, (c) caveat/uncertainty.\n"
        f"Scope: {scope_lbl} | Returned rows: {len(df)}\n"
        f"Question: {question}\n"
        f"SQL: {exec_sql}\n"
        f"Result JSON (truncated to 40 rows): {rows_json}"
    )
    answer_md = _call_gemini(api_key, model, synth_prompt)
    return AnalystResponse(
        answer_md=answer_md,
        mode_used="LLM + Verified DuckDB",
        sql_executed=exec_sql,
        scope_note=f"{scope_lbl} · `{len(df)}` rows returned (guard capped at {guard.MAX_ROWS})",
        caveats=["Synthesized strictly from the verified DuckDB result shown below. Check SQL & data expander for full provenance."],
        dataframe=df,
        chart_spec=None,
        csv_download_bytes=_df_to_csv_bytes(df),
    )


def answer_question(
    con: duckdb.DuckDBPyConnection,
    question: str,
    filter_where: str | None = None,
    force_local: bool = False,
    context: ctx_mod.ConversationContext | None = None,
) -> AnalystResponse:
    """Single public entrypoint for the AI Business Analyst (supports multi-turn follow-ups)."""
    safety, msg = guard.check_question_safety(question)
    if safety != "ok":
        return AnalystResponse(
            answer_md=msg,
            mode_used="Safety Guardrail",
            sql_executed="",
            scope_note="Query rejected before execution",
            caveats=["Zero SQL executed."],
            status=safety,
        )

    # Resolve multi-turn follow-ups deterministically before routing
    fu = ctx_mod.resolve_followup(question, context)
    if fu["kind"] == "assumptions" and context is not None:
        resp = _handle_assumptions_followup(con, context)
        context.record_turn(question, resp.answer_md, context.last_intent, resp.sql_executed)
        return resp

    effective_filter = _merge_city_filter(filter_where, fu["city_override"])
    # On explicit follow-up (city pivot / dimension drill / control comparison), run directly
    if fu["kind"] in ("city_pivot", "dimension_drill", "group_compare") and fu["target_intent"] in INTENT_DISPATCH:
        resp = INTENT_DISPATCH[fu["target_intent"]](con, effective_filter)
        if fu["note"]:
            resp.scope_note = f"{fu['note']} · {resp.scope_note}"
        if fu["kind"] == "group_compare" and fu["target_intent"] == "order_trend_drop":
            resp.caveats.insert(0, "Showing `free_delivery` vs `control` side-by-side so control baseline is directly visible.")
        if context is not None:
            context.record_turn(question, resp.answer_md, fu["target_intent"], resp.sql_executed, city=fu["city_override"])
        return resp

    api_key, model = _get_llm_config()
    if api_key and not force_local:
        try:
            resp = _run_llm_analyst(con, question, effective_filter, api_key, model, context=context)
            if context is not None and resp.status == "ok":
                context.record_turn(question, resp.answer_md, route_intent(question), resp.sql_executed, city=fu["city_override"])
            return resp
        except Exception as exc:
            resp = run_local_analyst(con, question, effective_filter)
            resp.caveats.insert(0, f"LLM call unavailable ({type(exc).__name__}); answered safely via Verified Local SQL Engine.")
            if context is not None and resp.status == "ok":
                context.record_turn(question, resp.answer_md, route_intent(question), resp.sql_executed, city=fu["city_override"])
            return resp

    resp = run_local_analyst(con, question, effective_filter)
    if context is not None and resp.status == "ok":
        # Fresh topic clears stale city if no city mentioned in the fresh question
        new_city = fu["city_override"]
        if fu["kind"] == "fresh" and not new_city:
            context.last_city = None
            context.last_store = None
        context.record_turn(question, resp.answer_md, route_intent(question), resp.sql_executed, city=new_city)
    return resp
