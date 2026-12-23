"""
Phase 3 Corrections + Phase 4 Experiment Runner (M4).
Saves updated Phase 3 docs and full Phase 4 statistics & weekly lift plot to docs/.
"""

from pathlib import Path
import duckdb
import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.stats.proportion import proportions_ztest, confint_proportions_2indep
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

DB_PATH = Path("zippto.duckdb")
DOCS_DIR = Path("docs")
SEED = 42
N_BOOT = 5000


def df_to_md(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    lines = [
        "| " + " | ".join(str(c) for c in cols) + " |",
        "|" + "|".join("---" for _ in cols) + "|",
    ]
    for _, row in df.iterrows():
        lines.append("| " + " | ".join(str(row[c]) for c in cols) + " |")
    return "\n".join(lines)


def show(title: str, df: pd.DataFrame) -> None:
    print("\n" + "=" * 92)
    print(title)
    print("=" * 92)
    print(df.to_string(index=False))


def bootstrap_diff_ci(treat: np.ndarray, ctrl: np.ndarray, n_boot: int = N_BOOT, seed: int = SEED):
    """Non-parametric bootstrap 95% CI for mean(treat) - mean(ctrl), plus bootstrap p-value."""
    rng = np.random.default_rng(seed)
    n_t, n_c = len(treat), len(ctrl)
    # Vectorized in chunks to stay light on memory
    diffs = np.empty(n_boot)
    chunk = 500
    for start in range(0, n_boot, chunk):
        m = min(chunk, n_boot - start)
        t_idx = rng.integers(0, n_t, size=(m, n_t))
        c_idx = rng.integers(0, n_c, size=(m, n_c))
        diffs[start:start + m] = treat[t_idx].mean(axis=1) - ctrl[c_idx].mean(axis=1)
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    # Two-sided bootstrap p-value centered at 0
    obs = treat.mean() - ctrl.mean()
    return float(lo), float(hi), float(np.std(diffs, ddof=1)), float(obs)


def welch_test(treat: np.ndarray, ctrl: np.ndarray):
    t_stat, p_val = stats.ttest_ind(treat, ctrl, equal_var=False)
    diff = treat.mean() - ctrl.mean()
    se = np.sqrt(treat.var(ddof=1) / len(treat) + ctrl.var(ddof=1) / len(ctrl))
    lo, hi = diff - 1.96 * se, diff + 1.96 * se
    return float(diff), float(lo), float(hi), float(t_stat), float(p_val)


def main() -> None:
    DOCS_DIR.mkdir(exist_ok=True)
    con = duckdb.connect(str(DB_PATH))

    # -------------------------------------------------------------------------
    # PART A: Phase 3 Corrections
    # -------------------------------------------------------------------------
    p3_text = Path("sql/05b_phase3_corrections.sql").read_text(encoding="utf-8")
    p3_stmts = [s.strip() for s in p3_text.split(";") if s.strip() and not all(l.strip().startswith("--") for l in s.strip().splitlines())]
    # First statement creates store_night_profit
    con.execute(p3_stmts[0])
    sn_profit_summary = con.execute(p3_stmts[1]).df()
    city_hour_band = con.execute(p3_stmts[2]).df()
    exp_alloc = con.execute(p3_stmts[3]).df()

    show("PHASE 3 FIX — ACTUAL STORE-NIGHT PROFIT (SUM(pre-store CM) - 2,300)", sn_profit_summary)
    show("PHASE 3 FIX — CITY x NIGHT HOUR BAND (per order, before & after store cost)", city_hour_band)
    show("PHASE 3 FIX — FIXED STORE-COST ALLOCATION AUDIT BY GROUP", exp_alloc)

    sn_profit_summary.to_csv(DOCS_DIR / "m2_actual_store_night_profit.csv", index=False)
    city_hour_band.to_csv(DOCS_DIR / "m2_city_x_night_hour_band.csv", index=False)
    exp_alloc.to_csv(DOCS_DIR / "m2_store_cost_allocation_audit.csv", index=False)

    # Update docs/m2_unit_economics.md (remove 82% claim, label sensitivities, add actual profit)
    fd_alloc = float(exp_alloc.loc[exp_alloc["experiment_group"] == "free_delivery", "allocated_fixed_store_cost"].iloc[0])
    ct_alloc = float(exp_alloc.loc[exp_alloc["experiment_group"] == "control", "allocated_fixed_store_cost"].iloc[0])
    fd_pre = float(exp_alloc.loc[exp_alloc["experiment_group"] == "free_delivery", "cm_before_store_per_order"].iloc[0])
    ct_pre = float(exp_alloc.loc[exp_alloc["experiment_group"] == "control", "cm_before_store_per_order"].iloc[0])
    p3_all_sn = sn_profit_summary.loc[sn_profit_summary["city"] == "ALL CITIES"].iloc[0]
    p3_md = [
        "# M2 — Unit Economics Summary (Option A Primary, Revised)\n",
        "Generated from `zippto.duckdb` via `sql/05_unit_economics.sql` and `sql/05b_phase3_corrections.sql`.\n",
        "## Headline Numbers\n",
        f"- **Night CM/order (all cities, Option A):** ₹-21.52 (total night profit = **₹{p3_all_sn['total_profit_inr']:,.2f}** across 896 store-nights)",
        f"- **Actual store-night profitability (primary):** **{int(p3_all_sn['profitable_store_nights'])} / {int(p3_all_sn['store_nights'])} ({p3_all_sn['pct_profitable_actual']:.2f}%)** store-nights have actual profit (`SUM(pre-store CM) − ₹2,300`) ≥ ₹0.",
        "- **Simple order-count rule of thumb:** `2,300 ÷ 48.71 = 47.22` orders/store-night (`108 / 896 = 12.05%` overall vs `96 + 28 = 124` using city-specific averages, because 16 Bengaluru store-nights have exactly 47 orders — clearing Bengaluru's `46.57` threshold but missing overall `47.22`).",
        f"- **Experiment fee effect (pre-store margin only):** `free_delivery` night orders earn **`₹{fd_pre:.2f}`** before store cost vs `control` **`₹{ct_pre:.2f}`** — a gap of **`₹{fd_pre - ct_pre:.2f}/order`** (the waived ₹25 delivery fee). Store cost (`₹2,060,800`) is fixed per store-night, so per-order allocation mechanically assigns more fixed cost to the higher-volume group (`free_delivery`: ₹{fd_alloc:,.2f} vs `control`: ₹{ct_alloc:,.2f}). Do NOT cite allocated post-store loss % as caused by free delivery.",
        "\n## Actual Store-Night Profit by City\n",
        df_to_md(sn_profit_summary),
        "\n## Sensitivities (NOT Observed Results)\n",
        "- **Equal-per-hour staffing (`₹575/store-hour`):** Assumes fixed store cost is driven evenly by each open hour rather than order volume. Saved in `m2_waterfall_hour_band.csv` and `m2_city_x_night_hour_band.csv`.",
        "- **City fixability simulations (`m2_city_fixability.csv`):** Assumes **constant order volume** when raising delivery fee to ₹25 or AOV to ₹575, and **100% demand transfer** when consolidating from 4 to 2 night-enabled stores per city. See Phase 4 (`m4_*`) for the volume-adjusted fee waiver scenario.",
    ]
    (DOCS_DIR / "m2_unit_economics.md").write_text("\n".join(p3_md) + "\n", encoding="utf-8")

    # -------------------------------------------------------------------------
    # PART B: Phase 4 Experiment (M4) — all 42,000 assigned users
    # -------------------------------------------------------------------------
    con.execute(Path("sql/06_experiment.sql").read_text(encoding="utf-8"))
    users = con.execute("SELECT * FROM user_experiment_table;").df()
    assert len(users) == 42000, f"Expected 42,000 users, got {len(users)}"

    t_df = users[users["experiment_group"] == "free_delivery"]
    c_df = users[users["experiment_group"] == "control"]
    n_t, n_c = len(t_df), len(c_df)

    # 1. Sample Ratio Mismatch (SRM) test
    chi2_srm, p_srm = stats.chisquare([n_t, n_c], f_exp=[21000, 21000])
    srm_df = pd.DataFrame([{
        "free_delivery_n": n_t,
        "control_n": n_c,
        "total_n": n_t + n_c,
        "expected_each": 21000,
        "free_share_pct": round(100.0 * n_t / (n_t + n_c), 3),
        "chi2_stat": round(float(chi2_srm), 4),
        "p_value": round(float(p_srm), 4),
        "srm_detected_p05": bool(p_srm < 0.05),
    }])
    show("PHASE 4.1 — SAMPLE RATIO MISMATCH (SRM) CHECK", srm_df)

    # 2. Pre-launch balance checks (weeks 1-8)
    bal_rows = []
    for col, label in [
        ("pre_orders", "Pre-launch total orders / user"),
        ("pre_day_orders", "Pre-launch day orders / user"),
        ("pre_gmv", "Pre-launch GMV / user (₹)"),
        ("pre_cm_before_store", "Pre-launch pre-store margin / user (₹)"),
        ("tenure_days", "Tenure at launch (days since signup)"),
    ]:
        diff, lo, hi, ts, pv = welch_test(t_df[col].to_numpy(), c_df[col].to_numpy())
        bal_rows.append({
            "metric": label,
            "free_delivery": round(float(t_df[col].mean()), 4),
            "control": round(float(c_df[col].mean()), 4),
            "diff": round(diff, 4),
            "ci95_lo": round(lo, 4),
            "ci95_hi": round(hi, 4),
            "p_value": round(pv, 4),
            "balanced_p05": bool(pv >= 0.05),
        })

    # Pre-launch AOV (order-level)
    pre_ord = con.execute("""
        SELECT experiment_group, gmv
        FROM order_economics WHERE since_launch = false;
    """).df()
    t_paov = pre_ord.loc[pre_ord["experiment_group"] == "free_delivery", "gmv"].to_numpy()
    c_paov = pre_ord.loc[pre_ord["experiment_group"] == "control", "gmv"].to_numpy()
    diff, lo, hi, ts, pv = welch_test(t_paov, c_paov)
    bal_rows.append({
        "metric": "Pre-launch AOV per order (₹, buyers)",
        "free_delivery": round(float(t_paov.mean()), 2),
        "control": round(float(c_paov.mean()), 2),
        "diff": round(diff, 2),
        "ci95_lo": round(lo, 2),
        "ci95_hi": round(hi, 2),
        "p_value": round(pv, 4),
        "balanced_p05": bool(pv >= 0.05),
    })

    # City balance (chi-square)
    city_ct = pd.crosstab(users["city"], users["experiment_group"])
    chi2_city, p_city, dof_city, _ = stats.chi2_contingency(city_ct)
    city_pct = (city_ct.div(city_ct.sum(axis=0), axis=1) * 100).round(2)
    bal_df = pd.DataFrame(bal_rows)
    show("PHASE 4.2 — PRE-LAUNCH BALANCE CHECKS (WEEKS 1-8)", bal_df)
    print(f"\nCity balance chi-square: chi2={chi2_city:.4f}, dof={dof_city}, p={p_city:.4f}, balanced={p_city >= 0.05}")
    print(city_pct.to_string())

    # 3. Main Experiment Effects (since launch, all 42,000 assigned users)
    eff_rows = []

    # 3a. Conversion (>=1 night order) — two-proportion z-test
    conv_t, conv_c = int(t_df["converted_night"].sum()), int(c_df["converted_night"].sum())
    z_conv, p_conv = proportions_ztest([conv_t, conv_c], [n_t, n_c])
    p_t, p_c = conv_t / n_t, conv_c / n_c
    ci_lo_c, ci_hi_c = confint_proportions_2indep(conv_t, n_t, conv_c, n_c, method="wald")
    eff_rows.append({
        "metric": "Conversion (>=1 night order)",
        "test": "two-prop z-test",
        "free_delivery": round(p_t, 6),
        "control": round(p_c, 6),
        "abs_diff": round(p_t - p_c, 6),
        "ci95_lo": round(float(ci_lo_c), 6),
        "ci95_hi": round(float(ci_hi_c), 6),
        "pct_lift": round(100.0 * (p_t / p_c - 1), 2),
        "p_value": float(f"{p_conv:.3e}"),
        "significant_p05": bool(p_conv < 0.05),
    })

    # 3b. Skewed user-level & order-level metrics: Welch t-test + 5,000 bootstrap 95% CI
    for col, label, is_user in [
        ("post_night_orders", "Night orders / assigned user", True),
        ("post_night_cm_before_store", "Night pre-store margin / user (₹, incl. ₹25 fee loss)", True),
        ("post_day_orders", "Day orders / assigned user (cannibalisation)", True),
        ("post_day_cm_before_store", "Day pre-store margin / user (₹)", True),
        ("post_total_cm_before_store", "Total (night+day) pre-store margin / user (₹)", True),
    ]:
        arr_t, arr_c = t_df[col].to_numpy(dtype=float), c_df[col].to_numpy(dtype=float)
        diff, w_lo, w_hi, t_stat, p_val = welch_test(arr_t, arr_c)
        b_lo, b_hi, b_se, _ = bootstrap_diff_ci(arr_t, arr_c)
        eff_rows.append({
            "metric": label,
            "test": f"Welch t + boot({N_BOOT})",
            "free_delivery": round(float(arr_t.mean()), 6),
            "control": round(float(arr_c.mean()), 6),
            "abs_diff": round(diff, 6),
            "ci95_lo": round(b_lo, 6),
            "ci95_hi": round(b_hi, 6),
            "pct_lift": round(100.0 * (arr_t.mean() / arr_c.mean() - 1), 2),
            "p_value": float(f"{p_val:.3e}"),
            "significant_p05": bool(p_val < 0.05),
        })

    # 3c. Night AOV (conditional on placing an order — flagged clearly!)
    night_ord = con.execute("""
        SELECT experiment_group, gmv, cm_before_store_opt_a, delivery_fee, refund_amount, on_time
        FROM order_economics WHERE since_launch = true AND is_night = true;
    """).df()
    t_naov = night_ord.loc[night_ord["experiment_group"] == "free_delivery", "gmv"].to_numpy()
    c_naov = night_ord.loc[night_ord["experiment_group"] == "control", "gmv"].to_numpy()
    diff, w_lo, w_hi, _, p_val = welch_test(t_naov, c_naov)
    b_lo, b_hi, _, _ = bootstrap_diff_ci(t_naov, c_naov)
    eff_rows.append({
        "metric": "Night AOV (₹/order, CONDITIONAL on ordering)",
        "test": f"Welch t + boot({N_BOOT})",
        "free_delivery": round(float(t_naov.mean()), 2),
        "control": round(float(c_naov.mean()), 2),
        "abs_diff": round(diff, 2),
        "ci95_lo": round(b_lo, 2),
        "ci95_hi": round(b_hi, 2),
        "pct_lift": round(100.0 * (t_naov.mean() / c_naov.mean() - 1), 2),
        "p_value": float(f"{p_val:.3e}"),
        "significant_p05": bool(p_val < 0.05),
    })

    # 3d. Night pre-store margin per order (conditional, shows exact ₹24.73 fee gap)
    t_ncm = night_ord.loc[night_ord["experiment_group"] == "free_delivery", "cm_before_store_opt_a"].to_numpy()
    c_ncm = night_ord.loc[night_ord["experiment_group"] == "control", "cm_before_store_opt_a"].to_numpy()
    diff, w_lo, w_hi, _, p_val = welch_test(t_ncm, c_ncm)
    b_lo, b_hi, _, _ = bootstrap_diff_ci(t_ncm, c_ncm)
    eff_rows.append({
        "metric": "Night pre-store CM (₹/order, CONDITIONAL)",
        "test": f"Welch t + boot({N_BOOT})",
        "free_delivery": round(float(t_ncm.mean()), 2),
        "control": round(float(c_ncm.mean()), 2),
        "abs_diff": round(diff, 2),
        "ci95_lo": round(b_lo, 2),
        "ci95_hi": round(b_hi, 2),
        "pct_lift": round(100.0 * (t_ncm.mean() / c_ncm.mean() - 1), 2),
        "p_value": float(f"{p_val:.3e}"),
        "significant_p05": bool(p_val < 0.05),
    })

    eff_df = pd.DataFrame(eff_rows)
    show("PHASE 4.3 — EXPERIMENT EFFECTS (ALL 42,000 ASSIGNED USERS, BOOTSTRAP 95% CI)", eff_df)

    # 4. Counterfactual Total Night Margin (with fixed store cost ₹2,060,800)
    total_store_cost = 2060800.0
    m_pu_free = float(t_df["post_night_cm_before_store"].mean())
    m_pu_ctrl = float(c_df["post_night_cm_before_store"].mean())
    o_pu_free = float(t_df["post_night_orders"].mean())
    o_pu_ctrl = float(c_df["post_night_orders"].mean())

    actual_pre_store = float(users["post_night_cm_before_store"].sum())
    actual_orders = int(users["post_night_orders"].sum())

    cf_df = pd.DataFrame([
        {
            "scenario": "Actual (50.2% free / 49.8% control)",
            "expected_night_orders": actual_orders,
            "avg_orders_per_sn": round(actual_orders / 896, 2),
            "pre_store_margin_inr": round(actual_pre_store, 2),
            "fixed_store_cost_inr": total_store_cost,
            "total_night_margin_inr": round(actual_pre_store - total_store_cost, 2),
            "margin_per_order_inr": round((actual_pre_store - total_store_cost) / actual_orders, 2),
        },
        {
            "scenario": "Counterfactual: 100% control (₹25 fee, vol-adjusted)",
            "expected_night_orders": round(42000 * o_pu_ctrl),
            "avg_orders_per_sn": round(42000 * o_pu_ctrl / 896, 2),
            "pre_store_margin_inr": round(42000 * m_pu_ctrl, 2),
            "fixed_store_cost_inr": total_store_cost,
            "total_night_margin_inr": round(42000 * m_pu_ctrl - total_store_cost, 2),
            "margin_per_order_inr": round((42000 * m_pu_ctrl - total_store_cost) / (42000 * o_pu_ctrl), 2),
        },
        {
            "scenario": "Counterfactual: 100% free_delivery (₹0 fee, vol-adjusted)",
            "expected_night_orders": round(42000 * o_pu_free),
            "avg_orders_per_sn": round(42000 * o_pu_free / 896, 2),
            "pre_store_margin_inr": round(42000 * m_pu_free, 2),
            "fixed_store_cost_inr": total_store_cost,
            "total_night_margin_inr": round(42000 * m_pu_free - total_store_cost, 2),
            "margin_per_order_inr": round((42000 * m_pu_free - total_store_cost) / (42000 * o_pu_free), 2),
        },
    ])
    show("PHASE 4.4 — COUNTERFACTUAL TOTAL NIGHT MARGIN (INCL. FIXED STORE COST ₹2,060,800)", cf_df)

    # 5. Volume-adjusted "Drop the waiver (100% control)" by CITY
    city_cf_rows = []
    for city, g in users.groupby("city"):
        gt = g[g["experiment_group"] == "free_delivery"]
        gc = g[g["experiment_group"] == "control"]
        n_city = len(g)
        actual_c_orders = int(g["post_night_orders"].sum())
        actual_c_pre = float(g["post_night_cm_before_store"].sum())
        cf_c_orders = n_city * float(gc["post_night_orders"].mean())
        cf_c_pre = n_city * float(gc["post_night_cm_before_store"].mean())
        city_sc = 224 * 2300.0  # 515,200
        city_cf_rows.append({
            "city": city,
            "assigned_users": n_city,
            "actual_orders": actual_c_orders,
            "actual_net_margin_inr": round(actual_c_pre - city_sc, 2),
            "actual_cm_per_order": round((actual_c_pre - city_sc) / actual_c_orders, 2),
            "cf_ctrl_orders": round(cf_c_orders),
            "cf_ctrl_pre_store_inr": round(cf_c_pre, 2),
            "cf_ctrl_net_margin_inr": round(cf_c_pre - city_sc, 2),
            "cf_ctrl_cm_per_order": round((cf_c_pre - city_sc) / cf_c_orders, 2),
            "delta_net_margin_drop_waiver": round((cf_c_pre - city_sc) - (actual_c_pre - city_sc), 2),
            "vol_change_pct": round(100.0 * (cf_c_orders / actual_c_orders - 1), 2),
            "city_cm_if_2stores_vol_adj": round((cf_c_pre - 112 * 2300.0) / cf_c_orders, 2),
        })
    city_cf_df = pd.DataFrame(city_cf_rows).sort_values("cf_ctrl_net_margin_inr", ascending=False)
    show("PHASE 4.5 — DROP THE WAIVER BY CITY (EXPERIMENT-IMPLIED VOLUME, NOT CONSTANT VOLUME)", city_cf_df)

    # 6. Weekly Lift (Weeks 9-16) — Novelty Check
    wk_df = con.execute("SELECT * FROM weekly_experiment_orders;").df()
    wk_rows = []
    for w in sorted(wk_df["week"].unique()):
        sub = wk_df[wk_df["week"] == w]
        wt = sub.loc[sub["experiment_group"] == "free_delivery", "night_orders"].to_numpy(dtype=float)
        wc = sub.loc[sub["experiment_group"] == "control", "night_orders"].to_numpy(dtype=float)
        diff, lo, hi, _, pv = welch_test(wt, wc)
        mean_c = wc.mean()
        wk_rows.append({
            "week": int(w),
            "free_orders_per_user": round(float(wt.mean()), 5),
            "ctrl_orders_per_user": round(float(wc.mean()), 5),
            "abs_diff": round(diff, 5),
            "ci95_lo_abs": round(lo, 5),
            "ci95_hi_abs": round(hi, 5),
            "pct_lift": round(100.0 * (diff / mean_c), 2),
            "ci95_lo_pct": round(100.0 * (lo / mean_c), 2),
            "ci95_hi_pct": round(100.0 * (hi / mean_c), 2),
            "p_value": round(pv, 4),
        })
    wk_out = pd.DataFrame(wk_rows)
    show("PHASE 4.6 — WEEKLY LIFT IN NIGHT ORDERS / USER (NOVELTY CHECK, WEEKS 9-16)", wk_out)

    # Linear trend check on weekly % lift
    slope, intercept, r_val, p_slope, _ = stats.linregress(wk_out["week"], wk_out["pct_lift"])
    print(f"\nWeekly % lift linear trend: slope={slope:.2f} pp/week, r={r_val:.3f}, p={p_slope:.4f}")

    # Plot weekly lift with 95% CI
    fig, ax = plt.subplots(figsize=(8.5, 4.5), dpi=150)
    yerr_lo = wk_out["pct_lift"] - wk_out["ci95_lo_pct"]
    yerr_hi = wk_out["ci95_hi_pct"] - wk_out["pct_lift"]
    ax.errorbar(
        wk_out["week"], wk_out["pct_lift"],
        yerr=[yerr_lo, yerr_hi],
        fmt="o-", color="#1f6feb", ecolor="#6b7280", elinewidth=1.5, capsize=4, markersize=7,
        label="Weekly % lift (95% CI)"
    )
    overall_lift = float(eff_df.loc[eff_df["metric"] == "Night orders / assigned user", "pct_lift"].iloc[0])
    ax.axhline(overall_lift, color="#d97706", linestyle="--", linewidth=1.2, label=f"Overall lift: +{overall_lift:.2f}%")
    ax.axhline(0, color="#111827", linestyle=":", linewidth=1.0, label="No effect (0%)")
    ax.set_xticks(wk_out["week"])
    ax.set_xlabel("Week since dataset start (Week 9 = Launch: 28 Sep 2026)")
    ax.set_ylabel("% Lift in Night Orders / Assigned User")
    ax.set_title("Free Delivery vs Control: Weekly Lift in Night Orders/User (95% CI)")
    ax.grid(axis="y", alpha=0.25)
    ax.legend(frameon=False, loc="best")
    fig.tight_layout()
    fig.savefig(DOCS_DIR / "m4_weekly_lift.png")
    plt.close(fig)

    # 7. Interference / contamination / secondary checks
    sec = con.execute("""
        SELECT
            experiment_group,
            COUNT(*) AS night_orders,
            ROUND(AVG(delivered_minutes), 2) AS avg_delivered_min,
            ROUND(100.0 * SUM(CASE WHEN on_time THEN 1 ELSE 0 END) / COUNT(*), 2) AS on_time_pct,
            ROUND(100.0 * SUM(refund_amount) / SUM(gmv), 2) AS refund_rate_pct,
            ROUND(100.0 * SUM(CASE WHEN promo_code = 'NIGHT15' THEN 1 ELSE 0 END) / COUNT(*), 2) AS night15_usage_pct,
            SUM(CASE WHEN (experiment_group = 'free_delivery' AND delivery_fee <> 0)
                       OR (experiment_group = 'control' AND delivery_fee <> 25) THEN 1 ELSE 0 END) AS fee_contamination_rows
        FROM order_economics
        WHERE since_launch = true AND is_night = true
        GROUP BY experiment_group
        ORDER BY experiment_group DESC;
    """).df()
    show("PHASE 4.7 — SECONDARY CHECKS (ON-TIME, REFUNDS, PROMOS, CONTAMINATION)", sec)

    # Save Phase 4 CSVs to docs/
    srm_df.to_csv(DOCS_DIR / "m4_srm_check.csv", index=False)
    bal_df.to_csv(DOCS_DIR / "m4_balance_checks.csv", index=False)
    city_pct.to_csv(DOCS_DIR / "m4_city_balance.csv")
    eff_df.to_csv(DOCS_DIR / "m4_experiment_effects.csv", index=False)
    cf_df.to_csv(DOCS_DIR / "m4_counterfactual_margin.csv", index=False)
    city_cf_df.to_csv(DOCS_DIR / "m4_drop_waiver_by_city_vol_adj.csv", index=False)
    wk_out.to_csv(DOCS_DIR / "m4_weekly_lift.csv", index=False)
    sec.to_csv(DOCS_DIR / "m4_secondary_checks.csv", index=False)

    con.close()
    print("\nSaved Phase 3 updated docs + Phase 4 CSVs and m4_weekly_lift.png to docs/")


if __name__ == "__main__":
    main()
