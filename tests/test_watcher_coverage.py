from datetime import date, datetime, timezone
from unittest.mock import patch

import pytest

from features.cso_history import page
from features.cso_history.coverage import build_coverage


def coverage(rows, failures=(), runtime=None, cron=None, now='2026-12-25T10:00:00Z'):
    d = date.fromisoformat(rows[0]['day'] if rows else '2026-12-22')
    return build_coverage(d, d, datetime.fromisoformat(now), ['4601'], rows, failures, runtime, cron)


def saved(ticks=1440, first='2026-12-22T08:00:00Z', last='2026-12-23T07:59:00Z'):
    return [dict(station_id='4601',day=first[:10],ticks=ticks,first_seen_at=first,last_seen_at=last)]


def test_disabled_staging_job_and_partial_copy_are_not_outages():
    with patch.object(page.sb, 'select', return_value=[{'value':'off'}]), patch.object(page.sb,'rpc') as rpc:
        assert page._watcher_clock(None, None) == (None, None)
        rpc.assert_not_called()
    assert not coverage(saved())['stations']
    assert coverage([])['stations']['4601'][0]['kind'] == 'unknown'
    partial = coverage(saved(1352,last='2026-12-23T06:31:00Z'))
    assert not partial['common']
    assert partial['stations']['4601'] == [dict(kind='unknown',start='2026-12-23T06:32:00Z',
                                               end='2026-12-23T08:00:00Z', missing=None)]


@pytest.mark.parametrize('ticks,first,last', [
    (1380,'2026-03-08T08:00:00Z','2026-03-09T06:59:00Z'),
    (1500,'2026-11-01T07:00:00Z','2026-11-02T07:59:00Z')])
def test_pacific_day_length(ticks,first,last):
    assert not coverage(saved(ticks,first,last))['stations']


def test_daily_deficit_does_not_invent_a_timed_outage():
    result = coverage(saved(1407))
    assert not result['common']
    issue, = result['stations']['4601']
    assert (issue['kind'], issue['missing']) == ('incomplete',33)


def test_missed_jobs_and_failed_reads_are_deduplicated_and_timed():
    cron = [dict(start='2026-12-22T11:01:00Z',end='2026-12-22T11:05:00Z')]
    failures=['2026-12-22T11:04:05Z','2026-12-22T11:05:35Z','2026-12-22T11:09:05Z']
    result = coverage(saved(1434), failures, cron=cron)
    assert not result['stations']
    assert [(r['kind'],r['missing']) for r in result['common']] == [('outage',5),('degraded',1)]


def test_stale_processing_only_affects_current_time_and_skips_open_minute():
    latest = '2026-12-22T08:04:00Z'
    assert not coverage(saved(),runtime=latest)['common']
    now='2026-12-22T08:10:30Z'
    assert coverage(saved(5,last=latest),runtime=latest,now=now)['common'][0]['missing']==5
    assert not coverage(saved(11,last='2026-12-22T08:10:01Z'),now=now)['stations']


def test_optional_cron_reader_does_not_block_runtime():
    now = datetime.now(timezone.utc)
    with patch.object(page.sb,'select',side_effect=[[{'value':'live'}],[{'last_processed_at':'saved'}]]), \
         patch.object(page.sb,'rpc',side_effect=page.sb.SupabaseError('not installed')):
        assert page._watcher_clock(now,now)==('saved',None)
