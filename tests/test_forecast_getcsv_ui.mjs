import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
const source = fs.readFileSync(new URL('../app/templates/forecast/page.html', import.meta.url), 'utf8');
const station = {name:'Lincoln', date:'2026-11-19', state:'elevated', pending:['COLI_TOTAL'],
  indicators:{ENTERO:[{raw:'>657',source:'getcsv'}], COLI_FECAL:[{raw:'<10',source:'datasf'}]}};
const zone = {counts:{elevated:2,partial:4},stations:[station]};
let timer;
const data = {lab_evidence:{state:'current',checked_at:'2026-11-20T23:33:00Z', expires_in:70, datasf_available:true, zones:{ocean:zone}}};
const ctx = vm.createContext({
  currentMode:'live', current:null, lastLiveData:data, clearTimeout(){}, setTimeout(f,t){timer={f,t}},
  esc: s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;'}[c])),
});
vm.runInContext(source.slice(source.indexOf('const labNames ='), source.indexOf('function renderPredictionCards(')) +
  source.slice(source.indexOf('let labExpiry;'), source.indexOf('function renderLive(data)')), ctx);
const render = () => ctx.labPanel({is_today:true}, 'ocean');
let html = render();
assert.match(html, /Lab results arriving.*2 elevated · 4 pending/);
assert.match(html, /2026-11-19.*3:33 PM PT/);
assert.match(html, /Lincoln.*Elevated/);
assert.match(html, /Awaiting Total coliform/);
assert.match(html, /&gt;657 \(getCSV\).*&lt;10 \(DataSF\)/);
assert.doesNotMatch(html, /sample clean|below limits/);
station.name = '<script>bad</script>';
assert.doesNotMatch(render(), /<script>/);
assert.match(render(), /&lt;script&gt;/);
zone.counts = {elevated:2,below_limits:4};
assert.match(render(), /Mixed lab results.*2 elevated · 4 below limits/);
assert.equal(ctx.labPanel({is_today:false},'ocean'), '');
ctx.currentMode='check';
assert.equal(render(),'');
ctx.currentMode='live';
ctx.watchLabs(data);
assert.equal(timer.t,70000);
timer.f();
assert.doesNotMatch(render(), /657/);
assert.match(render(), /unavailable/);
assert.match(source, /labPanel\(day, zk\)/);
console.log('PASS partial, complete, mixed, qualifiers, sources, Pacific timestamp, expiry and escaping');
