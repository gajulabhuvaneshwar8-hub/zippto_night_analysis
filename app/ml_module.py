"""
app/ml_module.py
Inference & artifact loader for the ML Prediction & Drift Monitoring tab (Feature C).
Reads compact pre-trained artifacts strictly from app/data/ml/ (43.7 KB total).
"""

from __future__ import annotations
import json
from pathlib import Path
import joblib
import pandas as pd

ML_DIR = Path(__file__).resolve().parent / "data" / "ml"


def load_ml_metadata() -> dict:
    return json.loads((ML_DIR / "ml_metadata.json").read_text(encoding="utf-8"))


def load_ml_csv(name: str) -> pd.DataFrame:
    return pd.read_csv(ML_DIR / name)


def load_delay_pipeline() -> dict:
    return joblib.load(ML_DIR / "delay_risk_pipeline.joblib")


def score_single_order_delay_risk(
    bundle: dict,
    city: str,
    store_id: str,
    hour_ist: int,
    dow: int,
    gmv: float,
    experiment_group: str = "control",
    lag_store_orders_prev_day: float | None = None,
    lag_store_late_7d: float | None = None,
) -> dict:
    """Predict dispatch-time probability of missing promised SLA using saved pipeline."""
    is_night = 1 if hour_ist in (0, 1, 2, 3) else 0
    if hour_ist in (0, 1, 2, 3):
        hour_band = f"0{hour_ist}-0{hour_ist+1}"
    elif hour_ist in (4, 5):
        hour_band = "04-06"
    elif 6 <= hour_ist <= 10:
        hour_band = "06-11"
    elif 11 <= hour_ist <= 15:
        hour_band = "11-16"
    elif 16 <= hour_ist <= 21:
        hour_band = "16-22"
    else:
        hour_band = "22-24"
    promised_minutes = 15 if is_night else 10
    defaults = bundle["defaults"]
    row = pd.DataFrame([{
        "city": city,
        "store_id": store_id,
        "hour_band": hour_band,
        "experiment_group": experiment_group,
        "hour_ist": int(hour_ist),
        "is_night_int": is_night,
        "promised_minutes": promised_minutes,
        "gmv": float(gmv),
        "dow": int(dow),
        "is_weekend": 1 if int(dow) >= 5 else 0,
        "lag_store_orders_prev_day": float(lag_store_orders_prev_day if lag_store_orders_prev_day is not None else defaults["lag_store_orders_prev_day"]),
        "lag_store_late_7d": float(lag_store_late_7d if lag_store_late_7d is not None else defaults["lag_store_late_7d"]),
    }])
    prob = float(bundle["pipeline"].predict_proba(row)[0, 1])
    tier = "HIGH" if prob >= 0.35 else ("MEDIUM" if prob >= 0.22 else "LOW")
    out_of_range = (gmv < 50 or gmv > 4200)
    return {
        "late_probability": round(prob, 4),
        "late_pct": round(prob * 100.0, 1),
        "risk_tier": tier,
        "promised_minutes": promised_minutes,
        "hour_band": hour_band,
        "out_of_range_warning": out_of_range,
    }
