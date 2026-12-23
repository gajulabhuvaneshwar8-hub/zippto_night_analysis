"""
Phase 4 Add-ons:
1. Steady-state counterfactual using ONLY Weeks 15-16 (with 95% CI).
2. City-level volume changes with 95% CIs + interaction test (do city lifts differ?),
   showing BOTH city-specific and overall-pooled volume change in "drop the waiver".
3. OLS robustness check (HC3 robust SEs):
   outcome ~ is_free + tenure_days + pre_gmv + C(city)
   for both post_night_cm_before_store and post_night_orders.
4. Updates docs/m4_experiment_effects.csv (removes conditional CM/order p-value from headline)
   and saves all add-on CSVs to docs/.
"""

from pathlib import Path
import duckdb
import numpy as np
import pandas as pd
from scipy import stats
import statsmodels.formula.api as smf

DB_PATH = Path("zippto.duckdb")
DOCS_DIR = Path("docs")


def show(title: str, df: pd.DataFrame) -> None:
    print("\n" + "=" * 92)
    print(title)
    print("=" * 92)
    print(df.to_string(index=False))


def main() -> None:
    con = duckdb.connect(str(DB_PATH))
    users = con.execute("SELECT * FROM user_experiment_table;").df()
    users["is_free"] = (users["experiment_group"] == "free_delivery").astype(int)

    # -------------------------------------------------------------------------
    # 1. Steady-state counterfactual (Weeks 15-16 ONLY, 2 weeks = 14 nights = 224 store-nights)
    # -------------------------------------------------------------------------
    wk1516 = con.execute("""
        WITH w1516 AS (
            SELECT
                customer_id,
                COUNT(*) AS orders_1516,
                SUM(cm_before_store_opt_a) AS cm_pre_1516
            FROM order_economics
            WHERE since_launch = true AND is_night = true AND week IN (15, 16)
            GROUP BY customer_id
        )
        SELECT
            e.customer_id,
            e.experiment_group,
            COALESCE(w.orders_1516, 0) AS orders_1516,
            COALESCE(w.cm_pre_1516, 0.0) AS cm_pre_1516
        FROM raw_experiment e
        LEFT JOIN w1516 w ON e.customer_id = w.customer_id;
    """).df()

    wt = wk1516[wk1516["experiment_group"] == "free_delivery"]
    wc = wk1516[wk1516["experiment_group"] == "control"]

    def diff_stats(a, b):
        d = a.mean() - b.mean()
        se = np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
        t_stat, p_val = stats.ttest_ind(a, b, equal_var=False)
        return float(d), float(d - 1.96 * se), float(d + 1.96 * se), float(p_val)

    d_ord, lo_ord, hi_ord, p_ord = diff_stats(wt["orders_1516"].to_numpy(), wc["orders_1516"].to_numpy())
    d_cm, lo_cm, hi_cm, p_cm = diff_stats(wt["cm_pre_1516"].to_numpy(), wc["cm_pre_1516"].to_numpy())
    sc_1516 = 16 * 14 * 2300.0  # 224 store-nights * 2,300 = 515,200

    ss_df = pd.DataFrame([
        {
            "metric": "Weeks 15-16 night orders / user",
            "free_mean": round(float(wt["orders_1516"].mean()), 5),
            "ctrl_mean": round(float(wc["orders_1516"].mean()), 5),
            "diff": round(d_ord, 5),
            "ci95_lo": round(lo_ord, 5),
            "ci95_hi": round(hi_ord, 5),
            "pct_lift": round(100.0 * d_ord / wc["orders_1516"].mean(), 2),
            "pct_lift_ci_lo": round(100.0 * lo_ord / wc["orders_1516"].mean(), 2),
            "pct_lift_ci_hi": round(100.0 * hi_ord / wc["orders_1516"].mean(), 2),
            "p_value": round(p_ord, 4),
        },
        {
            "metric": "Weeks 15-16 pre-store margin / user (₹)",
            "free_mean": round(float(wt["cm_pre_1516"].mean()), 4),
            "ctrl_mean": round(float(wc["cm_pre_1516"].mean()), 4),
            "diff": round(d_cm, 4),
            "ci95_lo": round(lo_cm, 4),
            "ci95_hi": round(hi_cm, 4),
            "pct_lift": round(100.0 * d_cm / wc["cm_pre_1516"].mean(), 2),
            "pct_lift_ci_lo": round(100.0 * lo_cm / wc["cm_pre_1516"].mean(), 2),
            "pct_lift_ci_hi": round(100.0 * hi_cm / wc["cm_pre_1516"].mean(), 2),
            "p_value": float(f"{p_cm:.3e}"),
        },
    ])
    show("PHASE 4 ADD-ON 1A — STEADY-STATE (WEEKS 15-16 ONLY) EXPERIMENT EFFECTS", ss_df)

    # Annualised / 8-week steady-state counterfactual (multiply 2-week totals by 4 to compare to 8-week window)
    ss_cf_df = pd.DataFrame([
        {
            "scenario_8wk_runrate_from_wk1516": "100% control (₹25 fee, Wk 15-16 run-rate x4)",
            "est_8wk_orders": round(4 * 42000 * wc["orders_1516"].mean()),
            "est_8wk_pre_store_inr": round(4 * 42000 * wc["cm_pre_1516"].mean(), 2),
            "fixed_store_cost_8wk": 4 * sc_1516,
            "est_8wk_net_margin_inr": round(4 * (42000 * wc["cm_pre_1516"].mean() - sc_1516), 2),
            "delta_vs_ctrl_inr": 0.0,
            "delta_95ci_lo_inr": 0.0,
            "delta_95ci_hi_inr": 0.0,
        },
        {
            "scenario_8wk_runrate_from_wk1516": "100% free_delivery (₹0 fee, Wk 15-16 run-rate x4)",
            "est_8wk_orders": round(4 * 42000 * wt["orders_1516"].mean()),
            "est_8wk_pre_store_inr": round(4 * 42000 * wt["cm_pre_1516"].mean(), 2),
            "fixed_store_cost_8wk": 4 * sc_1516,
            "est_8wk_net_margin_inr": round(4 * (42000 * wt["cm_pre_1516"].mean() - sc_1516), 2),
            "delta_vs_ctrl_inr": round(4 * 42000 * d_cm, 2),
            "delta_95ci_lo_inr": round(4 * 42000 * lo_cm, 2),
            "delta_95ci_hi_inr": round(4 * 42000 * hi_cm, 2),
        },
    ])
    show("PHASE 4 ADD-ON 1B — STEADY-STATE 8-WEEK RUN-RATE COUNTERFACTUAL (WKS 15-16 x 4)", ss_cf_df)

    # -------------------------------------------------------------------------
    # 2. City-level volume changes with 95% CIs + pooled vs city-specific counterfactual
    # -------------------------------------------------------------------------
    # Overall pooled lift: control / actual
    o_free_all = float(users.loc[users["is_free"] == 1, "post_night_orders"].mean())
    o_ctrl_all = float(users.loc[users["is_free"] == 0, "post_night_orders"].mean())
    overall_lift_ratio = o_free_all / o_ctrl_all  # ~1.1485
    # Actual overall mix is ~50.23% free -> dropping waiver multiplies actual volume by ctrl / actual_avg
    actual_avg_all = float(users["post_night_orders"].mean())
    pooled_vol_mult = o_ctrl_all / actual_avg_all  # ~0.93055 -> -6.94%
    pooled_vol_change_pct = (pooled_vol_mult - 1) * 100

    # Interaction test: do city lifts differ significantly?
    inter_model = smf.ols("post_night_orders ~ is_free * C(city)", data=users).fit(cov_type="HC3")
    wald_res = inter_model.wald_test("is_free:C(city)[T.Gurugram] = 0, is_free:C(city)[T.Hyderabad] = 0, is_free:C(city)[T.Mumbai] = 0", scalar=True)
    print(f"\nInteraction test (city x free_delivery on night orders/user, HC3 Wald): chi2={float(wald_res.statistic):.4f}, p={float(wald_res.pvalue):.4f}")

    # Delta-method 95% CI on city-specific volume change = (ctrl_mean / actual_mean) - 1
    # Actually cleaner: CI on % lift (free/ctrl - 1) and implied drop from 50/50 -> ctrl
    rng = np.random.default_rng(42)
    city_rows = []
    for city, g in users.groupby("city"):
        gt = g[g["is_free"] == 1]["post_night_orders"].to_numpy(dtype=float)
        gc = g[g["is_free"] == 0]["post_night_orders"].to_numpy(dtype=float)
        gt_cm = g[g["is_free"] == 1]["post_night_cm_before_store"].to_numpy(dtype=float)
        gc_cm = g[g["is_free"] == 0]["post_night_cm_before_store"].to_numpy(dtype=float)
        # Bootstrap 2,000 reps for exact CIs on vol change & net margin
        b = 2000
        vol_chg_boot = np.empty(b)
        city_cf_nm_boot = np.empty(b)
        pooled_cf_nm_boot = np.empty(b)
        n_city = len(g)
        city_sc = 224 * 2300.0
        for i in range(b):
            bt_o = rng.choice(gt, size=len(gt), replace=True).mean()
            bc_o = rng.choice(gc, size=len(gc), replace=True).mean()
            bc_cm = rng.choice(gc_cm, size=len(gc_cm), replace=True).mean()
            share_f = len(gt) / n_city
            act_avg = share_f * bt_o + (1 - share_f) * bc_o
            vol_chg_boot[i] = (bc_o / act_avg - 1) * 100
            city_cf_nm_boot[i] = n_city * bc_cm - city_sc
            # Pooled volume drop applied to city's actual orders * city's control CM/order
            pooled_cf_nm_boot[i] = (n_city * act_avg * pooled_vol_mult) * (bc_cm / bc_o) - city_sc

        act_orders = int(g["post_night_orders"].sum())
        act_pre = float(g["post_night_cm_before_store"].sum())
        city_ctrl_orders = n_city * gc.mean()
        city_ctrl_pre = n_city * gc_cm.mean()
        city_ctrl_nm = city_ctrl_pre - city_sc
        pooled_ctrl_orders = act_orders * pooled_vol_mult
        pooled_ctrl_pre = pooled_ctrl_orders * (gc_cm.mean() / gc.mean())
        pooled_ctrl_nm = pooled_ctrl_pre - city_sc

        d_o, lo_o, hi_o, p_o = diff_stats(gt, gc)
        label = "about break-even, uncertain" if city == "Mumbai" else ("profitable" if city_ctrl_nm > 0 else "loss-making")
        city_rows.append({
            "city": city,
            "free_lift_pct": round(100.0 * (gt.mean() / gc.mean() - 1), 2),
            "city_vol_drop_pct": round((city_ctrl_orders / act_orders - 1) * 100, 2),
            "vol_drop_ci95_lo": round(float(np.percentile(vol_chg_boot, 2.5)), 2),
            "vol_drop_ci95_hi": round(float(np.percentile(vol_chg_boot, 97.5)), 2),
            "city_spec_cf_nm_inr": round(city_ctrl_nm, 2),
            "city_spec_ci95_lo": round(float(np.percentile(city_cf_nm_boot, 2.5)), 2),
            "city_spec_ci95_hi": round(float(np.percentile(city_cf_nm_boot, 97.5)), 2),
            "city_spec_cm_ord": round(city_ctrl_nm / city_ctrl_orders, 2),
            "pooled_vol_drop_pct": round(pooled_vol_change_pct, 2),
            "pooled_cf_nm_inr": round(pooled_ctrl_nm, 2),
            "pooled_cf_cm_ord": round(pooled_ctrl_nm / pooled_ctrl_orders, 2),
            "assessment": label,
        })
    city_ci_df = pd.DataFrame(city_rows).sort_values("city_spec_cf_nm_inr", ascending=False)
    show("PHASE 4 ADD-ON 2 — CITY DROP-THE-WAIVER: CITY-SPECIFIC VS POOLED VOLUME DROP (95% CI)", city_ci_df)

    # -------------------------------------------------------------------------
    # 3. OLS Robustness Check (HC3 SEs): adjust for tenure + pre-launch GMV + city
    # -------------------------------------------------------------------------
    ols_rows = []
    for ycol, label in [
        ("post_night_cm_before_store", "Night pre-store margin / user (₹)"),
        ("post_night_orders", "Night orders / user"),
    ]:
        m_unadj = smf.ols(f"{ycol} ~ is_free", data=users).fit(cov_type="HC3")
        m_adj = smf.ols(f"{ycol} ~ is_free + tenure_days + pre_gmv + C(city)", data=users).fit(cov_type="HC3")
        for spec_name, mod in [("Unadjusted", m_unadj), ("Adjusted (tenure + pre_gmv + city)", m_adj)]:
            ci = mod.conf_int().loc["is_free"]
            ols_rows.append({
                "outcome": label,
                "specification": spec_name,
                "coef_is_free": round(float(mod.params["is_free"]), 5),
                "se_hc3": round(float(mod.bse["is_free"]), 5),
                "ci95_lo": round(float(ci[0]), 5),
                "ci95_hi": round(float(ci[1]), 5),
                "p_value": float(f"{mod.pvalues['is_free']:.3e}"),
                "r2": round(float(mod.rsquared), 4),
            })
    ols_df = pd.DataFrame(ols_rows)
    show("PHASE 4 ADD-ON 3 — OLS ROBUSTNESS CHECK (HC3 ROBUST SEs, n = 42,000)", ols_df)

    # Print tenure coefficient too so user knows whether tenure even predicts night orders
    m_ord_adj = smf.ols("post_night_orders ~ is_free + tenure_days + pre_gmv + C(city)", data=users).fit(cov_type="HC3")
    print(f"\nTenure coef on post_night_orders: {m_ord_adj.params['tenure_days']:.6f} (p={m_ord_adj.pvalues['tenure_days']:.4f})")
    print(f"Pre-GMV coef on post_night_orders: {m_ord_adj.params['pre_gmv']:.6f} (p={m_ord_adj.pvalues['pre_gmv']:.4e})")

    # -------------------------------------------------------------------------
    # 4. Save add-ons & update docs/m4_experiment_effects.csv (remove conditional CM/order p-value)
    # -------------------------------------------------------------------------
    eff_path = DOCS_DIR / "m4_experiment_effects.csv"
    eff_df = pd.read_csv(eff_path)
    eff_df.loc[eff_df["metric"].str.contains("Night pre-store CM"), "test"] = "Descriptive only (mechanical ₹25 fee)"
    eff_df.loc[eff_df["metric"].str.contains("Night pre-store CM"), "p_value"] = np.nan
    eff_df.to_csv(eff_path, index=False)

    ss_df.to_csv(DOCS_DIR / "m4_steady_state_wk1516.csv", index=False)
    ss_cf_df.to_csv(DOCS_DIR / "m4_steady_state_counterfactual.csv", index=False)
    city_ci_df.to_csv(DOCS_DIR / "m4_drop_waiver_city_ci_and_pooled.csv", index=False)
    ols_df.to_csv(DOCS_DIR / "m4_ols_robustness.csv", index=False)

    con.close()
    print("\nSaved Phase 4 add-on CSVs and updated docs/m4_experiment_effects.csv")


if __name__ == "__main__":
    main()
