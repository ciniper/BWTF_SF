"""Daily custom ranges are bounded, inclusive, and do not fetch invalid windows."""
from datetime import date
from unittest.mock import patch
from app.wsgi import app
from features.cso_history import page as P


def render(query):
    with app.test_request_context(), patch.object(P.sb, "is_configured", return_value=True), patch.object(P, "_fetch_daily_colors", return_value=[]) as fetch:
        status, _, body = P.handle_daily_colors(query, b"")
    return status, body.decode(), fetch


def test_custom_range_includes_both_dates_across_dst():
    status, html, fetch = render({"start": ["2026-10-31"], "end": ["2026-11-02"]})
    assert status == 200
    fetch.assert_called_once_with(date(2026, 10, 31), date(2026, 11, 2))
    assert 'value="2026-10-31"' in html and 'value="2026-11-02"' in html


def test_invalid_or_unbounded_dates_fall_back_with_an_explanation():
    for query in ({"start": ["bad"], "end": ["2026-11-02"]},
                  {"start": ["2026-11-02"], "end": ["2026-10-31"]},
                  {"start": ["2024-01-01"], "end": ["2026-11-02"]},
                  {"start": ["2999-01-01"], "end": ["2999-01-02"]}):
        status, html, fetch = render(query)
        assert status == 200 and 'role="alert"' in html
        first, last = fetch.call_args.args
        assert (last-first).days == 29


def test_sources_available_even_when_history_is_unavailable():
    with app.test_request_context(), patch.object(P.sb, "is_configured", return_value=False):
        for handler in (P.handle_page, P.handle_daily_colors):
            status, _, body = handler({}, b"")
            assert status == 200
            html = body.decode()
            for endpoint in ("getBeaches", "getCSV", "/cso-history/api/events"):
                assert endpoint in html
            assert 'A posting change alone does not establish a new sample.' in html


def test_daily_api_joins_by_station_id_and_preserves_gaps():
    import json
    rows = [
        {"station_id": "4613", "station_name": "Aquatic Park", "day": "2026-10-31", "status_last": "ok", "sample_color": "W"},
        {"station_id": "4613", "station_name": "Aquatic Park", "day": "2026-11-01", "status_last": "ok", "sample_color": "G"},
        {"station_id": "4613", "station_name": "Aquatic Park", "day": "2026-11-02", "status_last": "posted", "sample_color": "R"},
    ]
    with patch.object(P.sb, "is_configured", return_value=True), patch.object(P, "_fetch_daily_colors", return_value=rows) as fetch:
        with app.test_client() as client:
            response = client.get('/cso-history/api/daily-colors?start=2026-10-31&end=2026-11-03')
    assert response.status_code == 200
    fetch.assert_called_once_with(date(2026, 10, 31), date(2026, 11, 3))
    payload = response.get_json()
    track = next(t for t in payload['tracks'] if t['station_id'] == '4613')
    assert [(r['color'], r['days']) for r in track['runs']] == [('gray', 1), ('green', 1), (None, 2)]
    assert track['runs'][-1]['end'] == '2026-11-03'


def test_daily_api_rejects_bad_ranges_before_any_read():
    with patch.object(P, "_fetch_daily_colors") as fetch:
        for query in ({'start': ['bad']}, {'start': ['2026-11-03'], 'end': ['2026-11-01']},
                      {'start': ['2024-01-01'], 'end': ['2026-11-01']},
                      {'end': ['2999-01-01']}):
            assert P.handle_daily_colors_api(query, b'')[0] == 400
    fetch.assert_not_called()


def test_daily_api_unavailable_is_explicit_and_does_not_affect_events():
    with patch.object(P.sb, 'is_configured', return_value=False):
        assert P.handle_daily_colors_api({}, b'')[0] == 503
        assert P.handle_events({}, b'')[0] == 200
    with patch.object(P.sb, 'is_configured', return_value=True), patch.object(P, '_fetch_daily_colors', side_effect=P.RequestException('offline')):
        assert P.handle_daily_colors_api({}, b'')[0] == 503


def test_event_dates_bound_every_layer_and_include_earlier_arrivals():
    def select(table, params):
        if table == 'watcher_config':
            return [{'value': 'off'}]
        if table == 'watcher_errors':
            assert params['and'] == '(at.gte.2026-11-01T06:15:00Z,at.lte.2026-11-02T08:45:00Z)'
            return []
        if table == 'alert_log':
            if params['select'] == 'created_at':
                return []
            assert params['and'] == '(created_at.gte.2026-11-01T07:00:00Z,created_at.lt.2026-11-02T08:00:00Z)'
            return [{'created_at':'2026-11-01T12:00:00Z', 'transitions':[
                {'station_id':'4601','from':'posted','to':'ok'}]}]
        if table == 'feed_station_days':
            assert params['and'] == '(day.gte.2026-10-31,day.lte.2026-11-01)'
            return [{'day':'2026-10-31','station_id':'4601','status_last':'posted',
                     'last_seen_at':'2026-11-01T06:59:00Z'}]
        if params.get('sample_date') == 'lt.2026-11-01':
            assert params['select'] in ('station_id,sample_date', 'source_code,sample_date')
            return []
        if 'or' in params:
            assert 'sample_date.gte.2026-11-01,sample_date.lt.2026-11-02' in params['or']
        else:
            assert params['sample_date'] == 'in.(2026-10-30)'
        if table == 'samples':
            if 'or' in params:
                assert 'source.eq.refresh,first_seen_at.gte.' in params['or']
                assert 'first_seen_at.lt.' not in params['or']
            return [{'station_id':'OCEAN#22_SL','sample_date':'2026-10-30','source':'refresh',
                     'first_seen_at':'2026-11-03T13:00:00Z','exceeds':False}]
        return []

    with patch.object(P.sb,'is_configured',return_value=True), patch.object(P.sb,'select',side_effect=select), \
         patch('requests.sessions.Session.request',side_effect=AssertionError('unexpected upstream request')):
        data = app.test_client().get('/cso-history/api/events?start=2026-11-01&end=2026-11-01').get_json()
    assert data['samples']['4601'][0]['date'] == '2026-10-30'
    w = data['stations'][0]['windows'][0]
    assert w['carried'] and w['end'] == '2026-11-01T12:00:00Z'


def test_results_after_row_cap_are_grouped_and_not_pending():
    samples = [{'station_id':'OCEAN#22_SL','sample_date':'2026-10-01','source':'refresh',
                'first_seen_at':'2026-10-02T12:00:00Z'}] * 1000
    samples += [{'station_id':'OCEAN#21_SL','sample_date':'2026-10-30','source':'refresh',
                 'first_seen_at':f'2026-10-31T{hour}:00:00Z'} for hour in (11,12,13)]
    def select(table, params):
        if table == 'samples':
            offset = int(params['offset'])
            return samples[offset:offset+int(params['limit'])]
        if table == 'feed_sample_dates':
            return [{'station_id':'4603','sample_date':'2026-10-30','first_seen_at':'2026-10-30T13:00:00Z'}]
        return []
    with patch.object(P.sb,'is_configured',return_value=True), patch.object(P.sb,'select',side_effect=select):
        data = app.test_client().get('/cso-history/api/events?start=2026-10-01&end=2026-10-31').get_json()
    entry, = data['samples']['4603']
    assert entry['n'] == 3 and entry['first_seen'] == '2026-10-31T11:00:00Z'
    assert not entry.get('pending') and data['sample_lag']['map']['pending'] == 0


def test_invalid_event_dates_do_not_read_database():
    with patch.object(P.sb,'select') as select:
        for q in ('start=bad','start=2026-01-02&end=2026-01-01','start=2023-01-01&end=2025-01-01'):
            for route in ('status', 'samples', 'events', 'daily-colors', 'color-history'):
                assert app.test_client().get('/cso-history/api/'+route+'?'+q).status_code == 400
        select.assert_not_called()


def test_watcher_error_lookup_only_exposes_times_and_fails_closed():
    def select(table, params):
        if table == 'watcher_errors':
            assert params['select'] == 'at'
            assert params['kind'] == 'in.(http,fetch,harvest,issue)'
            return [{'at': '2026-10-31T22:10:00Z'}]
        return []

    url = '/cso-history/api/events?start=2026-10-31&end=2026-10-31'
    with patch.object(P.sb, 'is_configured', return_value=True), patch.object(P.sb, 'select', side_effect=select):
        assert app.test_client().get(url).get_json()['watcher_failures'] == ['2026-10-31T22:10:00Z']
        with patch.object(P, '_watcher_failures', side_effect=P.RequestException('offline')):
            assert app.test_client().get(url).get_json()['watcher_failures'] is None


def test_open_waits_survive_range_start_and_completed_waits_drop_out():
    old = '2026-10-12'
    observed = '2026-10-13T19:00:00Z'
    feed = [dict(station_id=s, sample_date=old, first_seen_at=observed) for s in ('4601','4603')]
    # A third station is first seen only after the requested range.
    feed.append(dict(station_id='4604', sample_date=old, first_seen_at='2026-10-21T19:00:00Z'))
    csv = [dict(source_code='OCEAN#21_SL', sample_date=old, observed_at=observed,
                analyte='EC', value_raw='10', observation_kind='appeared')]
    published = [dict(station_id='OCEAN#22_SL', sample_date=old, source='refresh',
                      first_seen_at='2026-10-14T13:00:00Z')]

    def select(table, params):
        if 'or' in params:
            return []
        rows = {'samples': published, 'feed_sample_dates':feed,
                'sfpuc_getcsv_observations':csv}[table]
        if params['sample_date'] == 'lt.2026-10-18':
            assert params.get('observed_at',params.get('first_seen_at')) == 'lt.2026-10-18T07:00:00Z'
            return rows[:2]
        assert params['sample_date'] == 'in.(2026-10-12)'
        return rows

    with patch.object(P.sb,'is_configured',return_value=True), patch.object(P.sb,'select',side_effect=select):
        url = '/cso-history/api/samples?start=2026-10-18&end=2026-10-18'
        for feeds in (feed[:], []):
            feed[:] = feeds
            with patch.object(P, 'assign_lanes', wraps=P.assign_lanes) as lanes:
                data = app.test_client().get(url).get_json()
                assert data['sample_note'] is None
                assert set(data['samples']) == {'4603'}
                wait, = data['samples']['4603']
                assert wait['date'] == old and wait['pending'] and wait['lane'] == 0
                lanes.assert_called_once()
