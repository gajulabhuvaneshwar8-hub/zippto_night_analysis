"""
Bonus Analysis Runner (read-only on clean_orders/order_economics):
1. Do night users order more during the day too? (DiD + parallel-trends check + RCT anchor)
2. 4-week night demand forecast (Weeks 17-20) with backtest (train Wks 9-14, test Wks 15-16),
   prediction intervals, and weekly margin for Keep Waiver vs End Waiver.
Saves tables & charts to docs/. Does NOT modify clean_orders or zippto.duckdb.
"""

from pathlib import Path
import duckdb
import numpy as np
import pandas as pd
from scipy import stats
import statsmodels.api as sm
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

DB_PATH = Path("zippto.duckdb")
DOCS_DIR = Path("docs")


def show(title: str, df: pd.DataFrame) -> None:
    print("\n" + "=" * 92)
    print(title)
    print("=" * 92)
    print(df.to_string(index=False))


def fit_ols_predict(train_x, train_y, test_x, log_target=False):
    """Fit simple OLS (optionally on log(y)) and return mean forecast + 95% prediction interval."""
    y = np.log(train_y) if log_target else train_y.astype(float)
    X_tr = sm.add_constant(train_x.astype(float))
    X_te = sm.add_constant(test_x.astype(float), has_constant="add")
    model = sm.OLS(y, X_tr).fit()
    pred = model.get_prediction(X_te).summary_frame(alpha=0.05)
    if log_target:
        mean = np.exp(pred["mean"].to_numpy())
        lo = np.exp(pred["obs_ci_lower"].to_numpy())
        hi = np.exp(pred["obs_ci_upper"].to_numpy())
    else:
        mean = pred["mean"].to_numpy()
        lo = pred["obs_ci_lower"].to_numpy()
        hi = pred["obs_ci_upper"].to_numpy()
    return mean, lo, hi, model


def mae_mape(actual, pred):
    err = np.abs(actual - pred)
    return float(err.mean()), float((err / actual).mean() * 100.0)


def main() -> None:
    con = duckdb.connect(str(DB_PATH), read_only=True)

    # =========================================================================
    # BONUS 1: Do night users order more during the day too? (DiD)
    # =========================================================================
    b1_sql = Path("sql/07_bonus_day_habit.sql").read_text(encoding="utf-8")
    b1_stmts = [s.strip() for s in b1_sql.split(";") if s.strip() and not all(l.strip().startswith("--") for l in s.strip().splitlines())]
    panel = con.execute(b1_stmts[0]).df()
    wk_day = con.execute(b1_stmts[1]).df()

    nu = panel[panel["is_night_user"] == 1]
    ot = panel[panel["is_night_user"] == 0]

    # DiD: (post - pre)_night_users - (post - pre)_other_users
    d_nu = nu["delta_day_per_wk"].to_numpy()
    d_ot = ot["delta_day_per_wk"].to_numpy()
    did_est = d_nu.mean() - d_ot.mean()
    se_did = np.sqrt(d_nu.var(ddof=1) / len(d_nu) + d_ot.var(ddof=1) / len(d_ot))
    t_did, p_did = stats.ttest_ind(d_nu, d_ot, equal_var=False)
    ci_lo, ci_hi = did_est - 1.96 * se_did, did_est + 1.96 * se_did

    b1_summary = pd.DataFrame([
        {
            "group": "Night users (>=1 night order)",
            "customers": len(nu),
            "pre_day_per_wk": round(float(nu["pre_day_per_wk"].mean()), 5),
            "post_day_per_wk": round(float(nu["post_day_per_wk"].mean()), 5),
            "delta_per_wk": round(float(d_nu.mean()), 5),
            "delta_pct": round(100.0 * d_nu.mean() / nu["pre_day_per_wk"].mean(), 2),
        },
        {
            "group": "Other customers (0 night orders)",
            "customers": len(ot),
            "pre_day_per_wk": round(float(ot["pre_day_per_wk"].mean()), 5),
            "post_day_per_wk": round(float(ot["post_day_per_wk"].mean()), 5),
            "delta_per_wk": round(float(d_ot.mean()), 5),
            "delta_pct": round(100.0 * d_ot.mean() / ot["pre_day_per_wk"].mean(), 2),
        },
    ])
    b1_did = pd.DataFrame([{
        "did_day_orders_per_cust_wk": round(float(did_est), 5),
        "ci95_lo": round(float(ci_lo), 5),
        "ci95_hi": round(float(ci_hi), 5),
        "t_stat": round(float(t_did), 4),
        "p_value": round(float(p_did), 4),
        "did_over_8_weeks": round(float(did_est * 8), 4),
    }])
    show("BONUS 1A — DAY ORDERS / CUSTOMER-WEEK (PRE vs POST LAUNCH)", b1_summary)
    show("BONUS 1B — DIFFERENCE-IN-DIFFERENCES (NIGHT USERS vs OTHERS)", b1_did)

    # Check pre-launch parallel trend slope difference (Weeks 1-8)
    pre_wk = wk_day[wk_day["week"] <= 8].pivot(index="week", columns="user_type", values="day_orders_per_user")
    pre_wk["gap"] = pre_wk["Night users"] - pre_wk["Other customers"]
    sl_gap, _, _, p_gap, _ = stats.linregress(pre_wk.index.to_numpy(), pre_wk["gap"].to_numpy())
    print(f"\nPre-launch parallel-trends gap slope (Wks 1-8): {sl_gap:+.5f} orders/user/week (p={p_gap:.4f})")

    # Plot Bonus 1 parallel trends
    fig, ax = plt.subplots(figsize=(8.2, 4.2), dpi=150)
    for ut, color in [("Night users", "#d97706"), ("Other customers", "#1f6feb")]:
        sub = wk_day[wk_day["user_type"] == ut]
        ax.plot(sub["week"], sub["day_orders_per_user"], marker="o", color=color, linewidth=2, label=ut)
    ax.axvline(8.5, color="#111827", linestyle="--", linewidth=1.2, label="Night launch (Wk 9)")
    ax.set_xticks(range(1, 17))
    ax.set_xlabel("Week (Weeks 1–8: Pre-launch | Weeks 9–16: Post-launch)")
    ax.set_ylabel("Day Orders / Customer-Week")
    ax.set_title("Daytime Ordering: Night Users vs Other Customers (Pre vs Post Launch)")
    ax.grid(axis="y", alpha=0.25)
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(DOCS_DIR / "bonus_day_orders_did.png")
    plt.close(fig)

    b1_summary.to_csv(DOCS_DIR / "bonus_day_habit_summary.csv", index=False)
    b1_did.to_csv(DOCS_DIR / "bonus_day_habit_did.csv", index=False)

    # =========================================================================
    # BONUS 2: 4-week night demand forecast with backtest
    # =========================================================================
    b2_sql = Path("sql/08_bonus_forecast.sql").read_text(encoding="utf-8")
    wk_hist = con.execute(b2_sql).df()
    show("BONUS 2A — WEEKLY NIGHT ORDERS SINCE LAUNCH (WEEKS 9-16)", wk_hist)

    # Pre-store CM per order & user counts (read-only from order_economics & raw_experiment)
    meta = con.execute("""
        SELECT
            (SELECT COUNT(*) FROM raw_experiment WHERE experiment_group = 'free_delivery') AS n_free,
            (SELECT COUNT(*) FROM raw_experiment WHERE experiment_group = 'control') AS n_ctrl,
            (SELECT SUM(cm_before_store_opt_a) / COUNT(*) FROM order_economics WHERE since_launch AND is_night AND experiment_group = 'free_delivery') AS cm_free,
            (SELECT SUM(cm_before_store_opt_a) / COUNT(*) FROM order_economics WHERE since_launch AND is_night AND experiment_group = 'control') AS cm_ctrl
    """).df().iloc[0]
    n_free, n_ctrl = int(meta["n_free"]), int(meta["n_ctrl"])
    cm_free, cm_ctrl = float(meta["cm_free"]), float(meta["cm_ctrl"])
    scale_free = 42000.0 / n_free
    scale_ctrl = 42000.0 / n_ctrl
    wk_store_cost = 16 * 7 * 2300.0  # ₹257,600 / week

    # Backtest: train Weeks 9-14, test Weeks 15-16
    train = wk_hist[wk_hist["week"] <= 14]
    test = wk_hist[wk_hist["week"] >= 15]
    bt_rows = []
    winners = {}

    for col, label in [
        ("free_delivery_orders", "free_delivery"),
        ("control_orders", "control"),
        ("total_night_orders", "total"),
    ]:
        y_tr = train[col].to_numpy(dtype=float)
        y_te = test[col].to_numpy(dtype=float)
        x_tr = train["week"].to_numpy(dtype=float)
        x_te = test["week"].to_numpy(dtype=float)

        # 1. Naive baseline: mean of last 3 training weeks (Wks 12-14)
        pred_naive = np.repeat(y_tr[-3:].mean(), len(y_te))
        m1, mp1 = mae_mape(y_te, pred_naive)

        # 2. Linear trend OLS
        pred_lin, _, _, _ = fit_ols_predict(x_tr, y_tr, x_te, log_target=False)
        m2, mp2 = mae_mape(y_te, pred_lin)

        # 3. Log-linear exponential decay OLS
        pred_exp, _, _, _ = fit_ols_predict(x_tr, y_tr, x_te, log_target=True)
        m3, mp3 = mae_mape(y_te, pred_exp)

        candidates = [
            ("Naive (last 3 wks mean)", m1, mp1, pred_naive),
            ("Linear trend (OLS)", m2, mp2, pred_lin),
            ("Log-linear decay (OLS)", m3, mp3, pred_exp),
        ]
        best = min(candidates, key=lambda c: c[1])
        winners[col] = best[0]
        for mname, mae, mape, pr in candidates:
            bt_rows.append({
                "series": label,
                "model": mname,
                "pred_wk15": round(float(pr[0]), 1),
                "actual_wk15": int(y_te[0]),
                "pred_wk16": round(float(pr[1]), 1),
                "actual_wk16": int(y_te[1]),
                "mae_orders": round(mae, 1),
                "mape_pct": round(mape, 2),
                "winner": (mname == best[0]),
            })
    bt_df = pd.DataFrame(bt_rows)
    show("BONUS 2B — BACKTEST (TRAIN WKS 9-14, TEST WKS 15-16)", bt_df)

    # Forecast Weeks 17-20 refitting the winning model on ALL 8 weeks (Wks 9-16)
    x_all = wk_hist["week"].to_numpy(dtype=float)
    x_fut = np.array([17, 18, 19, 20], dtype=float)
    fc_rows = []
    fc_plot = {}

    for col, label in [
        ("free_delivery_orders", "free_delivery"),
        ("control_orders", "control"),
        ("total_night_orders", "total"),
    ]:
        y_all = wk_hist[col].to_numpy(dtype=float)
        model_name = winners[col]
        if model_name == "Naive (last 3 wks mean)":
            last3 = y_all[-3:]
            mean = np.repeat(last3.mean(), 4)
            sd = float(np.std(y_all, ddof=1))
            tcrit = float(stats.t.ppf(0.975, df=len(y_all) - 1))
            lo = mean - tcrit * sd * np.sqrt(1 + 1 / 3)
            hi = mean + tcrit * sd * np.sqrt(1 + 1 / 3)
        elif model_name == "Linear trend (OLS)":
            mean, lo, hi, _ = fit_ols_predict(x_all, y_all, x_fut, log_target=False)
        else:
            mean, lo, hi, _ = fit_ols_predict(x_all, y_all, x_fut, log_target=True)

        fc_plot[label] = (mean, lo, hi, model_name)
        for wk, m, l, h in zip(x_fut, mean, lo, hi):
            fc_rows.append({
                "series": label,
                "model": model_name,
                "week": int(wk),
                "forecast_orders": round(float(m)),
                "pi95_lo": round(float(l)),
                "pi95_hi": round(float(h)),
            })
    fc_df = pd.DataFrame(fc_rows)
    show("BONUS 2C — 4-WEEK FORECAST (WEEKS 17-20, 95% PREDICTION INTERVAL)", fc_df)

    # Convert to 100%-rollout weekly night margin for both scenarios
    m_rows = []
    f_mean, f_lo, f_hi, _ = fc_plot["free_delivery"]
    c_mean, c_lo, c_hi, _ = fc_plot["control"]
    for i, wk in enumerate(x_fut):
        keep_ord = f_mean[i] * scale_free
        end_ord = c_mean[i] * scale_ctrl
        keep_cm = keep_ord * cm_free - wk_store_cost
        end_cm = end_ord * cm_ctrl - wk_store_cost
        keep_cm_lo = f_lo[i] * scale_free * cm_free - wk_store_cost
        keep_cm_hi = f_hi[i] * scale_free * cm_free - wk_store_cost
        end_cm_lo = c_lo[i] * scale_ctrl * cm_ctrl - wk_store_cost
        end_cm_hi = c_hi[i] * scale_ctrl * cm_ctrl - wk_store_cost
        m_rows.append({
            "week": int(wk),
            "keep_waiver_100pct_orders": round(float(keep_ord)),
            "keep_waiver_margin_inr": round(float(keep_cm), 2),
            "keep_pi95_lo_inr": round(float(keep_cm_lo), 2),
            "keep_pi95_hi_inr": round(float(keep_cm_hi), 2),
            "end_waiver_100pct_orders": round(float(end_ord)),
            "end_waiver_margin_inr": round(float(end_cm), 2),
            "end_pi95_lo_inr": round(float(end_cm_lo), 2),
            "end_pi95_hi_inr": round(float(end_cm_hi), 2),
            "weekly_saving_end_waiver_inr": round(float(end_cm - keep_cm), 2),
        })
    margin_fc_df = pd.DataFrame(m_rows)
    show("BONUS 2D — IMPLIED WEEKLY NIGHT MARGIN (100% ROLLOUT, FIXED STORE COST ₹257,600/WK)", margin_fc_df)
    print(f"\n4-week total (Wks 17-20) — Keep waiver: ₹{margin_fc_df['keep_waiver_margin_inr'].sum():,.2f} | "
          f"End waiver: ₹{margin_fc_df['end_waiver_margin_inr'].sum():,.2f} | "
          f"Saving: ₹{margin_fc_df['weekly_saving_end_waiver_inr'].sum():,.2f}")

    # Plot forecast
    fig, ax = plt.subplots(figsize=(8.8, 4.5), dpi=150)
    for col, label, color in [
        ("free_delivery_orders", "free_delivery", "#d97706"),
        ("control_orders", "control", "#1f6feb"),
    ]:
        ax.plot(wk_hist["week"], wk_hist[col], "o-", color=color, linewidth=2, label=f"{label} (actual)")
        m, l, h, mname = fc_plot[label]
        ax.plot(np.concatenate([[16], x_fut]), np.concatenate([[wk_hist[col].iloc[-1]], m]), "--o", color=color, linewidth=1.8, alpha=0.85, label=f"{label} ({mname})")
        ax.fill_between(x_fut, l, h, color=color, alpha=0.14)
    ax.axvline(16.5, color="#111827", linestyle=":", linewidth=1.2, label="Forecast start (Wk 17)")
    ax.set_xticks(range(9, 21))
    ax.set_xlabel("Week (Week 9 = Launch: 28 Sep 2026)")
    ax.set_ylabel("Weekly Night Orders (50/50 Assigned Group)")
    ax.set_title("Night Demand Forecast (Weeks 17–20) with 95% Prediction Intervals")
    ax.grid(axis="y", alpha=0.25)
    ax.legend(frameon=False, fontsize=8.5, ncol=2)
    fig.tight_layout()
    fig.savefig(DOCS_DIR / "bonus_forecast_wk17_20.png")
    plt.close(fig)

    wk_hist.to_csv(DOCS_DIR / "bonus_weekly_night_orders.csv", index=False)
    bt_df.to_csv(DOCS_DIR / "bonus_forecast_backtest.csv", index=False)
    fc_df.to_csv(DOCS_DIR / "bonus_forecast_wk17_20.csv", index=False)
    margin_fc_df.to_csv(DOCS_DIR / "bonus_forecast_margin_wk17_20.csv", index=False)

    con.close()
    print("\nSaved Bonus CSVs and PNG charts to docs/")


if __name__ == "__main__":
    main()
