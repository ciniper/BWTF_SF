"""Stage 3 dashboard plumbing; no network and no changes to the model."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
import pandas as pd
import test_live_rules as R
from features.forecast import live_dashboard as ld
from shared.zones import ZONES


def test_stage3_paths_and_no_lingering():
    eng=ld.LiveData.__new__(ld.LiveData)
    eng.stage2,eng.split,eng.impact_table=R._stage2_v2()
    eng.specs=eng._load_specs()
    dates=R.DATES
    frames={'avg':pd.DataFrame({'precip_inches':[0.0]*len(dates)})}
    feats=[{'avg':{'precip_avg':0.,'rain_2d_cum':0.,'rain_3d_cum':0.}} for d in dates]
    probs=[{b:0. for b in R.BASINS} for d in dates]
    vols=[{b:1. for b in R.BASINS} for d in dates]
    probs[6]['westside']=1.;vols[6]['westside']=60.
    probs[7]['westside']=.9;vols[7]['westside']=.5
    def payload(i=7,live=None,observed=None):
        return eng._day_payload(frames,i,feats,probs,vols,dates,observed or {},live)
    comp=eng._compose_run(probs,vols,dates,{})
    plain=payload()
    expected={z:float(comp.s3.zone_p.loc[pd.Timestamp(dates[7]),z]) for z in ZONES}
    assert plain['stage3_zones']==plain['plain']['stage3_zones']==expected
    assert 0 < expected['ocean'] < expected['baker_china'] < .9
    assert expected['north']==expected['east']==0.
    assert plain['zones']['ocean'] > expected['ocean']
    assert all(v==0. for v in payload(8)['stage3_zones'].values())
    assert payload(8)['zones']['ocean']>0  # Stage 4 still lingers.
    assert payload(live={'enabled':False})['stage3_zones']==expected
    eng._live_corrections_enabled=lambda:(True,'fixture')
    eng._fetch_observed_cso=lambda *args,**kwargs:{}
    eng._watcher_health=lambda:{'ok':False,'mode':None,'reason':'test'}
    eng._cso_flag_days=lambda *args:{}
    eng._sample_flags=lambda *args:{('Ocean Beach',dates[6]):False}
    eng._feed_sample_flags=lambda *args:{}
    live=eng._live_context(frames,probs,vols,dates,{},R.TODAY)
    # Isolate Stage 3 from the legacy cap arithmetic. The serving evidence
    # guard itself is covered by test_forecast_evidence_guard.
    live['samples']={('Ocean Beach',dates[6]):False}
    corrected=payload(live=live)
    assert corrected['stage3_zones']==expected
    assert corrected['zones']['ocean'] != plain['zones']['ocean']
    observed={dates[7]:{'westside'}}
    live=eng._live_context(frames,probs,vols,dates,observed,R.TODAY)
    corrected=payload(live=live,observed=observed)
    # A basin alone does not identify a local report.
    assert corrected['stage3_zones']==expected
    assert corrected['zones']==plain['zones']
    assert corrected['plain']['stage3_zones']==expected
    import test_compose_v2 as CTests
    eng.specs['s3']['cofire'] = CTests._shares('geo_v1')
    stations={dates[7]:{'4601'}}
    link_live={'enabled':True,'rule':ld.LINK_ZONE,'stations':stations,'health':{'ok':True},'source':'fixture'}
    linked=payload(live=link_live)
    assert linked['stage3_zones']==dict(expected, ocean=1.)
    assert linked['zones']['baker_china']==plain['zones']['baker_china']
    assert linked['plain']['stage3_zones']==expected
    assert linked['stage3_zones']['ocean']==1.

def test_legacy_snapshot_is_served_read_only_without_stage3():
    import json
    from datetime import datetime, timezone
    from unittest.mock import patch
    from features.forecast import page
    now = datetime.now(timezone.utc)
    snapshot = {"predictions": {"fixture": {"zones": {"ocean": .8}, "plain": {"zones": {"ocean": .7}}}}}
    row = {"generated_at": now.isoformat(), "snapshot": snapshot}
    with patch.object(page, "_read_row", return_value=row), \
         patch.object(page, "_load_engine", side_effect=AssertionError("must not compute")), \
         patch.object(page.sb, "update", side_effect=AssertionError("must not write")), \
         patch.object(page.sb, "rpc", side_effect=AssertionError("must not mutate")):
        status, _, body = page.handle_data({}, b"")
    assert status == 200
    day = json.loads(body)["predictions"]["fixture"]
    assert day == snapshot["predictions"]["fixture"]
    assert "stage3_zones" not in day


if __name__=='__main__':
    test_stage3_paths_and_no_lingering()
    test_legacy_snapshot_is_served_read_only_without_stage3()
    print('PASS Stage 3 plain, disabled, live_v2, sample-only, observed onset, link_zone; canonical zones, valid zero and Stage 4 independence')
