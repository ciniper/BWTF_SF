"""Minute coverage from saved watcher evidence. Never query a different project."""
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo('America/Los_Angeles')
MIN_OUTAGE = 5  # consecutive missed minutes, not a daily total


def minute(timestamp):
    return int(datetime.fromisoformat(timestamp.replace('Z', '+00:00')).timestamp() // 60)


def stamp(value):
    return datetime.fromtimestamp(value * 60, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def build_coverage(first, last, now, station_ids, rows, failures, runtime):
    """Return only exceptions. Empty snapshots and disabled jobs are not outage proof."""
    index = {(r['station_id'], r['day']): r for r in rows}
    # Skip the minute still in progress. A complete Pacific day can be 23 or 25 hours.
    stop = int(now.timestamp() // 60)
    def midnight(day):
        return int(datetime.combine(day, time.min, PACIFIC).timestamp() // 60)

    start = midnight(first)
    end = min(midnight(last + timedelta(days=1)), stop)
    misses = {minute(t) for t in failures or []}
    live = bool(runtime)
    # A stale runtime only describes the present. Never project it onto archived days.
    if live and end == stop:
        after = minute(runtime) + 1
        if stop - after >= MIN_OUTAGE:
            misses.update(range(max(start, after), stop))
    intervals = []
    # Use the padded error history to classify a run before clipping at midnight.
    for t in sorted(m for m in misses if m < stop):
        if intervals and intervals[-1][1] == t:
            intervals[-1][1] += 1
        else:
            intervals.append([t, t+1])

    def issue(a, b, kind, missing):
        return dict(start=stamp(a), end=stamp(b), kind=kind, missing=missing)

    common = [issue(max(a,start), min(b,end), 'outage' if b-a >= MIN_OUTAGE else 'degraded',
                    min(b,end)-max(a,start)) for a, b in intervals if max(a,start)<min(b,end)]
    stations = {}
    day = first
    while day <= last:
        a = midnight(day)
        day_key = day.isoformat()
        day += timedelta(days=1)
        b = min(midnight(day), stop)
        if b <= a:
            break
        for sid in station_ids:
            row = index.get((sid, day_key))
            issues = []
            if not row or not row.get('first_seen_at') or not row.get('last_seen_at'):
                issues.append(issue(a, b, 'unknown', None))
            else:
                lo = max(a, minute(row['first_seen_at']))
                hi = min(b, minute(row['last_seen_at'])+1)
                if lo >= hi:
                    issues.append(issue(a, b, 'unknown', None))
                else:
                    for left, right in ((a, lo), (hi, b)):
                        if right > left:
                            issues.append(issue(left, right, 'unknown', None))
                    # Only count completed minutes, including on the current day.
                    ticks = row['ticks'] - int(minute(row['last_seen_at']) >= b)
                    missing = hi - lo - ticks
                    if missing > 0:
                        # Totals alone cannot locate a gap or prove it was continuous.
                        known = sum(max(0, min(hi,y)-max(lo,x)) for x,y in intervals)
                        if missing > known:
                            issues.append(issue(lo, hi, 'incomplete', missing))
            for item in issues:
                history = stations.setdefault(sid, [])
                if (history and item['kind'] == history[-1]['kind'] == 'unknown'
                        and history[-1]['end'] == item['start']):
                    history[-1]['end'] = item['end']
                else:
                    history.append(item)
    return dict(common=common, stations=stations, runtime_available=live,
                errors_available=failures is not None,
                threshold_minutes=MIN_OUTAGE)
