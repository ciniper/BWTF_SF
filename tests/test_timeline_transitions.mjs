import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import test from 'node:test';

const html = readFileSync(new URL('../app/templates/cso_history/page.html', import.meta.url), 'utf8');
const js = html.split('<script>')[1].split('</script>')[0];
new Function(js);
const display = new Function(js.slice(js.indexOf('function uncoveredSpans'), js.indexOf('function render()')) + 'return displaySpans')();
const time = n => new Date(n * 60000).toISOString();
const gap = (from, to) => ({kind:'uncertain', from_state:from, to_state:to,
  start:time(0), end:time(30), check_start:time(0), check_end:time(30)});
function warning(a, b, status='posted') {
  return {start:time(a), end:time(b), end_recorded:true, segments:[{start:time(a),status}]};
}
const healthy={errors_available:true,common:[],stations:{},threshold_minutes:5};
function run(span, windows, failures=[], station_id='4601',coverage=healthy) {
  const bounds = windows.map(w=>[Date.parse(w.start), Date.parse(w.end)]);
  return display({station_id,spans:[span]}, bounds, {watcher_failures:failures,coverage},
    {forecast_until:time(-60)}, windows);
}
test('only suppress inference where watcher evidence is missing',()=>{
  const g=gap('safe','posted'), w=[warning(19,50)];
  const issue={kind:'outage',start:time(5),end:time(10),missing:5};
  const check=c=>run(g,w,[],'4602',c)[0].kind;
  assert.equal(check(null),'uncertain');
  assert.equal(check({...healthy,common:[issue]}),'uncertain');
  assert.equal(check({...healthy,stations:{4601:[issue]}}),'inferred');
  assert.equal(check({...healthy,stations:{4602:[{...issue,kind:'unknown'}]}}),'uncertain');
  assert.equal(check({...healthy,stations:{4602:[{...issue,kind:'incomplete'}]}}),'uncertain');
  assert.equal(check({...healthy,stations:{4602:[{...issue,kind:'incomplete',missing:2}]}}),'inferred');
  const observed={kind:'observed',state:'safe',start:time(0),end:time(15)};
  assert.deepEqual(run(observed,[],[],'4602',{...healthy,common:[issue]}),[observed]);
});
test('all 20 stations align both colors to real watcher edges', () => {
  for(let id=4601;id<=4620;id++) for(const color of ['not_sampled','safe']) for(const flag of ['posted','cso']){
    const before=run(gap(color,flag),[warning(19,90,flag)],[],String(id));
    assert.deepEqual(before,[{kind:'inferred',state:color,start:time(0),end:time(19)}]);
    const after=run(gap(flag,color),[warning(-90,24,flag)],[],String(id));
    assert.deepEqual(after,[{kind:'inferred',state:color,start:time(24),end:time(30)}]);
  }
});
test('immediate onset, delayed clearance, direct color change and short warnings',()=>{
  assert.equal(run(gap('safe',null),[warning(5,60)])[0].state,'safe');
  assert.equal(run(gap('posted',null),[warning(-10,5)])[0].kind,'uncertain');
  assert.equal(run(gap('safe','not_sampled'),[])[0].state,'safe');
  assert.deepEqual(run(gap('safe','not_sampled'),[warning(8,15)]).map(s=>s.state),['safe','not_sampled']);
  assert.equal(run(gap('safe','safe'),[warning(3,7),warning(12,22)])[1].kind,'uncertain');
});
test('outages, conflicts, missing error history and synthetic edges stay uncertain',()=>{
  const w=warning(-5,12), s=gap('posted','safe');
  for(const errors of [null,[time(9)]]) assert.equal(run(s,[w],errors)[0].kind,'uncertain');
  assert.equal(run(s,[{...w,end_recorded:false}])[0].kind,'uncertain');
  assert.equal(run(s,[warning(-5,12,'cso')])[0].kind,'uncertain');
  assert.equal(run({...s,check_start:undefined},[w])[0].kind,'uncertain');
  assert.equal(run({...gap('not_sampled','not_sampled'),check_start:undefined},[])[0].kind,'uncertain');
  assert.equal(run(gap('safe','posted'),[{...warning(8,60),carried:true}])[0].kind,'uncertain');
});
