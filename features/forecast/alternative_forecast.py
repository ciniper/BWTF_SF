"""Isolated scheduled candidate engine. Shared artifacts are pinned across promotions."""
import hashlib
import logging

import numpy as np
import pandas as pd
from . import live_dashboard as ld, public_engine

from .live_options import MODELS, candidate

SHARED_ARTIFACTS = {
    "westside_volume.pkl": "0cc354a4c934e59beaaf7d37fb90b4322ef348d291aa47fe4877390e39620b0e",
    "north_shore_volume.pkl": "6d57407c2191faeed66a19bf606d5f0eedf3ef6489bd19f8b5742878d4f1325d",
    "central_volume.pkl": "4bdb2243e3fe553cc52aa5a2eb31b07a56806ef29ec3eefae044b87f588d3582",
    "southeast_volume.pkl": "8c6b50c475013380007d44af6bdd129cf4e44b6579b2f6f630113eea88cc706f",
    "thresholds.json": "b1d2d1a52abb1d7a8c4742a9e2e93068630a53bfdd5187b6f8d14d80cc998f11",
}


class CandidateForecast(public_engine.PublicLiveData):
    def __init__(self, model_id):
        self.manifest = candidate(model_id)
        self.model_id = model_id
        self.lineup = self.manifest["lineup"]
        for name, expected in SHARED_ARTIFACTS.items():
            if hashlib.sha256((MODELS / name).read_bytes()).hexdigest() != expected:
                raise ValueError(f"Alternative shared artifact changed: {name}")
        super().__init__()

    def _load_models(self):
        models = ld._cand.load_models(self.model_id)
        if set(models) != {"westside", "north_shore", "central", "southeast", "citywide"}:
            raise ValueError("Alternative candidate is missing discharge models")
        return models

    def _load_stage2(self):
        spec = ld._cand.load_stage2(self.model_id)
        if not spec or spec.get("variant") != "v2" or not spec.get("impact_table"):
            raise ValueError("Alternative candidate is missing its split or lingering table")
        return spec

    def _load_corrections(self):
        return None  # This saved candidate explicitly uses live_v2 basin flags.

    def _fetch_open_meteo(self):
        # A new dict per request: never change ICON's module-level parameters.
        params = {**ld.METEO_PARAMS, "models": self.lineup["s1"]}
        hourly = ld.fetch_hourly_weather(params)["hourly"]
        frame = pd.DataFrame({
            "timestamp": pd.to_datetime(hourly["time"]),
            "precip_mm": hourly["precipitation"], "temp_c": hourly["temperature_2m"],
            "wind_speed_kmh": hourly["wind_speed_10m"], "wind_dir_deg": hourly["wind_direction_10m"],
        })
        if frame.empty or frame.isna().any().any() or not np.isfinite(frame.iloc[:, 1:].to_numpy(dtype=float)).all():
            raise ValueError("Alternative weather inputs are incomplete")
        if not frame.timestamp.diff().iloc[1:].eq(pd.Timedelta(hours=1)).all():
            raise ValueError("Alternative weather inputs have missing or duplicate hours")
        today = pd.Timestamp(ld._now_local().date())
        expected = pd.date_range(today - pd.Timedelta(days=7), today + pd.Timedelta(days=6), freq="h", inclusive="left")
        if not expected.difference(frame.timestamp).empty:
            raise ValueError("Alternative weather inputs do not cover the complete forecast window")
        # ECMWF accumulated rain can round down between GRIB steps. On
        # Dec 17 a -0.1 mm three-hour difference became three -0.03 mm hours.
        model = params["models"]
        floor = -0.05 if model == "ecmwf_ifs025" else 0
        for field, minimum in (("precip_mm", floor), ("wind_speed_kmh", 0)):
            invalid = frame[field] < minimum
            if invalid.any():
                row = frame.loc[invalid].iloc[0]
                raise ValueError(f"{model} invalid {field}={row[field]} at {row.timestamp}")
        negative = frame.precip_mm < 0
        if negative.any():
            logging.getLogger(__name__).warning(
                "open_meteo model=%s corrected_rain_mm=%s", model,
                [(str(t), v) for t, v in zip(frame.timestamp[negative], frame.precip_mm[negative])])
            frame.loc[negative, "precip_mm"] = 0.0
        frame["precip_inches"] = frame.precip_mm / 25.4
        return frame

    def model_stamp(self):
        from app.build_info import build_info
        return {
            "name": self.model_id, "artifact": self.model_id, "family": self.manifest["family"],
            "stage1": self.lineup["s2"], "stage2": "v2_d10",
            "lineup": dict(self.lineup), "weather_model": self.lineup["s1"],
            "live_corrections": "live_v2", "input_rules": list(ld.INPUT_RULES_LIVE),
            "trained_through": self.manifest["trained_through"], "build": build_info().get("sha"),
            "alternative": True,
        }


def compute(model_id):
    engine = CandidateForecast(model_id)
    engine.refresh()
    if engine.error or not engine.predictions or len(engine.predictions) != 6:
        raise RuntimeError(engine.error or "Alternative could not produce all six forecast days")
    return engine.get_snapshot()
