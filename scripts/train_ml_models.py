"""
scripts/train_ml_models.py
Offline ML training, leakage audit, and PSI/KS drift monitoring pipeline (Feature C).
Strictly uses temporal splits (ZERO random K-fold leakage) and benchmarks every model
against simple domain baselines. Writes compact artifacts (<3 MB) into app/data/ml/.
"""

from __future__ import annotations
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import joblib
import numpy as np
import pandas as pd
from scipy import stats
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression, PoissonRegressor, Ridge
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

ROOT = Path(__file__).resolve().parent.parent
APP_DATA = ROOT / "app" / "data"
ML_DIR = APP_DATA / "ml"
SEED = 42


def compute_psi(ref: np.ndarray, cur: np.ndarray, n_bins: int = 10) -> float:
    """Population Stability Index using reference quantile edges + epsilon smoothing."""
    ref = np.asarray(ref, dtype=float)
    cur = np.asarray(cur, dtype=float)
    ref = ref[np.isfinite(ref)]
    cur = cur[np.isfinite(cur)]
    if len(ref) == 0 or len(cur) == 0:
        return 0.0
    edges = np.unique(np.quantile(ref, np.linspace(0, 1, n_bins + 1)))
    if len(edges) < 3:
        # Discrete / low-cardinality feature: use unique values
        vals = sorted(set(ref.tolist()) | set(cur.tolist()))
        r_cnt = np.array([(ref == v).sum() for v in vals], dtype=float)
        c_cnt = np.array([(cur == v).sum() for v in vals], dtype=float)
    else:
        edges[0] = -np.inf
        edges[-1] = np.inf
        r_cnt, _ = np.histogram(ref, bins=edges)
        c_cnt, _ = np.histogram(cur, bins=edges)
    eps = 1e-6
    r_pct = (r_cnt / max(r_cnt.sum(), 1.0)) + eps
    c_pct = (c_cnt / max(c_cnt.sum(), 1.0)) + eps
    r_pct /= r_pct.sum()
    c_pct /= c_pct.sum()
    return float(np.sum((c_pct - r_pct) * np.log(c_pct / r_pct)))


def wape(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    denom = np.abs(y_true).sum()
    return float(np.abs(y_true - y_pred).sum() / denom * 100.0) if denom > 0 else 0.0


def drift_status(psi: float) -> str:
    if psi < 0.10:
        return "STABLE"
    if psi < 0.25:
        return "WATCH"
    return "RETRAIN"


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ML_DIR.mkdir(parents=True, exist_ok=True)

    # Mathematical sanity check for PSI on identical sample
    rng_chk = np.random.default_rng(0).normal(size=500)
    assert compute_psi(rng_chk, rng_chk) < 1e-9, "PSI identity check failed!"
    assert stats.ks_2samp(rng_chk, rng_chk).statistic == 0.0, "KS identity check failed!"

    orders = pd.read_parquet(APP_DATA / "order_economics.parquet")
    orders["order_date"] = pd.to_datetime(orders["order_date"])
    cal = pd.read_parquet(APP_DATA / "store_night_calendar.parquet")
    cal["night_date"] = pd.to_datetime(cal["night_date"])

    # =========================================================================
    # 0. STRICT LEAKAGE AUDIT TABLE
    # =========================================================================
    leakage_rows = [
        ("city", "Legal (pre-event)", "Known at order placement / dispatch"),
        ("store_id", "Legal (pre-event)", "Assigned dark store before fulfillment"),
        ("hour_ist / hour_band / is_night", "Legal (pre-event)", "Calendar timestamp of order placement"),
        ("dow / is_weekend / week", "Legal (pre-event)", "Calendar feature"),
        ("promised_minutes", "Legal (pre-event)", "SLA promised at checkout (10 day / 15 night)"),
        ("gmv (checkout basket)", "Legal (pre-event)", "Order value placed at checkout (Model 3 only)"),
        ("experiment_group", "Legal (pre-event)", "Assigned randomly at launch (2026-09-28)"),
        ("lag1/lag7/roll14 store orders", "Legal (strictly lagged)", "Computed with .shift(1) on prior dates only"),
        ("lag_store_late_rate_7d", "Legal (strictly lagged)", "Trailing 7-day late rate from prior dates only"),
        ("delivered_minutes", "FORBIDDEN (target leakage)", "Actual fulfillment time — unknown at dispatch"),
        ("on_time / is_late", "FORBIDDEN (target)", "Target variable for Model 3"),
        ("refund_amount / net_gmv", "FORBIDDEN (post-outcome)", "Logged +360 min after order placement"),
        ("rider_cost / packaging / store_cost_alloc", "FORBIDDEN (post-outcome / same-night)", "Depends on same-night totals or fulfillment"),
        ("cm_before_store_opt_a / cm_opt_a/b/c", "FORBIDDEN (target / post-outcome)", "Profit target for Model 2"),
    ]
    pd.DataFrame(leakage_rows, columns=["feature", "status", "rationale"]).to_csv(ML_DIR / "ml_leakage_audit.csv", index=False)

    # =========================================================================
    # 1. STORE-NIGHT PANEL (896 rows: 16 stores x 56 nights, Wks 9-16)
    # =========================================================================
    night_ord = orders[orders["since_launch"] & orders["is_night"]].copy()
    sn_agg = night_ord.groupby(["store_id", "city", "order_date", "week"], as_index=False).agg(
        actual_orders=("order_id", "count"),
        actual_pre_store_cm=("cm_before_store_opt_a", "sum"),
        actual_late_orders=("on_time", lambda s: int((~s).sum())),
    ).rename(columns={"order_date": "night_date"})
    sn = cal[["store_id", "city", "night_date", "store_night_cost"]].merge(
        sn_agg, on=["store_id", "city", "night_date"], how="left"
    )
    sn["actual_orders"] = sn["actual_orders"].fillna(0).astype(int)
    sn["actual_pre_store_cm"] = sn["actual_pre_store_cm"].fillna(0.0)
    sn["net_profit"] = sn["actual_pre_store_cm"] - sn["store_night_cost"].astype(float)
    sn["is_profitable"] = (sn["net_profit"] > 0).astype(int)
    sn["cm_per_order"] = np.where(sn["actual_orders"] > 0, sn["actual_pre_store_cm"] / sn["actual_orders"], 0.0)
    sn["week"] = ((sn["night_date"] - pd.Timestamp("2026-08-03")).dt.days // 7) + 1
    sn["dow"] = sn["night_date"].dt.dayofweek
    sn["is_weekend"] = (sn["dow"] >= 5).astype(int)
    sn["day_idx"] = (sn["night_date"] - sn["night_date"].min()).dt.days
    sn = sn.sort_values(["store_id", "night_date"]).reset_index(drop=True)

    # Strictly lagged features (shift >= 1 so zero leakage!)
    g = sn.groupby("store_id")["actual_orders"]
    sn["lag1_orders"] = g.shift(1)
    sn["lag7_orders"] = g.shift(7)
    sn["roll7_mean"] = g.transform(lambda s: s.shift(1).rolling(7, min_periods=1).mean())
    sn["roll14_mean"] = g.transform(lambda s: s.shift(1).rolling(14, min_periods=1).mean())
    g_cm = sn.groupby("store_id")["cm_per_order"]
    sn["lag14_cm_per_order"] = g_cm.transform(lambda s: s.shift(1).rolling(14, min_periods=1).mean())
    # Fill initial NaNs strictly from store's train-window median/global train mean AFTER split
    sn_tr = sn[sn["week"] <= 14].copy()
    sn_te = sn[sn["week"] >= 15].copy()
    assert sn_tr["night_date"].max() < sn_te["night_date"].min(), "Temporal split violated!"

    train_ord_mean = float(sn_tr["actual_orders"].mean())
    train_cm_mean = float(sn_tr["cm_per_order"].mean())
    for df_ in (sn_tr, sn_te):
        for c_ in ("lag1_orders", "lag7_orders", "roll7_mean", "roll14_mean"):
            df_[c_] = df_[c_].fillna(train_ord_mean)
        df_["lag14_cm_per_order"] = df_["lag14_cm_per_order"].fillna(train_cm_mean)

    # =========================================================================
    # MODEL 1: STORE-NIGHT ORDER DEMAND FORECAST (Wks 9-14 -> Test Wks 15-16)
    # =========================================================================
    dem_cat = ["city", "store_id"]
    dem_num = ["dow", "is_weekend", "day_idx", "lag1_orders", "lag7_orders", "roll7_mean", "roll14_mean"]
    pre_dem = ColumnTransformer([
        ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), dem_cat),
        ("num", StandardScaler(), dem_num),
    ])

    y_d_tr, y_d_te = sn_tr["actual_orders"].to_numpy(float), sn_te["actual_orders"].to_numpy(float)
    X_d_tr, X_d_te = sn_tr[dem_cat + dem_num], sn_te[dem_cat + dem_num]

    dem_preds = {
        "Baseline: Lag-1 night": sn_te["lag1_orders"].to_numpy(float),
        "Baseline: Lag-7 same DOW": sn_te["lag7_orders"].to_numpy(float),
        "Baseline: Trailing-14d mean": sn_te["roll14_mean"].to_numpy(float),
    }
    dem_models = {}
    for nm, est in [
        ("Ridge", Ridge(alpha=5.0)),
        ("PoissonRegressor", PoissonRegressor(alpha=1.0, max_iter=500)),
        ("HistGradientBoostingRegressor", HistGradientBoostingRegressor(max_depth=4, max_iter=120, learning_rate=0.06, random_state=SEED)),
    ]:
        pipe = Pipeline([("pre", pre_dem), ("mod", est)])
        pipe.fit(X_d_tr, y_d_tr)
        dem_preds[nm] = np.clip(pipe.predict(X_d_te), 0, None)
        dem_models[nm] = pipe

    dem_lb = []
    for nm, pr in dem_preds.items():
        dem_lb.append({
            "model": nm,
            "is_baseline": nm.startswith("Baseline:"),
            "mae": round(float(mean_absolute_error(y_d_te, pr)), 3),
            "rmse": round(float(np.sqrt(mean_squared_error(y_d_te, pr))), 3),
            "wape_pct": round(wape(y_d_te, pr), 2),
        })
    dem_lb_df = pd.DataFrame(dem_lb).sort_values("mae").reset_index(drop=True)
    dem_lb_df["winner"] = False
    dem_lb_df.loc[0, "winner"] = True
    dem_lb_df.to_csv(ML_DIR / "ml_demand_leaderboard.csv", index=False)

    best_dem_name = str(dem_lb_df.loc[0, "model"])
    best_dem_pred = dem_preds[best_dem_name]
    holdout_dem = sn_te[["store_id", "city", "night_date", "week", "actual_orders"]].copy()
    holdout_dem["predicted_orders"] = np.round(best_dem_pred, 2)
    holdout_dem["best_model"] = best_dem_name
    holdout_dem.to_csv(ML_DIR / "ml_demand_holdout.csv", index=False)

    # 4-week forward forecast (Wks 17-20) using residual empirical PIs
    resid = y_d_te - best_dem_pred
    q10, q90 = float(np.quantile(resid, 0.10)), float(np.quantile(resid, 0.90))
    q025, q975 = float(np.quantile(resid, 0.025)), float(np.quantile(resid, 0.975))
    sn_last = sn.groupby(["store_id", "city"], as_index=False).agg(
        last_14d=("actual_orders", lambda s: float(s.tail(14).mean())),
        last_7d=("actual_orders", lambda s: float(s.tail(7).mean())),
        cm_ord=("cm_per_order", lambda s: float(s.tail(14).mean())),
    )
    fut_rows = []
    start_fut = sn["night_date"].max() + pd.Timedelta(days=1)
    for d_off in range(28):
        dt = start_fut + pd.Timedelta(days=d_off)
        wk = ((dt - pd.Timestamp("2026-08-03")).days // 7) + 1
        for _, r in sn_last.iterrows():
            base_pt = r["last_14d"]
            fut_rows.append({
                "store_id": r["store_id"], "city": r["city"], "night_date": dt.strftime("%Y-%m-%d"),
                "week": int(wk), "forecast_orders": round(base_pt, 2),
                "pi80_lo": round(max(0.0, base_pt + q10), 2), "pi80_hi": round(base_pt + q90, 2),
                "pi95_lo": round(max(0.0, base_pt + q025), 2), "pi95_hi": round(base_pt + q975, 2),
            })
    pd.DataFrame(fut_rows).to_csv(ML_DIR / "ml_demand_forecast_wk17_20.csv", index=False)

    # =========================================================================
    # MODEL 2: STORE-LEVEL NIGHT PROFITABILITY FORECAST (896 store-nights)
    # =========================================================================
    y_p_tr, y_p_te = sn_tr["net_profit"].to_numpy(float), sn_te["net_profit"].to_numpy(float)
    y_pc_tr, y_pc_te = sn_tr["is_profitable"].to_numpy(int), sn_te["is_profitable"].to_numpy(int)
    p_num = dem_num + ["lag14_cm_per_order"]
    pre_p = ColumnTransformer([
        ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), dem_cat),
        ("num", StandardScaler(), p_num),
    ])
    X_p_tr, X_p_te = sn_tr[dem_cat + p_num], sn_te[dem_cat + p_num]

    # Mandatory domain baseline: decomposed unit economics (pred_orders * trailing CM/ord - 2300)
    ue_pred = best_dem_pred * sn_te["lag14_cm_per_order"].to_numpy(float) - 2300.0
    p_preds = {"Baseline: Decomposed Unit Econ": ue_pred}
    for nm, est in [
        ("Ridge", Ridge(alpha=5.0)),
        ("HistGradientBoostingRegressor", HistGradientBoostingRegressor(max_depth=4, max_iter=120, learning_rate=0.06, random_state=SEED)),
    ]:
        pipe = Pipeline([("pre", pre_p), ("mod", est)])
        pipe.fit(X_p_tr, y_p_tr)
        p_preds[nm] = pipe.predict(X_p_te)

    # Profitability classifier (is_profitable > 0)
    clf_p_lr = Pipeline([("pre", pre_p), ("mod", LogisticRegression(max_iter=500, C=1.0))])
    clf_p_lr.fit(X_p_tr, y_pc_tr)
    prob_lr = clf_p_lr.predict_proba(X_p_te)[:, 1]
    clf_p_hgb = Pipeline([("pre", pre_p), ("mod", HistGradientBoostingClassifier(max_depth=4, max_iter=100, learning_rate=0.06, random_state=SEED))])
    clf_p_hgb.fit(X_p_tr, y_pc_tr)
    prob_hgb = clf_p_hgb.predict_proba(X_p_te)[:, 1]

    p_lb = []
    for nm, pr in p_preds.items():
        p_lb.append({
            "model": nm, "is_baseline": nm.startswith("Baseline:"),
            "mae_inr": round(float(mean_absolute_error(y_p_te, pr)), 2),
            "rmse_inr": round(float(np.sqrt(mean_squared_error(y_p_te, pr))), 2),
            "wape_pct": round(wape(y_p_te, pr), 2),
            "cls_roc_auc": round(float(roc_auc_score(y_pc_te, prob_lr if nm != "HistGradientBoostingRegressor" else prob_hgb)), 4),
            "cls_brier": round(float(brier_score_loss(y_pc_te, prob_lr if nm != "HistGradientBoostingRegressor" else prob_hgb)), 4),
        })
    p_lb_df = pd.DataFrame(p_lb).sort_values("mae_inr").reset_index(drop=True)
    p_lb_df["winner"] = False
    p_lb_df.loc[0, "winner"] = True
    p_lb_df.to_csv(ML_DIR / "ml_profit_leaderboard.csv", index=False)

    # 16-store weekly profit outlook (including post-waiver scenario column)
    ctrl_cm_by_city = orders[orders["since_launch"] & orders["is_night"] & (orders["experiment_group"] == "control")].groupby("city")["cm_before_store_opt_a"].mean().to_dict()
    outlook_rows = []
    te_copy = sn_te.copy()
    te_copy["prob_lr"] = prob_lr
    te_copy["pred_ue"] = ue_pred
    for sid, grp in te_copy.groupby("store_id"):
        city = grp["city"].iloc[0]
        avg_ord = float(sn_last.loc[sn_last["store_id"] == sid, "last_14d"].iloc[0])
        avg_cm = float(sn_last.loc[sn_last["store_id"] == sid, "cm_ord"].iloc[0])
        exp_wk_profit = 7.0 * (avg_ord * avg_cm - 2300.0)
        # Scenario: INR 25 fee + pooled -6.94% vol drop (explicitly flagged as scenario)
        post_waiver_wk_profit = 7.0 * ((avg_ord * (1 - 0.0694)) * ctrl_cm_by_city[city] - 2300.0)
        outlook_rows.append({
            "store_id": sid, "city": city,
            "trailing_14d_orders_per_sn": round(avg_ord, 2),
            "holdout_actual_wk_profit_inr": round(float(grp["net_profit"].sum() / 2.0), 2),
            "expected_weekly_profit_inr": round(exp_wk_profit, 2),
            "prob_profitable_night": round(float(grp["prob_lr"].mean()), 4),
            "scenario_post_waiver_wk_profit_inr": round(post_waiver_wk_profit, 2),
        })
    pd.DataFrame(outlook_rows).sort_values("expected_weekly_profit_inr", ascending=False).to_csv(ML_DIR / "ml_store_profit_outlook.csv", index=False)

    # =========================================================================
    # MODEL 3: DELIVERY-DELAY / LATE-ORDER RISK CLASSIFIER (316,981 orders)
    # Strict dispatch-time-only features (zero post-outcome leakage!)
    # =========================================================================
    daily_st = orders.groupby(["store_id", "order_date"], as_index=False).agg(
        st_day_orders=("order_id", "count"),
        st_day_late=("on_time", lambda s: int((~s).sum())),
    ).sort_values(["store_id", "order_date"])
    daily_st["lag_store_orders_prev_day"] = daily_st.groupby("store_id")["st_day_orders"].shift(1)
    daily_st["lag_store_late_7d"] = daily_st.groupby("store_id").apply(
        lambda d: d["st_day_late"].shift(1).rolling(7, min_periods=1).sum() / d["st_day_orders"].shift(1).rolling(7, min_periods=1).sum()
    ).reset_index(level=0, drop=True)

    ord_ml = orders[["order_id", "city", "store_id", "order_date", "week", "hour_ist", "hour_band", "is_night",
                     "promised_minutes", "gmv", "experiment_group", "on_time"]].copy()
    ord_ml["dow"] = ord_ml["order_date"].dt.dayofweek
    ord_ml["is_weekend"] = (ord_ml["dow"] >= 5).astype(int)
    ord_ml["is_night_int"] = ord_ml["is_night"].astype(int)
    ord_ml["is_late"] = (~ord_ml["on_time"]).astype(int)
    ord_ml = ord_ml.merge(daily_st[["store_id", "order_date", "lag_store_orders_prev_day", "lag_store_late_7d"]], on=["store_id", "order_date"], how="left")

    o_tr = ord_ml[ord_ml["week"] <= 14].copy()
    o_te = ord_ml[ord_ml["week"] >= 15].copy()
    assert o_tr["order_date"].max() < o_te["order_date"].min(), "Order temporal split violated!"

    fill_ord = float(o_tr["lag_store_orders_prev_day"].mean())
    fill_lr = float(o_tr["is_late"].mean())
    for df_ in (o_tr, o_te):
        df_["lag_store_orders_prev_day"] = df_["lag_store_orders_prev_day"].fillna(fill_ord)
        df_["lag_store_late_7d"] = df_["lag_store_late_7d"].fillna(fill_lr)

    d_cat = ["city", "store_id", "hour_band", "experiment_group"]
    d_num = ["hour_ist", "is_night_int", "promised_minutes", "gmv", "dow", "is_weekend", "lag_store_orders_prev_day", "lag_store_late_7d"]
    pre_d = ColumnTransformer([
        ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), d_cat),
        ("num", StandardScaler(), d_num),
    ])
    X_o_tr, y_o_tr = o_tr[d_cat + d_num], o_tr["is_late"].to_numpy(int)
    X_o_te, y_o_te = o_te[d_cat + d_num], o_te["is_late"].to_numpy(int)

    # Baselines
    p_maj = np.full(len(y_o_te), float(y_o_tr.mean()))
    emp_rate = o_tr.groupby(["city", "hour_band"])["is_late"].mean().to_dict()
    p_emp = np.array([emp_rate.get((c, h), float(y_o_tr.mean())) for c, h in zip(o_te["city"], o_te["hour_band"])])

    lr_delay = Pipeline([("pre", pre_d), ("mod", LogisticRegression(max_iter=300, C=0.5))])
    lr_delay.fit(X_o_tr, y_o_tr)
    p_lr = lr_delay.predict_proba(X_o_te)[:, 1]

    hgb_delay = Pipeline([("pre", pre_d), ("mod", HistGradientBoostingClassifier(max_depth=5, max_iter=100, learning_rate=0.07, random_state=SEED))])
    hgb_delay.fit(X_o_tr, y_o_tr)
    p_hgb = hgb_delay.predict_proba(X_o_te)[:, 1]

    delay_preds = {
        "Baseline: Constant train rate": p_maj,
        "Baseline: City x hour-band rate": p_emp,
        "LogisticRegression": p_lr,
        "HistGradientBoostingClassifier": p_hgb,
    }
    d_lb = []
    for nm, pr in delay_preds.items():
        d_lb.append({
            "model": nm, "is_baseline": nm.startswith("Baseline:"),
            "roc_auc": round(float(roc_auc_score(y_o_te, pr)), 4),
            "pr_auc": round(float(average_precision_score(y_o_te, pr)), 4),
            "brier": round(float(brier_score_loss(y_o_te, pr)), 4),
        })
    d_lb_df = pd.DataFrame(d_lb).sort_values("brier").reset_index(drop=True)
    d_lb_df["winner"] = False
    d_lb_df.loc[0, "winner"] = True
    d_lb_df.to_csv(ML_DIR / "ml_delay_leaderboard.csv", index=False)

    best_d_name = str(d_lb_df.loc[0, "model"])
    best_d_prob = delay_preds[best_d_name]
    best_d_pipe = hgb_delay if best_d_name == "HistGradientBoostingClassifier" else lr_delay

    # Threshold trade-off table
    thr_rows = []
    for thr in [0.15, 0.20, 0.30, 0.40, 0.50]:
        yp = (best_d_prob >= thr).astype(int)
        thr_rows.append({
            "threshold": thr,
            "flagged_pct": round(100.0 * yp.mean(), 2),
            "precision": round(float(precision_score(y_o_te, yp, zero_division=0)), 4),
            "recall": round(float(recall_score(y_o_te, yp, zero_division=0)), 4),
            "f1": round(float(f1_score(y_o_te, yp, zero_division=0)), 4),
        })
    pd.DataFrame(thr_rows).to_csv(ML_DIR / "ml_delay_thresholds.csv", index=False)

    # Calibration curve (10 quantile/uniform bins)
    bins = np.linspace(0, 1, 11)
    cal_rows = []
    for i in range(10):
        mask = (best_d_prob >= bins[i]) & (best_d_prob < (bins[i + 1] if i < 9 else 1.01))
        if mask.sum() > 0:
            cal_rows.append({
                "bin": f"{bins[i]:.1f}-{bins[i+1]:.1f}",
                "count": int(mask.sum()),
                "mean_pred": round(float(best_d_prob[mask].mean()), 4),
                "actual_rate": round(float(y_o_te[mask].mean()), 4),
            })
    pd.DataFrame(cal_rows).to_csv(ML_DIR / "ml_delay_calibration.csv", index=False)

    # Permutation importance on 10,000 deterministic holdout sample (raw input columns!)
    samp_idx = np.random.default_rng(SEED).choice(len(X_o_te), size=min(10000, len(X_o_te)), replace=False)
    pi = permutation_importance(best_d_pipe, X_o_te.iloc[samp_idx], y_o_te[samp_idx], scoring="roc_auc", n_repeats=3, random_state=SEED)
    fi_df = pd.DataFrame({
        "feature": d_cat + d_num,
        "importance_mean": np.round(pi.importances_mean, 5),
        "importance_std": np.round(pi.importances_std, 5),
    }).sort_values("importance_mean", ascending=False)
    fi_df.to_csv(ML_DIR / "ml_delay_feature_importance.csv", index=False)

    # Save compact compressed LogisticRegression pipeline for live what-if delay scoring
    joblib.dump({"pipeline": lr_delay, "defaults": {"lag_store_orders_prev_day": fill_ord, "lag_store_late_7d": fill_lr}, "cat_cols": d_cat, "num_cols": d_num}, ML_DIR / "delay_risk_pipeline.joblib", compress=3)

    # =========================================================================
    # 4. ACCURACY & DRIFT MONITORING (PSI, KS, TARGET DRIFT, ROLLING MAE)
    # =========================================================================
    ref_n = night_ord[night_ord["week"].between(9, 12)]
    cur_n = night_ord[night_ord["week"].between(13, 16)]
    drift_rows = []
    for label, r_arr, c_arr in [
        ("gmv (night orders)", ref_n["gmv"].to_numpy(), cur_n["gmv"].to_numpy()),
        ("discount (night orders)", ref_n["discount"].to_numpy(), cur_n["discount"].to_numpy()),
        ("delivery_fee (night orders)", ref_n["delivery_fee"].to_numpy(), cur_n["delivery_fee"].to_numpy()),
        ("hour_ist (night orders)", ref_n["hour_ist"].to_numpy(), cur_n["hour_ist"].to_numpy()),
        ("actual_orders (store-night)", sn[sn["week"].between(9, 12)]["actual_orders"].to_numpy(), sn[sn["week"].between(13, 16)]["actual_orders"].to_numpy()),
        ("net_profit (store-night)", sn[sn["week"].between(9, 12)]["net_profit"].to_numpy(), sn[sn["week"].between(13, 16)]["net_profit"].to_numpy()),
        ("delivered_minutes (night)", ref_n["delivered_minutes"].to_numpy(), cur_n["delivered_minutes"].to_numpy()),
    ]:
        psi = compute_psi(r_arr, c_arr)
        ks_res = stats.ks_2samp(r_arr, c_arr)
        drift_rows.append({
            "feature": label,
            "ref_mean_wks9_12": round(float(np.mean(r_arr)), 3),
            "cur_mean_wks13_16": round(float(np.mean(c_arr)), 3),
            "psi": round(psi, 4),
            "ks_stat": round(float(ks_res.statistic), 4),
            "ks_p_value": round(float(ks_res.pvalue), 4),
            "status": drift_status(psi),
        })
    drift_df = pd.DataFrame(drift_rows).sort_values("psi", ascending=False)
    drift_df.to_csv(ML_DIR / "ml_drift_metrics.csv", index=False)

    # Target drift summary
    td_rows = [
        {"target": "night_orders_per_store_night", "ref_wks9_12": round(float(sn[sn["week"].between(9,12)]["actual_orders"].mean()), 2), "cur_wks13_16": round(float(sn[sn["week"].between(13,16)]["actual_orders"].mean()), 2)},
        {"target": "store_night_profit_inr", "ref_wks9_12": round(float(sn[sn["week"].between(9,12)]["net_profit"].mean()), 2), "cur_wks13_16": round(float(sn[sn["week"].between(13,16)]["net_profit"].mean()), 2)},
        {"target": "cm_before_store_per_order", "ref_wks9_12": round(float(ref_n["cm_before_store_opt_a"].mean()), 2), "cur_wks13_16": round(float(cur_n["cm_before_store_opt_a"].mean()), 2)},
        {"target": "night_late_rate_pct", "ref_wks9_12": round(100.0 * float((~ref_n["on_time"]).mean()), 2), "cur_wks13_16": round(100.0 * float((~cur_n["on_time"]).mean()), 2)},
    ]
    pd.DataFrame(td_rows).to_csv(ML_DIR / "ml_target_drift.csv", index=False)

    # Rolling weekly MAE & bias for demand model (expanding Wks 12..16)
    roll_rows = []
    for wk in [12, 13, 14, 15, 16]:
        tr_w = sn[sn["week"] < wk].copy()
        te_w = sn[sn["week"] == wk].copy()
        for c_ in ("lag1_orders", "lag7_orders", "roll7_mean", "roll14_mean"):
            tr_w[c_] = tr_w[c_].fillna(tr_w["actual_orders"].mean())
            te_w[c_] = te_w[c_].fillna(tr_w["actual_orders"].mean())
        pipe_r = Pipeline([("pre", pre_dem), ("mod", Ridge(alpha=5.0))])
        pipe_r.fit(tr_w[dem_cat + dem_num], tr_w["actual_orders"].to_numpy(float))
        pr_w = np.clip(pipe_r.predict(te_w[dem_cat + dem_num]), 0, None)
        yt_w = te_w["actual_orders"].to_numpy(float)
        roll_rows.append({
            "week": wk,
            "n_store_nights": len(te_w),
            "mae": round(float(mean_absolute_error(yt_w, pr_w)), 3),
            "bias_mean_err": round(float(np.mean(pr_w - yt_w)), 3),
            "wape_pct": round(wape(yt_w, pr_w), 2),
        })
    pd.DataFrame(roll_rows).to_csv(ML_DIR / "ml_rolling_accuracy.csv", index=False)

    # Metadata summary JSON
    total_bytes = sum(p.stat().st_size for p in ML_DIR.iterdir() if p.is_file())
    meta = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "temporal_split_note": "Train <= Week 14 (2026-11-08) | Test Weeks 15-16 (2026-11-09..2026-11-22)",
        "train_max_date": str(sn_tr["night_date"].max().date()),
        "test_min_date": str(sn_te["night_date"].min().date()),
        "demand_winner": best_dem_name,
        "profit_winner": str(p_lb_df.loc[0, "model"]),
        "delay_winner": best_d_name,
        "delay_train_rows": len(o_tr),
        "delay_test_rows": len(o_te),
        "overall_late_rate_pct": round(100.0 * float(ord_ml["is_late"].mean()), 2),
        "night_late_rate_pct": round(100.0 * float(o_te[o_te["is_night"]]["is_late"].mean()), 2),
        "artifacts_size_kb": round(total_bytes / 1024.0, 1),
    }
    (ML_DIR / "ml_metadata.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    print("=== MODEL 1: STORE-NIGHT DEMAND LEADERBOARD (Test Wks 15-16, n=224) ===")
    print(dem_lb_df.to_string(index=False))
    print("\n=== MODEL 2: STORE-NIGHT PROFITABILITY LEADERBOARD (Test Wks 15-16, n=224) ===")
    print(p_lb_df.to_string(index=False))
    print("\n=== MODEL 3: DELIVERY-DELAY RISK LEADERBOARD (Test Wks 15-16, n=" + str(len(o_te)) + ") ===")
    print(d_lb_df.to_string(index=False))
    print("\n=== DRIFT MONITORING (Ref Wks 9-12 vs Cur Wks 13-16) ===")
    print(drift_df.to_string(index=False))
    print(f"\n[OK] Saved compact ML artifacts in app/data/ml/ ({total_bytes/1024:.1f} KB)")


if __name__ == "__main__":
    main()
