from datetime import datetime, timezone
from unittest.mock import patch
from features.cso_history import color_history as C


def at(s):
    return C.timestamp('2026-11-18T'+s+':00Z')


def row(first, last, state, name='Fort Funston', **extra):
    return dict(first_at=at(first).isoformat(), last_confirmed_at=at(last).isoformat(),
                refreshes=2, beach_status=[dict(name=name, status=state)], **extra)


def spans(rows, start='10:00', end='13:00'):
    return next(t['spans'] for t in C.build_tracks(rows, at(start), at(end)) if t['name']=='Fort Funston')


def test_full_state_sequence_keeps_change_windows_and_no_extrapolation():
    result=spans([row('10:10','10:30','not_sampled'),row('10:45','11:00','safe'),
                  row('11:15','11:30','posted'),row('11:45','12:00','cso')])
    observed=[s for s in result if s['kind']=='observed']
    assert [s['state'] for s in observed]==['not_sampled','safe','posted','cso']
    assert result[0]['kind']=='uncertain' and result[-1]['kind']=='uncertain'
    transition=result[2]
    assert transition['from_state']=='not_sampled' and transition['to_state']=='safe'
    assert transition['start']==C.iso(at('10:30')) and transition['end']==C.iso(at('10:45'))


def test_equal_states_do_not_erase_unobserved_intervals():
    result=spans([row('10:00','10:30','safe'),row('11:00','12:00','safe')])
    assert result[1]['kind']=='uncertain'
    assert result[1]['from_state']==result[1]['to_state']=='safe'


def test_missing_snapshot_and_unknown_state_never_become_green():
    empty=row('10:30','11:00','safe');empty['beach_status']=[]
    result=spans([row('10:00','10:15','not_sampled'),empty,row('11:30','12:00','unexpected')])
    assert [s['state'] for s in result if s['kind']=='observed']==['not_sampled','unknown']
    assert any(s['start']==C.iso(at('10:30')) and s['end']==C.iso(at('11:00')) and s['kind']=='uncertain' for s in result)


def test_range_clips_spans_preserving_actual_observation_times():
    result=spans([row('09:00','11:00','safe'),row('12:00','14:00','cso')])
    assert result[0]['start']==C.iso(at('10:00'))
    assert result[0]['first_observed']==C.iso(at('09:00'))
    assert result[-1]['end']==C.iso(at('13:00'))
    assert result[-1]['last_confirmed']==C.iso(at('14:00'))


def test_single_observation_and_empty_history():
    result=spans([row('11:00','11:00','safe')])
    point=next(s for s in result if s['kind']=='observed')
    assert point['start']==point['end']
    assert spans([])==[dict(kind='uncertain',start=C.iso(at('10:00')),end=C.iso(at('13:00')),from_state=None,to_state=None)]


def test_overlapping_confirmation_does_not_cover_next_state():
    result=spans([row('10:00','12:00','safe'),row('11:00','12:30','posted')])
    assert result[0]['end']==C.iso(at('11:00'))


def test_api_is_bounded_read_only_and_uses_pacific_day():
    now=datetime(2026,11,18,20,tzinfo=timezone.utc)
    with patch.object(C.sb,'is_configured',return_value=True),patch.object(C,'fetch_reads',return_value=[]),patch.object(C,'fetch_snapshots',return_value=[]) as fetch:
        payload,status=C.payload({'start':['2026-11-01'],'end':['2026-11-01']},now)
        assert status==200
        start,end=fetch.call_args.args
        assert (end.astimezone(timezone.utc)-start.astimezone(timezone.utc)).total_seconds()==25*3600
        assert len(payload['tracks'])==20
    with patch.object(C,'fetch_snapshots') as fetch:
        for query in ({'start':['bad']},{'start':['2026-11-18'],'end':['2026-11-01']},{'start':['2024-01-01'],'end':['2026-11-01']}):
            assert C.payload(query,now)[1]==400
        fetch.assert_not_called()


def test_api_unavailability_is_explicit():
    with patch.object(C.sb,'is_configured',return_value=False):
        assert C.payload({})[1]==503
    with patch.object(C.sb,'is_configured',return_value=True),patch.object(C,'fetch_reads',return_value=[]),patch.object(C,'fetch_snapshots',side_effect=C.RequestException('offline')):
        assert C.payload({})[1]==503


def test_fetch_reads_projected_fields_and_boundary_snapshots():
    with patch.object(C.sb,'select',side_effect=[[{'id':1}],[{'id':2}],[{'id':3}]]) as select:
        assert C.fetch_snapshots(at('10:00'),at('13:00'))==[{'id':1},{'id':2},{'id':3}]
        assert select.call_count==3
        for call in select.call_args_list:
            assert call.args[0]=='forecast_changes'
            assert 'beach_status:snapshot->beach_status' in call.args[1]['select']
            assert 'snapshot,' not in call.args[1]['select']


def read(when, color=None, **flags):
    sid = C.BY_NAME['Fort Funston']
    return {'observed_at': C.iso(at(when)), 'states': {
        sid: {'state': {'present': True, 's_color': color, **flags}}}}


def history(reads, snapshots):
    with patch.object(C.sb, 'is_configured', return_value=True), \
         patch.object(C, 'fetch_reads', return_value=reads), \
         patch.object(C, 'fetch_snapshots', return_value=snapshots):
        result, status = C.payload({}, at('14:00'))
    assert status == 200
    return result, next(t['spans'] for t in result['tracks'] if t['name'] == 'Fort Funston')


def test_collector_handover_and_missed_checks():
    result, track = history([read('10:30', 'W'), read('11:00', 'W'), read('12:00', 'W'),
                             read('12:30'), read('13:00', present=False), read('13:30', 'R')],
                            [row('09:00', '10:00', 'safe'), row('10:30', '14:00', 'cso')])
    assert result['source'] == 'mixed' and len(result['checkpoints']) == 6
    observed = [s for s in track if s['kind'] == 'observed']
    assert [s['state'] for s in observed] == ['safe', 'not_sampled', 'not_sampled', 'safe', 'posted']
    assert observed[1]['refreshes'] == 2 and observed[1]['source'] == 'feed_color_reads'
    assert any(s['kind'] == 'uncertain' and s['start'] == C.iso(at('11:00'))
               and s['end'] == C.iso(at('12:00')) for s in track)


def test_map_precedence_and_unknown_codes():
    assert C.map_state({'s_color':'W','posted':'x','p_color':'R'}, None) == 'posted'
    assert C.map_state({'s_color':'Y','posted':'x','p_color':'R'}, None) == 'not_sampled'
    assert C.map_state({'s_color':'R'}, 'discharge') == 'cso'
    assert C.map_state({'s_color':'unexpected'}, None) == 'unknown'
    assert C.map_state({}, None) == 'unknown'


def test_archive_failure_does_not_erase_available_history():
    with patch.object(C.sb, 'is_configured', return_value=True):
        with patch.object(C,'fetch_reads',side_effect=C.sb.SupabaseError('missing table')), \
             patch.object(C,'fetch_snapshots',return_value=[row('09:00','10:00','safe')]):
            assert C.payload({}, at('14:00'))[0]['source'] == 'forecast_changes'
        with patch.object(C,'fetch_reads',return_value=[read('11:30')]), \
             patch.object(C,'fetch_snapshots',side_effect=C.RequestException('offline')):
            assert C.payload({}, at('14:00'))[0]['source'] == 'feed_color_reads'


def test_collector_paging_and_adjacent_checks():
    page = [read('11:00')] * 500
    with patch.object(C.sb, 'select', side_effect=[[read('09:30')], page, [read('12:30')], [read('13:30')]]) as select:
        reads = C.fetch_reads(at('10:00'), at('13:00'))
        assert len(reads) == 503
        assert select.call_args_list[2].args[1]['offset'] == '500'
        assert reads[0] == read('09:30') and reads[-1] == read('13:30')


def test_transition_checks_require_recent_present_collector_observations():
    reads = [read('10:00', 'G'), read('10:45', 'R'), read('11:31', 'W'),
             read('12:00', present=False), read('12:30', 'W'), read('13:00', 'unexpected')]
    track = next(t for t in C.build_tracks([], at('10:20'), at('13:10'), reads)
                 if t['name'] == 'Fort Funston')
    gaps = [s for s in track['spans'] if 'check_start' in s]
    assert [(s['check_start'], s['check_end']) for s in gaps] == [(C.iso(at('10:00')), C.iso(at('10:45')))]
    assert gaps[0]['start'] == C.iso(at('10:20'))


def test_clipping_does_not_shorten_an_outage_or_extend_a_stale_tail():
    for reads in ([read('10:00', 'W'), read('11:00', 'W')], [read('10:00', 'W')]):
        tracks = C.build_tracks([], at('10:40'), at('10:55'), reads)
        assert not any('check_start' in s for t in tracks for s in t['spans'])


def test_precollector_inference_is_independent_of_later_checkpoint():
    from features.cso_history.timeline import attach_status

    def states(reads):
        with patch.object(C.sb, 'is_configured', return_value=True), \
             patch.object(C, 'fetch_reads', side_effect=reads if isinstance(reads, Exception) else None,
                          return_value=reads), patch.object(C, 'fetch_snapshots', return_value=[]):
            colors, status = C.payload({'start':['2026-11-17'],'end':['2026-11-17']},at('14:00'))
        assert status == 200
        data = dict(stations=[dict(station_id=sid, windows=[]) for sid in C.NAMES],
                    coverage=dict(errors_available=True,common=[],stations={}),note=None,
                    watcher_failures=[],monitoring_since='2026-08-16T10:00:00Z')
        attach_status(data, colors, C.timestamp(colors['end']))
        return {s['station_id'] for s in data['stations'] if any(
            t.get('state') == 'safe' and t['kind'] == 'inferred' for t in s['timeline'])}

    expected = set(C.NAMES) - {'4601','4603','4606'}
    assert len(expected) == 17
    assert states([]) == states([read('12:00')]) == expected
    assert states(C.sb.SupabaseError('GET feed_color_reads -> 404: PGRST205')) == expected
    assert not states(C.RequestException('temporary failure'))
    assert not states([dict(read('12:00'), observed_at='2026-11-16T12:00:00Z')])


def test_same_display_color_survives_attribute_changes_but_not_missing_reads():
    cases = [
        ('cso', read('11:42', 'G', cso='active'), read('12:13', 'R', cso='active')),
        ('posted', read('11:42', 'R'), read('12:13', 'R', posted='yes')),
        ('safe', read('11:42', 'G'), read('12:13', None)),
        ('not_sampled', read('11:42', 'W'), read('12:13', 'Y')),
    ]
    for state, left, right in cases:
        result, track = history([left, right], [])
        span, = [s for s in track if s['kind'] == 'observed']
        assert span['state'] == state and span['refreshes'] == 2
        assert [span['start'], span['end']] == result['checkpoints']
        for middle in (read('12:00', present=False), read('12:00', 'unexpected')):
            _, split = history([left, middle, right], [])
            assert len([s for s in split if s.get('state') == state]) == 2
    _, late = history([read('11:00', 'G', cso='active'), read('11:46', 'R', cso='active')], [])
    assert len([s for s in late if s.get('state') == 'cso']) == 2
