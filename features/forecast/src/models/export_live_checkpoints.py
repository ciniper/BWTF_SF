"""Read-only comparison export. Each file matches the T0 grader's one-model, one-slot shape.

Run with --output DIR and optionally --slot 0, 6, 12 or 18 and --model MODEL_ID.
The official as-served grade continues to use grade_prospective.py --export.
"""
import argparse
import csv
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import grade_prospective as grade
from shared import supabase as sb


def export(output: Path, slot: int, model: str | None = None):
    if slot not in (0, 6, 12, 18) or (model is not None and not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,119}", model)):
        raise ValueError("Invalid slot or model")
    if not sb.is_configured():
        raise SystemExit("Supabase is not configured")
    query = {"select": "forecast_date,model_id,was_promoted,generated_at,snapshot",
             "forecast_date": f"gte.{grade.t0_start().isoformat()}", "slot_hour": f"eq.{slot}",
             "order": "forecast_date.asc,model_id.asc", "limit": str(grade.PAGE)}
    if model:
        query["model_id"] = "eq." + model
    grouped = {}
    roles = []
    offset = 0
    while True:
        batch = sb.select("forecast_model_checkpoints", {**query, "offset": str(offset)})
        for item in batch:
            key = item["model_id"]
            if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,119}", key):
                raise ValueError("Invalid checkpoint identity")
            rows = grade.snapshot_rows(item["forecast_date"], item["snapshot"], item["generated_at"])
            grouped.setdefault(key, []).extend(rows)
            roles.append({k: item[k] for k in ("forecast_date", "model_id", "was_promoted", "generated_at")})
        if len(batch) < grade.PAGE:
            break
        offset += len(batch)
    # Keep historical promotion status outside the grader's fixed columns.
    dest = output / f"slot-{slot:02d}"
    dest.mkdir(parents=True, exist_ok=False)
    for key, rows in grouped.items():
        with (dest / f"{key}.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=grade.COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
    with (dest / "_roles.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("forecast_date", "model_id", "was_promoted", "generated_at"))
        writer.writeheader()
        writer.writerows(roles)
    return dest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--slot", type=int, choices=(0, 6, 12, 18), default=0)
    parser.add_argument("--model")
    args = parser.parse_args()
    print(export(args.output, args.slot, args.model))
