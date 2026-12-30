"""vercel.json stays deployable: Vercel's schema caps a function's excludeFiles glob at 256 characters (a longer one
fails the whole deployment), and the offline-only forecast data stays out of the app function's bundle.
Run: venv/bin/python tests/test_vercel_config.py
"""
from __future__ import annotations

import fnmatch
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "vercel.json").read_text())


def test_exclude_files_fits_vercels_schema():
    for name, fn in CONFIG["functions"].items():
        for key in ("excludeFiles", "includeFiles"):
            assert len(fn.get(key, "")) <= 256, f"{name}.{key} is {len(fn[key])} characters; Vercel's limit is 256"


def test_the_skip_rule_compares_with_the_last_deployment():
    """Exercise the configured shell command against an isolated commit history."""
    cmd = CONFIG["ignoreCommand"]
    assert len(cmd) <= 256, len(cmd)
    with tempfile.TemporaryDirectory() as folder:
        env = {"PATH": os.environ["PATH"], "HOME": folder, "GIT_CONFIG_NOSYSTEM": "1"}

        def git(*args):
            return subprocess.check_output(["git", *args], cwd=folder, env=env, text=True).strip()

        def commit(file):
            path = Path(folder, file)
            path.parent.mkdir(exist_ok=True)
            path.write_text("change")
            git("add", file)
            git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", file)
            return git("rev-parse", "HEAD")

        git("init", "-q")
        base = commit("initial.py")
        app = commit("app.py")
        head = commit("docs/notes.txt")
        for previous, expected in [
            (base, 1),        # An app change earlier in the push must still build.
            (app, 0),         # Only documentation changed since the last deployment.
            ("", 1),          # No previous deployment.
            (head, 1),        # Explicit redeployment of the same commit.
            ("f" * 40, 1),    # A shallow checkout can lack the previous commit.
        ]:
            result = subprocess.run(
                ["sh", "-c", cmd], cwd=folder, capture_output=True, text=True,
                env={**env, "VERCEL_GIT_PREVIOUS_SHA": previous, "VERCEL_GIT_COMMIT_SHA": head},
            )
            assert result.returncode == expected, (previous, result.returncode, result.stderr)


def test_offline_stage_data_is_not_bundled():
    glob = CONFIG["functions"]["app/wsgi.py"]["excludeFiles"]
    assert glob.startswith("{") and glob.endswith("}") and "{" not in glob[1:-1], "one flat brace list"
    parts = glob[1:-1].split(",")
    offline = ["features/forecast/data/models/stages/icon-w38-osplit-lt2-bflags/scores.json",
               "features/forecast/data/models/stages_candidates/_bakeoff/results.json",
               "features/forecast/data/raw/openmeteo_prev_runs_icon_seamless.csv",
               "features/forecast/data/raw/openmeteo_hist_forecast_icon_seamless.csv",
               "features/forecast/data/raw/historical_rain_2011-2015.csv",       # a longer training record's rain
               "features/forecast/data/raw/hourly_rain_openmeteo_2011-2015.csv",
               "features/forecast/data/raw/openmeteo_wind_hourly.csv"]                # the term lab's wind
    served = ["features/forecast/data/models/served.json", "features/forecast/data/raw/openmeteo_forecast_archive.json",
              "features/forecast/data/raw/historical_rain.csv", "features/forecast/data/raw/hourly_rain_openmeteo.csv",
              "reports/2026-10_forecast_stages.html", "features/forecast/src/models/stages_build.py"]
    for f in offline:
        assert any(fnmatch.fnmatch(f, g) for g in parts), f"{f} would be bundled"
    for f in served:
        assert not any(fnmatch.fnmatch(f, g) for g in parts), f"{f} would be left out of the app"


if __name__ == "__main__":
    import traceback
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except Exception as e:  # noqa: BLE001
                failed += 1
                print(f"FAIL {name}: {type(e).__name__}: {e}")
                traceback.print_exc()
    print("ALL PASS" if not failed else f"{failed} FAILED")
    sys.exit(1 if failed else 0)
