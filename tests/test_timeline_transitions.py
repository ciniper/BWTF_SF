from datetime import datetime, timedelta, timezone

from features.cso_history.timeline import attach_status, iso


def at(n):
    return datetime(2026, 10, 1, tzinfo=timezone.utc) + timedelta(minutes=n)


def gap(old, new):
    return dict(kind='uncertain', from_state=old, to_state=new, start=iso(at(0)), end=iso(at(30)),
                check_start=iso(at(0)), check_end=iso(at(30)))


def warning(a, b, status='posted', **kwargs):
    return dict(start=iso(at(a)), end=iso(at(b)), end_recorded=True,
                segments=[dict(start=iso(at(a)), status=status)]) | kwargs


def run(span, windows=(), failures=(), sid='4601', common=(), stations=None):
    station = dict(station_id=sid, windows=windows)
    coverage = dict(errors_available=failures is not None, common=list(common), stations=stations or {})
    data = dict(stations=[station], coverage=coverage, watcher_failures=failures, note=None,
                monitoring_since=iso(at(-120)))
    attach_status(data, dict(tracks=[dict(station_id=sid, spans=[span])], forecast_until=iso(at(-60))), at(90))
    assert data['has_warnings'] == bool(windows or span.get('state') in ('posted','cso'))
    return [s for s in station['timeline'] if s['kind'] != 'watcher']


def test_all_stations_align_to_watcher_edges():
    for sid in range(4601,4621):
        for color in ('safe','not_sampled'):
            for flag in ('posted','cso'):
                before, = run(gap(color,flag), [warning(19,90,flag)], sid=str(sid))
                after, = run(gap(flag,color), [warning(-90,24,flag)], sid=str(sid))
                assert before == dict(kind='inferred', state=color, start=iso(at(0)), end=iso(at(19)))
                assert after == dict(kind='inferred', state=color, start=iso(at(24)), end=iso(at(30)))


def test_onset_delayed_clearance_and_multiple_warnings():
    assert run(gap('safe',None),[warning(5,60)])[0]['state'] == 'safe'
    assert run(gap('posted',None),[warning(-10,5)])[0]['kind'] == 'uncertain'
    assert run(gap('safe','not_sampled'))[0]['state'] == 'safe'
    assert [s['state'] for s in run(gap('safe','not_sampled'),[warning(8,15)])] == ['safe','not_sampled']
    assert run(gap('safe','safe'),[warning(3,7),warning(12,22)])[1]['kind'] == 'uncertain'


def test_conflicts_missing_history_and_synthetic_edges_stay_uncertain():
    w = warning(-5,12)
    s = gap('posted','safe')
    for errors in (None,[iso(at(9))]):
        assert run(s,[w],errors)[0]['kind'] == 'uncertain'
    for window in (warning(-5,12,end_recorded=False),warning(-5,12,'cso')):
        assert run(s,[window])[0]['kind'] == 'uncertain'
    assert run(dict(s,check_start=None),[w])[0]['kind'] == 'uncertain'
    assert run(dict(gap('not_sampled','not_sampled'),check_start=None))[0]['kind'] == 'uncertain'
    assert run(gap('safe','posted'),[warning(8,60,carried=True)])[0]['kind'] == 'uncertain'


def test_timed_blocks_and_map_only_warnings():
    g = gap('safe','posted')
    w = [warning(19,50)]
    issue = dict(kind='unknown',start=iso(at(5)),end=iso(at(10)))
    assert [s['kind'] for s in run(g,w,stations={'4601':[issue]})] == ['inferred','uncertain','inferred']
    for stations in ({'4602':[issue]}, {'4601':[dict(issue,kind='incomplete',missing=34)]}):
        assert run(g,w,stations=stations)[0]['kind'] == 'inferred'
    for state in ('posted','safe','cso'):
        obs = dict(kind='observed',state=state,start=iso(at(0)),end=iso(at(15)))
        assert run(obs,common=[issue]) == [obs]
