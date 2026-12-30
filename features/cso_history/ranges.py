"""Inclusive Pacific calendar dates shared by timeline views and APIs."""
from datetime import date, timedelta


def selected_days(query, today, *, require_both=False):
    try:
        first = date.fromisoformat(query.get("start", ["" if require_both else str(today - timedelta(days=13))])[0])
        last = date.fromisoformat(query.get("end", ["" if require_both else str(today)])[0])
        # The watcher also reads the day before the range.
        if date.min < first <= last <= today and (last - first).days < 366:
            return first, last
    except (ValueError, IndexError):
        pass
    raise ValueError("Choose up to 366 days in order, ending no later than today.")
