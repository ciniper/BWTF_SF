"""Map observations from the color collector and earlier forecast snapshots."""
from shared.cso_mapping import effective_cso
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from requests.exceptions import RequestException
from shared import supabase as sb
from shared.stations import STATIONS
from .ranges import selected_days

PACIFIC = ZoneInfo('America/Los_Angeles')
STATES = {'safe', 'not_sampled', 'posted', 'cso', 'unknown'}
MAX_CHECK_INTERVAL = timedelta(minutes=45)
NAMES = {s.sfpuc_id: s.sfpuc_name for s in STATIONS.values()}
BY_NAME = {name: sid for sid, name in NAMES.items()}
BY_SOURCE = {sid: s.sfpuc_id for sid, s in STATIONS.items()}


def timestamp(value):
    if not value:
        return None
    try:
        result = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result
    except ValueError:
        return None


def iso(value):
    return value.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


def fetch_snapshots(start, end):
    """Include one snapshot on either side to bound edge transitions honestly."""
    select = 'id,first_at,last_confirmed_at,refreshes,beach_status:snapshot->beach_status'
    before = sb.select('forecast_changes', {'select': select, 'first_at': 'lt.' + iso(start),
                                          'order': 'first_at.desc,id.desc', 'limit': '1'})
    rows = []
    while True:
        page = sb.select('forecast_changes', {'select': select,
                         'and': f'(first_at.gte.{iso(start)},first_at.lt.{iso(end)})',
                         'order': 'first_at.asc,id.asc', 'offset': str(len(rows)), 'limit': '500'})
        rows.extend(page)
        if len(page) < 500:
            break
    after = sb.select('forecast_changes', {'select': select, 'first_at': 'gte.' + iso(end),
                                         'order': 'first_at.asc,id.asc', 'limit': '1'})
    return before + rows + after


def fetch_reads(start, end):
    """Include adjacent checkpoints to bound changes at either edge."""
    fields = {'select': 'observed_at,states'}
    rows = sb.select('feed_color_reads', {**fields, 'observed_at': 'lt.' + iso(start),
                                         'order': 'observed_at.desc,response_id.desc', 'limit': '1'})
    offset = 0
    while True:
        page = sb.select('feed_color_reads', {
            **fields, 'and': f'(observed_at.gte.{iso(start)},observed_at.lt.{iso(end)})',
            'order': 'observed_at.asc,response_id.asc', 'offset': str(offset), 'limit': '500'})
        rows.extend(page)
        if len(page) < 500:
            break
        offset += len(page)
    return rows + sb.select('feed_color_reads', {**fields, 'observed_at': 'gte.' + iso(end),
                                                'order': 'observed_at.asc,response_id.asc', 'limit': '1'})


def map_state(raw, cso):
    # Follow the public map's precedence. A present, unflagged station with
    # explicit null sample color is the normal green case in the live feed.
    if cso:
        return 'cso'
    color = (raw.get('s_color') or '').upper()
    if color == 'R':
        return 'posted'
    if color == 'Y':
        return 'not_sampled'
    if raw.get('posted') and (raw.get('p_color') or '').upper() in ('R', 'G'):
        return 'posted'
    if color == 'W':
        return 'not_sampled'
    if 's_color' in raw and color in ('', 'G') and not raw.get('posted'):
        return 'safe'
    return 'unknown'


def add_reads(by_station, reads):
    for read in reads:
        at = timestamp(read['observed_at'])
        stations = {sid: item['state'] for sid, item in read['states'].items()
                    if item.get('state', {}).get('present') is True}
        payload = [dict(raw, stationid=sid) for sid, raw in stations.items()]
        for sid, observations in by_station.items():
            raw = stations.get(sid)
            state = None
            if raw is not None:
                state = map_state(raw, effective_cso(dict(raw, stationid=sid), payload))
            prior = observations[-1] if observations else None
            # A flag or sample attribute may change without changing the visible
            # color. Preserve the raw checkpoints in storage, join only the display.
            if (prior and prior['source'] == 'feed_color_reads' and prior['state'] == state
                    and (state in ('safe', 'not_sampled', 'posted', 'cso') or prior['raw'] == raw)
                    and at - prior['last'] <= MAX_CHECK_INTERVAL):
                prior['last'] = at
                prior['refreshes'] += 1
            else:
                observations.append(dict(first=at, last=at, state=state, raw=raw,
                                         source='feed_color_reads', refreshes=1))


def build_tracks(rows, start, end, reads=()):
    """Do not carry a color across a gap, before first sighting, or past last confirmation."""
    cutoff = timestamp(reads[0]["observed_at"]) if reads else None
    by_station = {sid: [] for sid in NAMES}
    for row in sorted(rows, key=lambda r: (timestamp(r.get('first_at')) or datetime.min.replace(tzinfo=timezone.utc), r.get('id', 0))):
        first = timestamp(row.get('first_at'))
        last = timestamp(row.get('last_confirmed_at'))
        if first is None or last is None or last < first:
            continue
        if cutoff and first >= cutoff:
            continue
        # A confirmation after handover cannot establish the state just before it.
        crosses = cutoff is not None and last >= cutoff
        if crosses:
            last = first
        # Empty snapshots still break continuity; absence is not a green observation.
        states = {}
        for beach in row.get('beach_status') or []:
            sid = BY_SOURCE.get(beach.get('source')) or BY_NAME.get(beach.get('name'))
            if sid:
                value = beach.get('status')
                states[sid] = value if value in STATES else 'unknown'
        for sid in by_station:
            by_station[sid].append({'first': first, 'last': last, 'state': states.get(sid),
                                   'source': 'forecast_changes',
                                   'refreshes': 1 if crosses else row.get('refreshes', 1)})
    add_reads(by_station, reads)
    tracks = []
    for sid, observations in by_station.items():
        spans = []
        cursor = start
        previous = None

        def gap(a, b, old=None, new=None, index=None):
            a, b = max(a, start), min(b, end)
            if a < b:
                span = {'kind': 'uncertain', 'start': iso(a), 'end': iso(b),
                        'from_state': old, 'to_state': new}
                # Use actual check times, even when the selected day clips the gap.
                if index and old in STATES - {'unknown'}:
                    left = observations[index - 1]
                    right = observations[index] if index < len(observations) else None
                    until = right['first'] if right else end
                    if (left['source'] == 'feed_color_reads'
                            and (right is None or new in STATES - {'unknown'})
                            and timedelta(0) < until - left['last'] <= MAX_CHECK_INTERVAL):
                        span['check_start'] = iso(left['last'])
                        span['check_end'] = iso(until)
                spans.append(span)

        for i, observation in enumerate(observations):
            first, last, state = observation['first'], observation['last'], observation['state']
            # An overlapping or malformed confirmation cannot overwrite the next snapshot.
            if i + 1 < len(observations):
                last = min(last, observations[i + 1]['first'])
            if last < start:
                previous = state
                continue
            if first > end:
                gap(cursor, end, previous, state, i)
                cursor = end
                break
            gap(cursor, first, previous, state, i)
            a, b = max(first, start), min(last, end)
            if a <= b and state is not None:
                spans.append({'kind': 'observed', 'start': iso(a), 'end': iso(b),
                              'state': state, 'source': observation['source'],
                              'first_observed': iso(first),
                              'last_confirmed': iso(last), 'refreshes': observation['refreshes']})
            elif a < b:
                gap(a, b)
            cursor = max(cursor, b)
            previous = state
        gap(cursor, end, previous, None, len(observations))
        tracks.append({'station_id': sid, 'name': NAMES[sid], 'spans': spans})
    return tracks


def payload(query, now=None):
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(PACIFIC).date()
    try:
        first, last = selected_days(query, today)
    except ValueError as exc:
        return {'error': str(exc)}, 400
    if not sb.is_configured():
        return {'error': 'Timestamped map history is unavailable in this environment.'}, 503
    start = datetime.combine(first, time.min, PACIFIC)
    end = min(datetime.combine(last+timedelta(days=1), time.min, PACIFIC), now)
    archive_known = True
    try:
        reads = fetch_reads(start, end)
    except (sb.SupabaseError, RequestException) as exc:
        # A missing pre-installation table is different from a failed read.
        # Keep forecast observations on transient errors, without filling gaps.
        archive_known = isinstance(exc, sb.SupabaseError) and any(
            code in str(exc) for code in ('PGRST205', '42P01'))
        reads = []
    cutoff = timestamp(reads[0]['observed_at']) if reads else end
    rows = []
    if cutoff > start:
        try:
            rows = fetch_snapshots(start, min(cutoff, end))
        except (sb.SupabaseError, RequestException):
            if not any(start <= timestamp(r['observed_at']) < end for r in reads):
                return {'error': 'Timestamped map history is temporarily unavailable.'}, 503
    tracks = build_tracks(rows, start, end, reads)
    sources = sorted({span['source'] for track in tracks for span in track['spans']
                      if span['kind'] == 'observed'})
    return {'start': iso(start), 'end': iso(end), 'tracks': tracks,
            # Without any checkpoints, the entire interval is pre-collector history.
            'forecast_until': iso(min(end, max(start, cutoff))) if archive_known else None,
            'source': 'mixed' if len(sources) > 1 else next(iter(sources), None),
            'checkpoints': [r['observed_at'] for r in reads if start <= timestamp(r['observed_at']) < end]}, 200
