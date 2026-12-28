"""Compose one display sequence per station. Never change the saved observations."""
from datetime import timedelta

from .color_history import iso, timestamp

QUIET = {'safe', 'not_sampled'}
WARNINGS = {'posted', 'cso'}
# Historical assumption only: exclude Fort Funston, Vicente and Pacheco.
GREEN_SITES = {str(i) for i in range(4601, 4621)} - {'4601', '4603', '4606'}


def _archive(spans, cutoff):
    """Older empty snapshots can divide one gray gap into several intervals."""
    i = 0
    while i < len(spans):
        first = spans[i]
        i += 1
        if cutoff and first.get('from_state') == 'not_sampled':
            last = first
            j = i
            while (not last.get('to_state') and j < len(spans)
                   and spans[j]['kind'] == 'uncertain' and not spans[j].get('from_state')
                   and spans[j]['start'] == last['end']):
                last = spans[j]
                j += 1
            if last.get('to_state') == 'not_sampled' and timestamp(last['end']) <= cutoff:
                yield dict(kind='inferred', state='not_sampled', start=first['start'], end=last['end'])
                i = j
                continue
        yield first


def _watcher_segments(windows, stop):
    for index, window in enumerate(windows):
        parts = window['segments']
        for i, part in enumerate(parts):
            last = i == len(parts)-1
            end = window['end'] if last else parts[i+1]['start']
            if not end:
                end = iso(stop if window['ongoing'] or window.get('through_end')
                          else min(stop, timestamp(part['start']) + timedelta(minutes=45)))
            if timestamp(part['start']) < timestamp(end):
                yield dict(kind='watcher', state=part['status'], start=part['start'],
                           end=end, window=index, last=last)


def _matches(window, at, state):
    if not window or not state or (window['end'] and at >= timestamp(window['end'])):
        return False
    return next((s['status'] for s in reversed(window['segments'])
                 if timestamp(s['start']) <= at), None) == state


def _between_checks(span, left, right, opened, cleared, failures):
    """Only infer from an adjacent check. A placeholder is never a clearance."""
    a, b = timestamp(span['check_start']), timestamp(span['check_end'])
    if any(a <= t <= b for t in failures):
        return None
    old, new = span['from_state'], span['to_state']
    if opened and cleared:
        return None
    if opened and old in QUIET and left == timestamp(span['start']):
        if (new is None or _matches(opened, b, new) or
                (new in QUIET and opened['end_recorded'] and timestamp(opened['end']) <= b)):
            return old
    elif cleared and new in QUIET and right == timestamp(span['end']):
        if _matches(cleared, a, old) or (old in QUIET and timestamp(cleared['start']) >= a):
            return new
    elif not opened and not cleared and old in QUIET and new in QUIET:
        if left == timestamp(span['start']) and right == timestamp(span['end']):
            return old
    return None


def _uncovered(spans, warnings):
    """Subtract watcher intervals from map observations, retaining single checks."""
    i = 0
    for span in spans:
        a, b = timestamp(span['start']), timestamp(span['end'])
        while i < len(warnings) and warnings[i][1] <= a:
            i += 1
        if a == b:
            if i == len(warnings) or warnings[i][0] > a:
                yield span, a, b
            continue
        j = i
        while j < len(warnings) and warnings[j][0] < b:
            start, end = warnings[j]
            if a < start:
                yield span, a, start
            a = max(a, end)
            j += 1
        if a < b:
            yield span, a, b


def compose(station, spans, stop, since, cutoff, failures, blocks):
    windows = station['windows']
    opens = {timestamp(w['start']): w for w in windows if not w.get('carried')}
    clears = {timestamp(w['end']): w for w in windows if w['end_recorded']}
    result = list(_watcher_segments(windows, stop))
    warnings = [(timestamp(s['start']), timestamp(s['end'])) for s in result]
    infer = failures is not None
    historical = infer and station['station_id'] in GREEN_SITES and since and cutoff
    for s, a, b in _uncovered(_archive(spans, cutoff if infer else None), warnings):
        state = None
        if s['kind'] == 'inferred':
            state = s['state']
        elif infer and s.get('check_start'):
            state = _between_checks(s, a, b, opens.get(b), clears.get(a), failures)
        elif (historical and s['kind'] == 'uncertain' and
              {s['from_state'], s['to_state']} <= {None, 'safe'} and max(since, a) < min(cutoff, b)):
            if a < since:
                result.append(dict(s, start=iso(a), end=iso(since)))
            if b > cutoff:
                result.append(dict(s, start=iso(cutoff), end=iso(b)))
            a, b, state = max(since, a), min(cutoff, b), 'safe'
        if not state:
            result.append(dict(s, start=iso(a), end=iso(b)))
            continue
        # Interrupt only the unsupported portion. Preserve confirmed observations.
        for x, y in blocks:
            if x >= b:
                break
            if y <= a:
                continue
            if a < x:
                result.append(dict(kind='inferred', state=state, start=iso(a), end=iso(x)))
            result.append(dict(kind='uncertain', coverageGap=True, start=iso(max(x,a)), end=iso(min(b,y))))
            a = max(a, y)
            if a >= b:
                break
        if a < b:
            result.append(dict(kind='inferred', state=state, start=iso(a), end=iso(b)))
    return sorted(result, key=lambda s: timestamp(s['start']))


def attach_status(data, colors, stop):
    tracks = {t['station_id']: t['spans'] for t in colors.get('tracks', [])}
    coverage = data['coverage']
    failures = None
    if coverage and coverage['errors_available'] and not data['note']:
        failures = [timestamp(t) for t in data['watcher_failures']]
    for station in data['stations']:
        sid = station['station_id']
        issues = coverage['common'] + coverage['stations'].get(sid, []) if coverage else []
        blocks = sorted((timestamp(g['start']), timestamp(g['end'])) for g in issues
                        if g['kind'] != 'incomplete')
        station['timeline'] = compose(station, tracks.get(sid, []), stop, timestamp(data['monitoring_since']),
                                      timestamp(colors.get('forecast_until')), failures, blocks)
    data['has_warnings'] = any(s.get('state') in WARNINGS for st in data['stations'] for s in st['timeline'])
    data['color_source'] = colors.get('source')
    data['color_error'] = colors.get('error')
