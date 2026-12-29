"""Offline checks for Open-Meteo rate-limit visibility and redaction."""
import json
import sys
from datetime import date
from pathlib import Path
from threading import Lock
from unittest import TestCase
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from features.forecast import live_dashboard as ld
from features.learn import collect
from shared import open_meteo as om

check = TestCase()


def limited(reason, wait="60"):
    response = ld.requests.Response()
    response.status_code = 429
    response.url = "https://api.open-meteo.com/v1/forecast?apikey=private-url"
    response._content = json.dumps({"reason": reason, "other": "private-body"}).encode()
    if wait is not None:
        response.headers["Retry-After"] = wait
    return response


def test_limit_categories_and_untrusted_responses():
    for reason, kind in [
        ("Too many concurrent requests.", "concurrent"),
        ("Minutely API request limit exceeded. Please retry in one minute.", "minute"),
        ("Hourly API request limit exceeded.", "hour"),
        ("Daily API request limit exceeded. Please try again tomorrow.", "day"),
        ("unrecognized", "unknown"), (None, "unknown"), (42, "unknown"),
    ]:
        assert om.limit_reason(limited(reason)) == kind
    for body in (b"[]", b"<html>busy", b"", b" " * 4096 + b'{"reason":"daily limit"}'):
        response = limited("", None)
        response._content = body
        fields = om.limit_fields(response, "live")
        assert "limit=unknown retry_after_s=absent" in fields
    assert "retry_after_s=invalid" in om.limit_fields(limited("", "private-header"), "live")


def test_live_limit_logged_once_without_exposing_provider_data():
    live = ld.LiveData.__new__(ld.LiveData)
    live.lock = Lock()
    live._fetch_sfpuc = Mock(return_value=[])
    failure = limited("Daily API request limit exceeded.\nprivate-reason")
    with patch.dict(ld.os.environ, VERCEL_ENV="preview", VERCEL_REGION="iad1"), \
         patch.object(ld.requests, "get", return_value=failure) as get, \
         patch.object(ld.traceback, "print_exc") as trace, check.assertLogs(level="WARNING") as log:
        live.refresh()
    get.assert_called_once()
    trace.assert_not_called()
    assert len(log.output) == 1
    line = log.output[0]
    assert "model=icon_seamless attempt=1 status=429" in line
    assert "retry_in_s=none source=live limit=day retry_after_s=60 env=preview region=iad1" in line
    assert "private" not in line + live.error


def test_alternative_limit_recovery_and_other_sources():
    failure = limited("Too many concurrent requests.", "2")
    params = {**ld.METEO_PARAMS, "models": "ecmwf_ifs025"}
    ok = Mock()
    ok.json.return_value = {"hourly": {}}
    with patch.object(ld.requests, "get", side_effect=[failure, ok, failure, failure, failure]), \
         patch.object(ld.time, "sleep") as sleep, check.assertLogs(level="WARNING") as log:
        assert ld.fetch_hourly_weather(params) == {"hourly": {}}
        sleep.assert_called_once()
        result = ld.LiveData.__new__(ld.LiveData).get_historical("2025-01-01")
        assert "private" not in result["error"]
        for fetch in (collect.fetch_weather, collect.fetch_marine):
            with check.assertRaises(ld.requests.HTTPError):
                fetch(37, -122, date(2026, 1, 1))
    assert len(log.output) == 4
    assert "model=ecmwf_ifs025" in log.output[0]
    for line, source in zip(log.output, ("live", "historical", "learn_weather", "learn_marine")):
        assert f"source={source} limit=concurrent retry_after_s=2" in line
        assert "private" not in line


def test_failures_without_provider_reason_keep_original_retry_behavior():
    response = limited("ignored", "private-header")
    response._content = b"not json"
    with patch.object(ld.requests, "get", return_value=response), patch.object(ld.time, "sleep") as sleep, \
         patch.object(ld.random, "uniform", return_value=0.25), check.assertLogs(level="WARNING") as log, \
         check.assertRaises(ld.requests.HTTPError):
        ld.fetch_hourly_weather(ld.METEO_PARAMS)
    sleep.assert_called_once_with(2.25)
    assert len(log.output) == 2
    assert "attempt=1" in log.output[0] and "retry_in_s=2.25" in log.output[0]
    assert "attempt=2" in log.output[1] and "retry_in_s=none" in log.output[1]
    assert all("limit=unknown retry_after_s=invalid" in line and "private" not in line for line in log.output)


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
