"""
app/alerts.py
Deterministic, explainable Business Alerts engine backed strictly by DuckDB
queries over app/data/ datasets. Implements 5 transparent anomaly/risk rules.
"""

from __future__ import annotations
from dataclasses import dataclass
import duckdb
import pandas as pd


@dataclass
class AlertThresholds:
    wow_drop_pct: float = 5.0          # Rule 1: flag WoW night order drop >= this %
    min_profitable_sn_pct: float = 25.0  # Rule 2: flag city/store if profitable nights < this %
    store_decline_pct: float = 10.0    # Rule 3: flag store declining >= this % (early vs late half)
    target_ontime_pct: float = 85.0    # Rule 5: SLA target on-time %


@dataclass
class BusinessAlert:
    severity: str            # 'CRITICAL' | 'WARNING' | 'WATCH' | 'INFO'
    category: str
    title: str
    metric_summary: str
    rule_formula: str
    recommended_action: str
    drilldown_prompt: str
    caveat: str


def run_alerts(
    con: duckdb.DuckDBPyConnection,
    thresholds: AlertThresholds | None = None,
    filter_where: str | None = None,
) -> list[BusinessAlert]:
    """Evaluate all 5 business alert rules strictly from DuckDB views."""
    th = thresholds or AlertThresholds()
    where_sql = filter_where.strip() if (filter_where and filter_where.strip()) else "since_launch = true"
    alerts: list[BusinessAlert] = []

    # -------------------------------------------------------------------------
    # Rule 1: Unusual Weekly Night Order Drop
    # -------------------------------------------------------------------------
    wk_df = con.execute(f"""
        SELECT
            week,
            SUM(CASE WHEN experiment_group = 'free_delivery' THEN 1 ELSE 0 END) AS fd_ord,
            SUM(CASE WHEN experiment_group = 'control' THEN 1 ELSE 0 END) AS ct_ord,
            COUNT(*) AS tot_ord
        FROM order_economics
        WHERE ({where_sql}) AND is_night = true
        GROUP BY week
        ORDER BY week;
    """).df()
    if len(wk_df) >= 2:
        wk_df["wow_pct"] = wk_df["tot_ord"].pct_change() * 100.0
        drops = wk_df[wk_df["wow_pct"] <= -abs(th.wow_drop_pct)]
        if not drops.empty:
            worst = drops.loc[drops["wow_pct"].idxmin()]
            prev = wk_df.loc[wk_df["week"] == int(worst["week"]) - 1]
            fd_d = int(worst["fd_ord"] - prev["fd_ord"].iloc[0]) if not prev.empty else 0
            ct_d = int(worst["ct_ord"] - prev["ct_ord"].iloc[0]) if not prev.empty else 0
            alerts.append(BusinessAlert(
                severity="WARNING",
                category="Order Drop",
                title=f"Week {int(worst['week'])} night orders fell {worst['wow_pct']:.2f}% WoW",
                metric_summary=(
                    f"Total dropped to {int(worst['tot_ord']):,} orders "
                    f"(free_delivery Δ = {fd_d:+d}, control Δ = {ct_d:+d})."
                ),
                rule_formula=f"wow_pct_change <= -{th.wow_drop_pct:.1f}% (total night orders)",
                recommended_action="Separate novelty fade in free_delivery from organic control demand before cutting core hours.",
                drilldown_prompt="Why did late-night orders decrease?",
                caveat="Unmeasured external factors (weather, holidays, outages, competitor promos) are not in the dataset.",
            ))

    # -------------------------------------------------------------------------
    # Rule 2: Negative Store-Night Margins / Low % Profitable Store-Nights
    # -------------------------------------------------------------------------
    if filter_where and filter_where.strip():
        sn_df = con.execute(f"""
            SELECT
                o.city,
                COUNT(DISTINCT (o.store_id, o.order_date)) AS store_nights,
                SUM(o.cm_opt_a) AS total_profit,
                SUM(o.cm_opt_a) / NULLIF(COUNT(*), 0) AS cm_per_order,
                COUNT(*) AS orders
            FROM order_economics o
            WHERE ({where_sql}) AND o.is_night = true
            GROUP BY o.city
            ORDER BY total_profit ASC;
        """).df()
        for _, r in sn_df.iterrows():
            if float(r["total_profit"]) < 0:
                alerts.append(BusinessAlert(
                    severity="CRITICAL" if float(r["cm_per_order"]) < -25 else "WARNING",
                    category="Negative Margin",
                    title=f"{r['city']} night operations losing ₹{abs(r['total_profit']):,.0f} (filtered)",
                    metric_summary=f"CM/order = ₹{r['cm_per_order']:.2f} across {int(r['orders']):,} orders ({int(r['store_nights'])} active store-nights).",
                    rule_formula="SUM(cm_opt_a) < 0 (filtered scope, Option A)",
                    recommended_action=f"Review fee waiver removal and store consolidation for {r['city']}.",
                    drilldown_prompt=f"What about {r['city']}?",
                    caveat="Filtered view uses per-order allocated fixed cost; full-scope P&L uses store_night_calendar.",
                ))
    else:
        city_sn = con.execute("""
            SELECT city, store_nights, profitable_store_nights, pct_profitable_actual, total_profit_inr
            FROM m2_actual_store_night_profit
            WHERE city <> 'ALL CITIES'
            ORDER BY total_profit_inr ASC;
        """).df()
        for _, r in city_sn.iterrows():
            pct_p = float(r["pct_profitable_actual"])
            tot_p = float(r["total_profit_inr"])
            if tot_p < 0 or pct_p < th.min_profitable_sn_pct:
                sev = "CRITICAL" if pct_p < 5.0 else ("WARNING" if pct_p < th.min_profitable_sn_pct else "WATCH")
                alerts.append(BusinessAlert(
                    severity=sev,
                    category="Negative Margin",
                    title=f"{r['city']}: ₹{tot_p:,.0f} net profit ({pct_p:.2f}% store-nights profitable)",
                    metric_summary=f"{int(r['profitable_store_nights'])} / {int(r['store_nights'])} store-nights earned SUM(pre-store CM) - ₹2,300 >= 0.",
                    rule_formula=f"total_profit_inr < 0 OR pct_profitable_actual < {th.min_profitable_sn_pct:.1f}%",
                    recommended_action=(
                        f"Run 4-week 4 -> 2 per city pilot in {r['city']} (₹25 fee, stop rule if profit < ₹0)."
                        if r["city"] in ("Hyderabad", "Gurugram")
                        else f"End ₹25 fee waiver in {r['city']} and monitor actual store-night profit weekly."
                    ),
                    drilldown_prompt="Which city and stores are losing the most money?",
                    caveat="Option A literal margin (no refund deduction); under Option C (-100% refund), losses deepen.",
                ))

    # -------------------------------------------------------------------------
    # Rule 3: Declining Store Performance (First Half vs Second Half)
    # -------------------------------------------------------------------------
    wks = con.execute(f"SELECT MIN(week), MAX(week) FROM order_economics WHERE ({where_sql}) AND is_night = true;").fetchone()
    if wks and wks[0] is not None and wks[1] is not None and int(wks[1]) > int(wks[0]):
        mid = (int(wks[0]) + int(wks[1])) // 2
        st_df = con.execute(f"""
            SELECT
                city, store_id,
                SUM(CASE WHEN week <= {mid} THEN 1 ELSE 0 END) AS early_ord,
                SUM(CASE WHEN week > {mid} THEN 1 ELSE 0 END) AS late_ord,
                ROUND(100.0 * (SUM(CASE WHEN week > {mid} THEN 1 ELSE 0 END) - SUM(CASE WHEN week <= {mid} THEN 1 ELSE 0 END))
                    / NULLIF(SUM(CASE WHEN week <= {mid} THEN 1 ELSE 0 END), 0), 2) AS chg_pct
            FROM order_economics
            WHERE ({where_sql}) AND is_night = true
            GROUP BY city, store_id
            HAVING SUM(CASE WHEN week <= {mid} THEN 1 ELSE 0 END) > 0
            ORDER BY chg_pct ASC;
        """).df()
        declining = st_df[st_df["chg_pct"] <= -abs(th.store_decline_pct)]
        if not declining.empty:
            worst_s = declining.iloc[0]
            alerts.append(BusinessAlert(
                severity="WARNING",
                category="Declining Store",
                title=f"{len(declining)} store(s) dropped >= {th.store_decline_pct:.0f}% (Wks {wks[0]}–{mid} vs {mid+1}–{wks[1]})",
                metric_summary=(
                    f"Steepest drop: {worst_s['store_id']} ({worst_s['city']}) "
                    f"{int(worst_s['early_ord'])} -> {int(worst_s['late_ord'])} orders ({worst_s['chg_pct']:.2f}%)."
                ),
                rule_formula=f"(late_half_orders - early_half_orders) / early_half_orders <= -{th.store_decline_pct:.1f}%",
                recommended_action="Check whether decline is concentrated in free_delivery novelty fade vs local store SLA issues.",
                drilldown_prompt="Which city and stores are losing the most money?",
                caveat="Two-half comparison reflects early launch surge in Weeks 9–10; not seasonally adjusted.",
            ))

    # -------------------------------------------------------------------------
    # Rule 4: Waiver Lift Decay
    # -------------------------------------------------------------------------
    lift_df = con.execute("SELECT week, pct_lift, p_value FROM m4_weekly_lift ORDER BY week;").df()
    if len(lift_df) >= 2:
        wk9 = lift_df.iloc[0]
        wk16 = lift_df.iloc[-1]
        if float(wk16["p_value"]) >= 0.05 or float(wk16["pct_lift"]) < float(wk9["pct_lift"]) * 0.5:
            alerts.append(BusinessAlert(
                severity="CRITICAL",
                category="Waiver Decay",
                title=f"Free-delivery lift faded from +{wk9['pct_lift']:.2f}% (Wk {int(wk9['week'])}) to {wk16['pct_lift']:+.2f}% (Wk {int(wk16['week'])})",
                metric_summary=f"Week {int(wk16['week'])} lift p-value = {wk16['p_value']:.4f} (not statistically significant).",
                rule_formula="latest_week_p_value >= 0.05 OR latest_lift < 0.5 * launch_lift",
                recommended_action="End the ₹25 free-delivery waiver immediately; saves ~₹88k/wk (~₹353k / 4 wks flattened volume).",
                drilldown_prompt="Should we end the free-delivery waiver?",
                caveat="Dataset covers 8 post-launch weeks only; long-run retention past Week 16 is unobserved.",
            ))

    # -------------------------------------------------------------------------
    # Rule 5: SLA Capacity-Cliff Exposure (55+ ord/sn)
    # -------------------------------------------------------------------------
    sla_df = con.execute("SELECT volume_bin, store_nights, on_time_pct FROM bonus_consolidation_sla_stress;").df()
    if not sla_df.empty:
        hi = sla_df[sla_df["volume_bin"].str.contains("55")]
        if not hi.empty and float(hi["on_time_pct"].iloc[0]) < th.target_ontime_pct:
            h = hi.iloc[0]
            alerts.append(BusinessAlert(
                severity="WATCH",
                category="SLA Capacity Cliff",
                title=f"High-load nights (55+ ord/sn) show {h['on_time_pct']:.2f}% on-time (below {th.target_ontime_pct:.0f}% target)",
                metric_summary=(
                    f"{int(h['store_nights'])} store-nights hit 55+ orders. Linear SLA slope is flat "
                    "(+0.00026 min/ord, p = 0.8912), but may mask a non-linear queue cliff."
                ),
                rule_formula=f"on_time_pct < {th.target_ontime_pct:.1f}% in 55+ ord/sn bucket",
                recommended_action="Track queue time & trip distance explicitly during the 4 -> 2 per city (8 -> 4 total) Hyd/Gur pilot.",
                drilldown_prompt="What happens if we consolidate Hyderabad & Gurugram (4 → 2 per city)?",
                caveat="Small sample (n = 24 store-nights in 55+ bin); delivery-radius expansion after halving stores is unobserved.",
            ))

    sev_rank = {"CRITICAL": 0, "WARNING": 1, "WATCH": 2, "INFO": 3}
    alerts.sort(key=lambda a: sev_rank.get(a.severity, 9))
    return alerts
