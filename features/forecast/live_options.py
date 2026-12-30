"""Registry metadata. Only shipped, supported candidates can run on the server."""
import json
import logging
import re
from pathlib import Path

from shared import lineup, supabase as sb

MODELS = Path(__file__).parent / "data" / "models"
TABLE = "forecast_predictions"
MODEL_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,119}")
SUPPORTED = {
    "geography": "geo_v1", "s2": "logit_wind8_max3h_older11",
    "s3": "split_v2", "s4": "impact_v2_d10", "s5": "live_v2",
}


def served():
    return json.loads((MODELS / "served.json").read_text())


def candidate(model_id):
    """Validate before constructing any artifact path. DB rows cannot supply code or files."""
    if not isinstance(model_id, str) or not MODEL_ID.fullmatch(model_id) or model_id == served()["name"]:
        raise ValueError("Invalid alternative")
    manifest = json.loads((MODELS / "candidates" / model_id / "manifest.json").read_text())
    parts = manifest["lineup"]
    if (manifest["name"] != model_id or manifest["family"] != "logit"
            or parts["s1"] not in ("icon_seamless", "ecmwf_ifs025", "gfs_seamless")
            or parts != {**SUPPORTED, "s1": parts["s1"]} or lineup.set_id(parts) != model_id):
        raise ValueError("Unsupported live configuration")
    return manifest


def options():
    official = served()
    weather = lineup.words("s1", official["lineup"]["s1"])
    choices = [{"id": "", "label": "Promoted forecast · " + weather, "weather": weather}]
    if not sb.is_configured():
        return choices
    try:
        rows = sb.select(TABLE, {"select": "model_id,lineup", "enabled": "eq.true",
                                 "promoted": "eq.false", "order": "model_id.asc"})
    except Exception:
        logging.getLogger(__name__).warning("Live registry unavailable, showing promoted model only")
        return choices
    for row in rows:
        try:
            parts = candidate(row["model_id"])["lineup"]
            if parts != row["lineup"]:
                continue
            weather = lineup.words("s1", parts["s1"])
            choices.append({"id": row["model_id"], "label": "Alternative · " + weather, "weather": weather})
        except (KeyError, ValueError, OSError, TypeError):
            logging.getLogger(__name__).warning("Skipping unsupported registry entry %s", row.get("model_id"))
    return choices
