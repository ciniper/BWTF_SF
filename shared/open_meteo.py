"""Bounded diagnostics for live Open-Meteo requests. Never log URLs or response text."""
import json
import logging
import os
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime


def retry_after_seconds(value):
    """Normalize delta-seconds or an HTTP date. Preserve absent vs invalid for logs."""
    if value is None:
        return None
    value = value.strip()
    if not value or len(value) > 128:
        return "invalid"
    if value.isascii() and value.isdigit():
        return int(value)
    try:
        return max(0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return "invalid"


def limit_reason(response):
    """Classify only the provider's reason, never arbitrary echoed request fields."""
    try:
        body = json.loads(response.content[:4096])
    except (ValueError, RecursionError):
        return "unknown"
    reason = body.get("reason") if isinstance(body, dict) else None
    if isinstance(reason, str):
        for kind, pattern in (
            ("concurrent", r"\bconcurrent requests\b|\bconcurrency limit\b"),
            ("minute", r"\bminute(?:ly)? (?:api )?(?:request )?limit\b|\bper minute\b"),
            ("hour", r"\bhour(?:ly)? (?:api )?(?:request )?limit\b|\bper hour\b"),
            ("day", r"\b(?:daily|day) (?:api )?(?:request )?limit\b|\bper day\b"),
        ):
            if re.search(pattern, reason, re.I):
                return kind
    return "unknown"


def limit_fields(response, source):
    seconds = retry_after_seconds(response.headers.get("Retry-After"))
    if isinstance(seconds, float):
        seconds = round(seconds, 2)
    wait = "absent" if seconds is None else seconds
    return (f" source={source} limit={limit_reason(response)} retry_after_s={wait}"
            f" env={os.getenv('VERCEL_ENV', 'local')} region={os.getenv('VERCEL_REGION', 'unknown')}")


def log_limit(response, source, model):
    if response.status_code == 429:
        logging.getLogger(__name__).warning("open_meteo model=%s status=429%s", model, limit_fields(response, source))
