"""
scripts/upgrade_exp_and_bonus.py
Single-source-of-truth upgrades for Step 4 (Experiment) & Step 5 (Bonus):
  - Step 4: Adds SMDs to m4_balance_checks.csv
            Adds raw p-values & Holm-Bonferroni adjusted p-values (4 cities) to m4_drop_waiver_city_ci_and_pooled.csv
            Upgrades m4_weekly_lift.png (CI ribbon + sample sizes + clean styling)
            Keeps app/data/m4_weekly_lift.csv mirrored byte-for-byte
  - Step 5: DiD pre-treatment placebo test (Wks 1-4 vs Wks 5-8) + HC3 SEs + error-bar plot
            Forecast backtest adds RMSE, WAPE, lag-1 naive benchmark, and 80% + 95% PIs
            3rd Bonus: Store Consolidation SLA / Capacity Stress Test (896 store-nights)
                       + post-waiver volume-drop break-even check
Read-only on zippto.duckdb; never modifies clean_orders.
"""

from pathlib import Path
import shutil
import duckdb
import numpy as np
import pandas as pd
from scipy import stats
import statsmodels.api as sm
import statsmodels.formula.api as smf
from statsmodels.stats.multitest import multipletests
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "zippto.duckdb"
DOCS_DIR = ROOT / "docs"
APP_DATA_DIR = ROOT / "app" / "data"


def smd(a: np.ndarray, b: np.ndarray) -> float:
    """Cohen's d / standardized mean difference using pooled SD."""
    denom = np.sqrt((a.var(ddof=1) + b.var(ddof=1)) / 2.0)
    return float((a.mean() - b.mean()) / denom) if denom > 0 else 0.0


def mae_rmse_mape_wape(actual: np.ndarray, pred: np.ndarray) -> tuple[float, float, float, float]:
    err = actual - pred
    mae = float(np.abs(err).mean())
    rmse = float(np.sqrt((err ** 2).mean()))
    mape = float((np.abs(err) / actual).mean() * 100.0)
    wape = float(np.abs(err).sum() / np.abs(actual).sum() * 100.0)
    return mae, rmse, mape, wape


def fit_ols_pi(x_tr, y_tr, x_te, log_target=False):
    y = np.log(y_tr) if log_target else y_tr.astype(float)
    X_tr = sm.add_constant(x_tr.astype(float))
    X_te = sm.add_constant(x_te.astype(float), has_constant="add")
    mod = sm.OLS(y, X_tr).fit()
    p95 = mod.get_prediction(X_te).summary_frame(alpha=0.05)
    p80 = mod.get_prediction(X_te).summary_frame(alpha=0.20)
    fn = np.exp if log_target else (lambda z: z)
    return (
        fn(p95["mean"].to_numpy()),
        fn(p80["obs_ci_lower"].to_numpy()),
        fn(p80["obs_ci_upper"].to_numpy()),
        fn(p95["obs_ci_lower"].to_numpy()),
        fn(p95["obs_ci_upper"].to_numpy()),
    )


def main() -> None:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    users = con.execute("SELECT * FROM user_experiment_table;").df()
    users["is_free"] = (users["experiment_group"] == "free_delivery").astype(int)
    t_df = users[users["is_free"] == 1]
    c_df = users[users["is_free"] == 0]

    # =========================================================================
    # STEP 4A: Balance checks WITH Standardized Mean Differences (SMDs)
    # =========================================================================
    bal = pd.read_csv(DOCS_DIR / "m4_balance_checks.csv")
    col_map = {
        "Pre-launch total orders / user": "pre_orders",
        "Pre-launch day orders / user": "pre_day_orders",
        "Pre-launch GMV / user (₹)": "pre_gmv",
        "Pre-launch pre-store margin / user (₹)": "pre_cm_before_store",
        "Tenure at launch (days since signup)": "tenure_days",
    }
    pre_ord = con.execute("SELECT experiment_group, gmv FROM order_economics WHERE since_launch = false;").df()
    smds = []
    for m in bal["metric"]:
        if m in col_map:
            col = col_map[m]
            smds.append(round(smd(t_df[col].to_numpy(float), c_df[col].to_numpy(float)), 4))
        else:
            smds.append(round(smd(
                pre_ord.loc[pre_ord["experiment_group"] == "free_delivery", "gmv"].to_numpy(float),
                pre_ord.loc[pre_ord["experiment_group"] == "control", "gmv"].to_numpy(float),
            ), 4))
    bal["smd"] = smds
    bal["abs_smd_lt_005"] = bal["smd"].abs() < 0.05
    bal.to_csv(DOCS_DIR / "m4_balance_checks.csv", index=False)
    print("[OK] Updated docs/m4_balance_checks.csv with SMDs (max |SMD| =", round(float(bal["smd"].abs().max()), 4), ")")

    # =========================================================================
    # STEP 4B: Holm-Bonferroni correction across the 4 city treatment tests
    # =========================================================================
    city_ci = pd.read_csv(DOCS_DIR / "m4_drop_waiver_city_ci_and_pooled.csv")
    p_ord_raw, p_cm_raw = [], []
    for city in city_ci["city"]:
        g = users[users["city"] == city]
        m_o = smf.ols("post_night_orders ~ is_free", data=g).fit(cov_type="HC3")
        m_c = smf.ols("post_night_cm_before_store ~ is_free", data=g).fit(cov_type="HC3")
        p_ord_raw.append(float(m_o.pvalues["is_free"]))
        p_cm_raw.append(float(m_c.pvalues["is_free"]))
    _, p_ord_holm, _, _ = multipletests(p_ord_raw, method="holm")
    _, p_cm_holm, _, _ = multipletests(p_cm_raw, method="holm")
    city_ci["p_orders_raw"] = [round(p, 5) for p in p_ord_raw]
    city_ci["p_orders_holm"] = [round(float(p), 5) for p in p_ord_holm]
    city_ci["p_margin_raw"] = [float(f"{p:.3e}") for p in p_cm_raw]
    city_ci["p_margin_holm"] = [float(f"{p:.3e}") for p in p_cm_holm]
    city_ci.to_csv(DOCS_DIR / "m4_drop_waiver_city_ci_and_pooled.csv", index=False)
    print("[OK] Updated docs/m4_drop_waiver_city_ci_and_pooled.csv with raw + Holm-Bonferroni p-values")

    # =========================================================================
    # STEP 4C: Upgraded m4_weekly_lift.png (CI ribbon + sample sizes)
    # =========================================================================
    wk_lift = pd.read_csv(DOCS_DIR / "m4_weekly_lift.csv")
    fig, ax = plt.subplots(figsize=(8.8, 4.6), dpi=150)
    ax.fill_between(
        wk_lift["week"], wk_lift["ci95_lo_pct"], wk_lift["ci95_hi_pct"],
        color="#1f6feb", alpha=0.14, label="95% CI ribbon"
    )
    ax.errorbar(
        wk_lift["week"], wk_lift["pct_lift"],
        yerr=[wk_lift["pct_lift"] - wk_lift["ci95_lo_pct"], wk_lift["ci95_hi_pct"] - wk_lift["pct_lift"]],
        fmt="o-", color="#1f6feb", ecolor="#4b5563", elinewidth=1.2, capsize=3.5, markersize=6.5,
        label="Weekly % lift (n = 21,098 free vs 20,902 control)"
    )
    ax.axhline(14.85, color="#d97706", linestyle="--", linewidth=1.2, label="8-wk pooled lift: +14.85%")
    ax.axhline(0, color="#111827", linestyle=":", linewidth=1.1, label="No effect (0%)")
    for _, r in wk_lift.iterrows():
        ax.annotate(f"{r['pct_lift']:+.1f}%", (r["week"], r["pct_lift"]), textcoords="offset points", xytext=(0, 9), ha="center", fontsize=7.5, color="#1f2937")
    ax.set_xticks(wk_lift["week"])
    ax.set_xlabel("Week (Week 9 = Launch: 28 Sep 2026 | Decay slope: −4.26 pp/wk, p = 0.0022)")
    ax.set_ylabel("% Lift in Night Orders / Assigned User")
    ax.set_title("Free Delivery vs Control: Weekly Lift in Night Orders/User (95% CI)")
    ax.grid(axis="y", alpha=0.25)
    ax.legend(frameon=False, loc="upper right", fontsize=8.5)
    fig.tight_layout()
    fig.savefig(DOCS_DIR / "m4_weekly_lift.png")
    plt.close(fig)
    # Guarantee mirror parity for m4_weekly_lift.csv
    shutil.copy2(DOCS_DIR / "m4_weekly_lift.csv", APP_DATA_DIR / "m4_weekly_lift.csv")
    print("[OK] Regenerated docs/m4_weekly_lift.png with 95% CI ribbon & sample sizes")

    # =========================================================================
    # STEP 5A: Bonus 1 — Pre-treatment Placebo DiD + HC3 SE + error bars plot
    # =========================================================================
    placebo_df = con.execute("""
        WITH night_users AS (
            SELECT DISTINCT customer_id FROM clean_orders WHERE since_launch = true AND is_night = true
        ),
        early AS (
            SELECT customer_id, COUNT(*) AS o FROM clean_orders WHERE week BETWEEN 1 AND 4 AND is_night = false GROUP BY customer_id
        ),
        late AS (
            SELECT customer_id, COUNT(*) AS o FROM clean_orders WHERE week BETWEEN 5 AND 8 AND is_night = false GROUP BY customer_id
        )
        SELECT
            e.customer_id,
            CASE WHEN nu.customer_id IS NOT NULL THEN 1 ELSE 0 END AS is_night_user,
            (COALESCE(late.o, 0) - COALESCE(early.o, 0)) / 4.0 AS placebo_delta_per_wk
        FROM raw_experiment e
        LEFT JOIN night_users nu ON e.customer_id = nu.customer_id
        LEFT JOIN early ON e.customer_id = early.customer_id
        LEFT JOIN late ON e.customer_id = late.customer_id;
    """).df()
    b1_sql = (ROOT / "sql" / "07_bonus_day_habit.sql").read_text(encoding="utf-8")
    b1_stmts = [s.strip() for s in b1_sql.split(";") if s.strip() and not all(l.strip().startswith("--") for l in s.strip().splitlines())]
    panel = con.execute(b1_stmts[0]).df()

    m_did = smf.ols("delta_day_per_wk ~ is_night_user", data=panel).fit(cov_type="HC3")
    m_plc = smf.ols("placebo_delta_per_wk ~ is_night_user", data=placebo_df).fit(cov_type="HC3")
    did_ci = m_did.conf_int().loc["is_night_user"]
    plc_ci = m_plc.conf_int().loc["is_night_user"]

    b1_did_up = pd.DataFrame([
        {
            "test": "Main DiD (Post Wks 9-16 vs Pre Wks 1-8)",
            "estimate_per_cust_wk": round(float(m_did.params["is_night_user"]), 5),
            "se_hc3": round(float(m_did.bse["is_night_user"]), 5),
            "ci95_lo": round(float(did_ci[0]), 5),
            "ci95_hi": round(float(did_ci[1]), 5),
            "p_value": round(float(m_did.pvalues["is_night_user"]), 4),
            "n_night_users": int((panel["is_night_user"] == 1).sum()),
            "n_other_users": int((panel["is_night_user"] == 0).sum()),
        },
        {
            "test": "Placebo DiD (Pre Wks 5-8 vs Pre Wks 1-4)",
            "estimate_per_cust_wk": round(float(m_plc.params["is_night_user"]), 5),
            "se_hc3": round(float(m_plc.bse["is_night_user"]), 5),
            "ci95_lo": round(float(plc_ci[0]), 5),
            "ci95_hi": round(float(plc_ci[1]), 5),
            "p_value": round(float(m_plc.pvalues["is_night_user"]), 4),
            "n_night_users": int((placebo_df["is_night_user"] == 1).sum()),
            "n_other_users": int((placebo_df["is_night_user"] == 0).sum()),
        },
    ])
    b1_did_up.to_csv(DOCS_DIR / "bonus_day_habit_did.csv", index=False)
    print(f"[OK] Updated bonus_day_habit_did.csv | Main p={m_did.pvalues['is_night_user']:.4f} | Placebo p={m_plc.pvalues['is_night_user']:.4f}")

    # Weekly means WITH 95% CIs (user-level SEs) for bonus_day_orders_did.png
    wk_se = con.execute("""
        WITH night_users AS (
            SELECT DISTINCT customer_id FROM clean_orders WHERE since_launch = true AND is_night = true
        ),
        weeks AS (SELECT DISTINCT week FROM clean_orders),
        uw AS (
            SELECT e.customer_id,
                   CASE WHEN nu.customer_id IS NOT NULL THEN 'Night users' ELSE 'Other customers' END AS user_type,
                   w.week
            FROM raw_experiment e
            LEFT JOIN night_users nu ON e.customer_id = nu.customer_id
            CROSS JOIN weeks w
        ),
        ord AS (
            SELECT customer_id, week, COUNT(*) AS d_ord
            FROM clean_orders WHERE is_night = false GROUP BY customer_id, week
        ),
        full_p AS (
            SELECT uw.week, uw.user_type, COALESCE(o.d_ord, 0) AS d_ord
            FROM uw LEFT JOIN ord o ON uw.customer_id = o.customer_id AND uw.week = o.week
        )
        SELECT week, user_type, COUNT(*) AS n, AVG(d_ord) AS mean_d, STDDEV_SAMP(d_ord) / SQRT(COUNT(*)) AS se
        FROM full_p GROUP BY week, user_type ORDER BY week, user_type;
    """).df()
    fig, ax = plt.subplots(figsize=(8.6, 4.4), dpi=150)
    for ut, color in [("Night users", "#d97706"), ("Other customers", "#1f6feb")]:
        sub = wk_se[wk_se["user_type"] == ut]
        ax.errorbar(
            sub["week"], sub["mean_d"], yerr=1.96 * sub["se"],
            fmt="o-", color=color, linewidth=1.8, capsize=3, markersize=5, alpha=0.92,
            label=f"{ut} (n={int(sub['n'].iloc[0]):,}, 95% CI)"
        )
    ax.axvline(8.5, color="#111827", linestyle="--", linewidth=1.2, label="Night launch (Wk 9)")
    ax.set_xticks(range(1, 17))
    ax.set_xlabel("Week (Wks 1–8: Pre-launch | Wks 9–16: Post-launch | Placebo DiD p = " + f"{m_plc.pvalues['is_night_user']:.3f})")
    ax.set_ylabel("Day Orders / Customer-Week (95% CI)")
    ax.set_title("Daytime Ordering: Night Users vs Other Customers (Pre vs Post Launch)")
    ax.grid(axis="y", alpha=0.25)
    ax.legend(frameon=False, fontsize=8.5)
    fig.tight_layout()
    fig.savefig(DOCS_DIR / "bonus_day_orders_did.png")
    plt.close(fig)
    print("[OK] Regenerated docs/bonus_day_orders_did.png with user-level 95% CI bars")

    # =========================================================================
    # STEP 5B: Bonus 2 — Backtest with RMSE, WAPE, Lag-1 Naive + 80%/95% PIs
    # =========================================================================
    wk_hist = con.execute((ROOT / "sql" / "08_bonus_forecast.sql").read_text(encoding="utf-8")).df()
    train = wk_hist[wk_hist["week"] <= 14]
    test = wk_hist[wk_hist["week"] >= 15]
    meta = con.execute("""
        SELECT
            (SELECT COUNT(*) FROM raw_experiment WHERE experiment_group = 'free_delivery') AS n_free,
            (SELECT COUNT(*) FROM raw_experiment WHERE experiment_group = 'control') AS n_ctrl,
            (SELECT SUM(cm_before_store_opt_a) / COUNT(*) FROM order_economics WHERE since_launch AND is_night AND experiment_group = 'free_delivery') AS cm_free,
            (SELECT SUM(cm_before_store_opt_a) / COUNT(*) FROM order_economics WHERE since_launch AND is_night AND experiment_group = 'control') AS cm_ctrl
    """).df().iloc[0]
    scale_free, scale_ctrl = 42000.0 / int(meta["n_free"]), 42000.0 / int(meta["n_ctrl"])
    cm_free, cm_ctrl = float(meta["cm_free"]), float(meta["cm_ctrl"])
    wk_sc = 16 * 7 * 2300.0

    bt_rows, winners = [], {}
    for col, label in [("free_delivery_orders", "free_delivery"), ("control_orders", "control"), ("total_night_orders", "total")]:
        y_tr = train[col].to_numpy(float)
        y_te = test[col].to_numpy(float)
        x_tr = train["week"].to_numpy(float)
        x_te = test["week"].to_numpy(float)

        pred_lag1 = np.repeat(y_tr[-1], len(y_te))
        pred_n3 = np.repeat(y_tr[-3:].mean(), len(y_te))
        pred_lin, *_ = fit_ols_pi(x_tr, y_tr, x_te, log_target=False)
        pred_exp, *_ = fit_ols_pi(x_tr, y_tr, x_te, log_target=True)

        cands = [
            ("Lag-1 naive (Wk 14)", pred_lag1),
            ("Naive (last 3 wks mean)", pred_n3),
            ("Linear trend (OLS)", pred_lin),
            ("Log-linear decay (OLS)", pred_exp),
        ]
        scores = [(nm, pr, *mae_rmse_mape_wape(y_te, pr)) for nm, pr in cands]
        best_nm = min(scores, key=lambda s: s[2])[0]
        winners[col] = best_nm
        for nm, pr, mae, rmse, mape, wape in scores:
            bt_rows.append({
                "series": label,
                "model": nm,
                "pred_wk15": round(float(pr[0]), 1),
                "actual_wk15": int(y_te[0]),
                "pred_wk16": round(float(pr[1]), 1),
                "actual_wk16": int(y_te[1]),
                "mae": round(mae, 1),
                "rmse": round(rmse, 1),
                "mape_pct": round(mape, 2),
                "wape_pct": round(wape, 2),
                "winner": (nm == best_nm),
            })
    bt_df = pd.DataFrame(bt_rows)
    bt_df.to_csv(DOCS_DIR / "bonus_forecast_backtest.csv", index=False)

    # Refit winning models on Wks 9-16 for 80% + 95% PIs
    x_all = wk_hist["week"].to_numpy(float)
    x_fut = np.array([17, 18, 19, 20], float)
    fc_rows, fc_plot = [], {}
    for col, label in [("free_delivery_orders", "free_delivery"), ("control_orders", "control"), ("total_night_orders", "total")]:
        y_all = wk_hist[col].to_numpy(float)
        nm = winners[col]
        if nm in ("Naive (last 3 wks mean)", "Lag-1 naive (Wk 14)"):
            m_val = y_all[-1] if "Lag-1" in nm else y_all[-3:].mean()
            k_den = 1 if "Lag-1" in nm else 3
            mean = np.repeat(m_val, 4)
            sd = float(np.std(y_all, ddof=1))
            df_t = len(y_all) - 1
            t80, t95 = float(stats.t.ppf(0.90, df=df_t)), float(stats.t.ppf(0.975, df=df_t))
            lo80, hi80 = mean - t80 * sd * np.sqrt(1 + 1 / k_den), mean + t80 * sd * np.sqrt(1 + 1 / k_den)
            lo95, hi95 = mean - t95 * sd * np.sqrt(1 + 1 / k_den), mean + t95 * sd * np.sqrt(1 + 1 / k_den)
        elif nm == "Linear trend (OLS)":
            mean, lo80, hi80, lo95, hi95 = fit_ols_pi(x_all, y_all, x_fut, log_target=False)
        else:
            mean, lo80, hi80, lo95, hi95 = fit_ols_pi(x_all, y_all, x_fut, log_target=True)
        fc_plot[label] = (mean, lo80, hi80, lo95, hi95, nm)
        for wk, m, l8, h8, l9, h9 in zip(x_fut, mean, lo80, hi80, lo95, hi95):
            fc_rows.append({
                "series": label, "model": nm, "week": int(wk),
                "forecast_orders": round(float(m)),
                "pi80_lo": round(float(l8)), "pi80_hi": round(float(h8)),
                "pi95_lo": round(float(l9)), "pi95_hi": round(float(h9)),
            })
    fc_df = pd.DataFrame(fc_rows)
    fc_df.to_csv(DOCS_DIR / "bonus_forecast_wk17_20.csv", index=False)

    # Margin forecast with both extrapolated & flattened-volume delta
    m_rows = []
    fm, _, _, fl9, fh9, _ = fc_plot["free_delivery"]
    cm_, _, _, cl9, ch9, _ = fc_plot["control"]
    for i, wk in enumerate(x_fut):
        k_ord, e_ord = fm[i] * scale_free, cm_[i] * scale_ctrl
        k_cm, e_cm = k_ord * cm_free - wk_sc, e_ord * cm_ctrl - wk_sc
        m_rows.append({
            "week": int(wk),
            "keep_waiver_100pct_orders": round(float(k_ord)),
            "keep_waiver_margin_inr": round(float(k_cm), 2),
            "keep_pi95_lo_inr": round(float(fl9[i] * scale_free * cm_free - wk_sc), 2),
            "keep_pi95_hi_inr": round(float(fh9[i] * scale_free * cm_free - wk_sc), 2),
            "end_waiver_100pct_orders": round(float(e_ord)),
            "end_waiver_margin_inr": round(float(e_cm), 2),
            "end_pi95_lo_inr": round(float(cl9[i] * scale_ctrl * cm_ctrl - wk_sc), 2),
            "end_pi95_hi_inr": round(float(ch9[i] * scale_ctrl * cm_ctrl - wk_sc), 2),
            "extrapolated_saving_end_waiver_inr": round(float(e_cm - k_cm), 2),
            "flattened_vol_saving_25x_ctrl_inr": round(float(e_ord * 25.0), 2),
        })
    pd.DataFrame(m_rows).to_csv(DOCS_DIR / "bonus_forecast_margin_wk17_20.csv", index=False)

    fig, ax = plt.subplots(figsize=(8.8, 4.5), dpi=150)
    for col, label, color in [("free_delivery_orders", "free_delivery", "#d97706"), ("control_orders", "control", "#1f6feb")]:
        ax.plot(wk_hist["week"], wk_hist[col], "o-", color=color, linewidth=2, label=f"{label} (actual)")
        m, l8, h8, l9, h9, nm = fc_plot[label]
        ax.plot(np.concatenate([[16], x_fut]), np.concatenate([[wk_hist[col].iloc[-1]], m]), "--o", color=color, linewidth=1.8, label=f"{label} ({nm})")
        ax.fill_between(x_fut, l9, h9, color=color, alpha=0.10, label=f"{label} 95% PI")
        ax.fill_between(x_fut, l8, h8, color=color, alpha=0.22, label=f"{label} 80% PI")
    ax.axvline(16.5, color="#111827", linestyle=":", linewidth=1.2)
    ax.set_xticks(range(9, 21))
    ax.set_xlabel("Week (Week 9 = Launch | Backtest: 2 test weeks, no seasonality)")
    ax.set_ylabel("Weekly Night Orders (50/50 Assigned Group)")
    ax.set_title("Night Demand Forecast (Weeks 17–20) with 80% & 95% Prediction Intervals")
    ax.grid(axis="y", alpha=0.25)
    ax.legend(frameon=False, fontsize=7.5, ncol=2)
    fig.tight_layout()
    fig.savefig(DOCS_DIR / "bonus_forecast_wk17_20.png")
    plt.close(fig)
    print("[OK] Upgraded forecast backtest (RMSE/WAPE/lag-1) & 80%/95% PI chart")

    # =========================================================================
    # STEP 5C: 3rd High-ROI Bonus — Store Consolidation SLA Stress Test
    #          & Post-Waiver Volume-Drop Break-Even
    # =========================================================================
    sn_sla = con.execute("""
        SELECT
            store_id,
            city,
            order_date AS night_date,
            COUNT(*) AS night_orders,
            AVG(delivered_minutes) AS avg_delivered_min,
            100.0 * SUM(CASE WHEN on_time THEN 1 ELSE 0 END) / COUNT(*) AS on_time_pct,
            SUM(cm_before_store_opt_a) AS pre_store_cm
        FROM order_economics
        WHERE since_launch = true AND is_night = true
        GROUP BY store_id, city, order_date;
    """).df()
    bins = [0, 24, 34, 44, 54, 100]
    labels_b = ["10–24 ord/sn", "25–34 ord/sn", "35–44 ord/sn", "45–54 ord/sn", "55+ ord/sn"]
    sn_sla["volume_bin"] = pd.cut(sn_sla["night_orders"], bins=bins, labels=labels_b)
    sla_tbl = sn_sla.groupby("volume_bin", observed=True).agg(
        store_nights=("night_orders", "count"),
        mean_orders=("night_orders", "mean"),
        avg_delivered_min=("avg_delivered_min", "mean"),
        on_time_pct=("on_time_pct", "mean"),
        avg_store_night_profit_inr=("pre_store_cm", lambda s: s.mean() - 2300.0),
    ).reset_index()
    for c in ["mean_orders", "avg_delivered_min", "on_time_pct", "avg_store_night_profit_inr"]:
        sla_tbl[c] = sla_tbl[c].round(2)

    m_sla = smf.ols("avg_delivered_min ~ night_orders", data=sn_sla).fit(cov_type="HC3")
    m_ot = smf.ols("on_time_pct ~ night_orders", data=sn_sla).fit(cov_type="HC3")
    sla_tbl.to_csv(DOCS_DIR / "bonus_consolidation_sla_stress.csv", index=False)

    # Post-waiver volume-drop break-even & exact 95% CIs (pooled Wks 9-16 & steady-state Wks 15-16)
    tot_act_pre = float(users["post_night_cm_before_store"].sum())
    tot_act_ord = int(users["post_night_orders"].sum())
    cm_ctrl_ord = float(c_df["post_night_cm_before_store"].sum() / c_df["post_night_orders"].sum())
    be_orders_drop_waiver = tot_act_pre / cm_ctrl_ord
    max_vol_drop_pct = (be_orders_drop_waiver / tot_act_ord - 1.0) * 100.0

    # Bootstrap 95% CIs for pooled 8-wk & Wks 15-16 implied volume drops
    rng_b = np.random.default_rng(42)
    share_f = len(t_df) / len(users)
    def boot_drop_ci(a_t: np.ndarray, a_c: np.ndarray, n_b: int = 5000):
        pt = (a_c.mean() / (share_f * a_t.mean() + (1 - share_f) * a_c.mean()) - 1) * 100.0
        ds = np.empty(n_b)
        for ii in range(n_b):
            bt = rng_b.choice(a_t, size=len(a_t), replace=True).mean()
            bc = rng_b.choice(a_c, size=len(a_c), replace=True).mean()
            ds[ii] = (bc / (share_f * bt + (1 - share_f) * bc) - 1) * 100.0
        lo_, hi_ = np.percentile(ds, [2.5, 97.5])
        return round(float(pt), 2), round(float(lo_), 2), round(float(hi_), 2)

    pool_pt, pool_lo, pool_hi = boot_drop_ci(t_df["post_night_orders"].to_numpy(float), c_df["post_night_orders"].to_numpy(float))
    w1516 = con.execute("""
        WITH w AS (SELECT customer_id, COUNT(*) AS o FROM order_economics WHERE since_launch AND is_night AND week IN (15,16) GROUP BY customer_id)
        SELECT e.experiment_group, COALESCE(w.o,0) AS o FROM raw_experiment e LEFT JOIN w ON e.customer_id = w.customer_id;
    """).df()
    ss_pt, ss_lo, ss_hi = boot_drop_ci(
        w1516.loc[w1516["experiment_group"] == "free_delivery", "o"].to_numpy(float),
        w1516.loc[w1516["experiment_group"] == "control", "o"].to_numpy(float),
    )

    pd.DataFrame([{
        "actual_pre_store_margin_inr": round(tot_act_pre, 2),
        "actual_night_orders": tot_act_ord,
        "control_cm_per_order_inr": round(cm_ctrl_ord, 2),
        "breakeven_orders_at_25_fee": round(be_orders_drop_waiver, 1),
        "max_tolerable_vol_drop_pct": round(max_vol_drop_pct, 2),
        "pooled_8wk_vol_drop_pct": pool_pt,
        "pooled_8wk_ci95_lo": pool_lo,
        "pooled_8wk_ci95_hi": pool_hi,
        "wk1516_vol_drop_pct": ss_pt,
        "wk1516_ci95_lo": ss_lo,
        "wk1516_ci95_hi": ss_hi,
        "sla_slope_min_per_extra_order": round(float(m_sla.params["night_orders"]), 5),
        "sla_slope_p_value": round(float(m_sla.pvalues["night_orders"]), 4),
        "ontime_slope_pp_per_extra_order": round(float(m_ot.params["night_orders"]), 4),
        "ontime_slope_p_value": round(float(m_ot.pvalues["night_orders"]), 4),
    }]).to_csv(DOCS_DIR / "bonus_waiver_breakeven_and_sla.csv", index=False)

    # 5-fold expanding-window 1-step-ahead check (predict Wks 12..16, min 3 train wks)
    exp_rows = []
    for col, label in [("free_delivery_orders", "free_delivery"), ("control_orders", "control"), ("total_night_orders", "total")]:
        y_s = wk_hist[col].to_numpy(float)
        x_s = wk_hist["week"].to_numpy(float)
        errs = {"Lag-1 naive": [], "Last-3 mean": [], "Linear OLS": [], "Log-linear OLS": []}
        for k in range(3, len(y_s)):
            ytr, xtr, yte, xte = y_s[:k], x_s[:k], y_s[k], x_s[k]
            errs["Lag-1 naive"].append(abs(yte - ytr[-1]))
            errs["Last-3 mean"].append(abs(yte - ytr[-3:].mean()))
            Xtr = sm.add_constant(xtr)
            Xte = np.array([[1.0, xte]])
            errs["Linear OLS"].append(abs(yte - sm.OLS(ytr, Xtr).fit().predict(Xte)[0]))
            errs["Log-linear OLS"].append(abs(yte - np.exp(sm.OLS(np.log(ytr), Xtr).fit().predict(Xte)[0])))
        for mname, elist in errs.items():
            exp_rows.append({"series": label, "model": mname, "folds": len(elist), "mae_expanding": round(float(np.mean(elist)), 1)})
    pd.DataFrame(exp_rows).to_csv(DOCS_DIR / "bonus_forecast_expanding_backtest.csv", index=False)

    # Plot SLA & Profit by store-night volume bin
    fig, ax1 = plt.subplots(figsize=(8.4, 4.2), dpi=150)
    x = np.arange(len(sla_tbl))
    bars = ax1.bar(x, sla_tbl["avg_store_night_profit_inr"], color=["#dc2626" if v < 0 else "#16a34a" for v in sla_tbl["avg_store_night_profit_inr"]], alpha=0.82, width=0.58, label="Avg Store-Night Profit (₹)")
    ax1.axhline(0, color="#111827", linestyle=":", linewidth=1.0)
    ax1.set_xticks(x)
    ax1.set_xticklabels([f"{r['volume_bin']}\n(n={int(r['store_nights'])})" for _, r in sla_tbl.iterrows()], fontsize=8.5)
    ax1.set_ylabel("Avg Store-Night Profit (₹, Actual)")
    ax2 = ax1.twinx()
    ax2.plot(x, sla_tbl["on_time_pct"], "o-", color="#1f6feb", linewidth=2, markersize=6, label="On-time % (≤15 min)")
    ax2.set_ylabel("On-Time % (Night)", color="#1f6feb")
    ax2.set_ylim(70, 90)
    ax1.set_title("Store-Night Volume vs Actual Profit & SLA (4→2 Consolidation Stress Test)")
    fig.tight_layout()
    fig.savefig(DOCS_DIR / "bonus_consolidation_sla_stress.png")
    plt.close(fig)

    print(f"[OK] 3rd Bonus SLA Stress Test saved | SLA slope={m_sla.params['night_orders']:+.5f} min/ord (p={m_sla.pvalues['night_orders']:.4f}) | Max tolerable vol drop={max_vol_drop_pct:.2f}%")
    print(sla_tbl.to_string(index=False))
    con.close()


if __name__ == "__main__":
    main()
