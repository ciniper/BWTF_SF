import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
const source = fs.readFileSync(new URL('../app/templates/forecast/page.html', import.meta.url), 'utf8');
const elements = {detail: {innerHTML: ''}, beachGrid: {innerHTML: '', children: [], appendChild(x) {this.children.push(x);}}};
const esc = v => String(v).replace(/[&<>"]/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;'}[c]));
const beaches = [
  {name:'Ocean Beach at Lincoln Way', zone:'ocean', status:'safe'},
  {name:'Baker Beach East', zone:'baker_china', status:'posted'},
  {name:'Baker Beach West', zone:'baker_china', status:'cso', has_cso:true, source:'OCEAN#16_SL'},
];
const ctx = vm.createContext({
  showLiveCorrections:true, currentMode:'live', lastLiveData:{beach_status:beaches},
  ZONE_ORDER:['ocean', 'baker_china'], ZONE_ICON:{},
  ZONES:[{key:'ocean',label:'Ocean Beach',stations:['Lincoln']}, {key:'baker_china',label:'Baker & China',stations:['Baker West']}],
  document:{getElementById:id=>elements[id], createElement:()=>({dataset:{}})},
  pct:p=>Math.round(p*100), riskInfo:p=>({color:'red',label:p>.8?'Extreme':'High'}), esc, ic:()=>'',
  badge:(kind,icon,label)=>esc(label),
});
vm.runInContext(source.slice(source.indexOf('function stage3Zones('), source.indexOf('function stage3Note(')) +
  source.slice(source.indexOf('function stage3Observations('), source.indexOf('function renderPredictionCards(')) +
  source.slice(source.indexOf('function renderBeaches('), source.indexOf('// ─── WHAT HAPPENED')), ctx);
const day = {date:'2026-11-29',is_today:true, stage3_zones:{ocean:.647,baker_china:1},
  plain:{stage3_zones:{ocean:.007,baker_china:.009}},
  stage3_observations:{baker_china:[{name:'Baker Beach West',date:'2026-11-29',evidence:'sfpuc_advisory_onset'}]}};
ctx.renderStage3Cards(day);
let html = elements.detail.innerHTML;
assert.match(html, /100%.*Sewage discharge/);
assert.match(html, /SFPUC first flagged a sewage discharge on this day.*Baker Beach West/);
assert.equal((html.match(/>Sewage discharge</g)||[]).length, 1);
assert.match(html, /1%/);
assert.doesNotMatch(html, /65%/);
assert.equal(ctx.stage3Zones(day).ocean, .007);
const next = {...day,date:'2026-11-30'};
ctx.renderStage3Cards(next);
assert.equal(ctx.stage3Zones(next).baker_china, .009);
assert.equal(ctx.stage3ObservedZones(next).length, 0);
assert.doesNotMatch(elements.detail.innerHTML, />Sewage discharge<|100%/);
assert.match(elements.detail.innerHTML, /SFPUC sewage discharge flag posted/);
assert.match(html, /SFPUC sewage discharge flag posted: Baker Beach West/);
assert.equal(ctx.currentDischargeBadge(day,'ocean'), '');
assert.equal(ctx.currentDischargeBadge({...day,is_today:false},'baker_china'), '');
assert.equal(ctx.stage3ObservedZones(day).join(','),'baker_china');
ctx.showLiveCorrections=false;
ctx.renderStage3Cards(day);
assert.doesNotMatch(elements.detail.innerHTML, />Sewage discharge<|100%|SFPUC first flagged a sewage discharge on this day/);
assert.match(elements.detail.innerHTML, /SFPUC sewage discharge flag posted/); // facts stay visible with model-only toggle
ctx.renderBeaches(beaches);
assert.match(elements.beachGrid.children[0].innerHTML, /Baker Beach West.*Sewage discharge/);
assert.match(elements.beachGrid.children[1].innerHTML, /Baker Beach East.*Bacteria advisory posted/);
assert.equal(beaches[0].name, 'Ocean Beach at Lincoln Way'); // don't reorder the API object
ctx.lastLiveData.beach_status = [{name:'<script>bad</script>',zone:'baker_china',has_cso:true}];
assert.doesNotMatch(ctx.currentDischargeBadge(day,'baker_china'), /<script>/);
assert.match(source, /currentDischargeBadge\(day, zk\)/); // Water Quality Forecast also displays current status
assert.match(source, /<h2>New sewage discharge reported in /);
console.log('PASS observed/local-only score, model-only toggle, dated status, explicit labels, sorting, and escaping');

// A stale map must disappear without losing the day-specific observation.
let timer;
elements.beachChecked = {};
elements.liveToggle = {style:{}};
elements.liveBtn = {setAttribute(){}};
Object.assign(ctx, {clearTimeout(){}, setTimeout(f,delay){timer={f,delay}}, current:null, currentView:'zones'});
vm.runInContext(source.slice(source.indexOf('let beachExpiry;'), source.indexOf('let loadSeq =')) +
    source.slice(source.indexOf('function renderLiveToggle('), source.indexOf('function toggleLiveCorrections(')),ctx);
const data = {beach_status:beaches, beach_checked_at:'2026-11-29T20:00:00Z', beach_expires_in:12};
ctx.lastLiveData = data;
ctx.watchBeachStatus(data);
assert.equal(timer.delay,12000);
timer.f();
assert.equal(ctx.currentDischargeBadge(day,'baker_china'),'');
assert.match(elements.beachGrid.innerHTML,/Unable to fetch/);
ctx.showLiveCorrections=true;
assert.equal(ctx.stage3Zones(day).baker_china,1);
ctx.renderLiveToggle({enabled:true});
assert.equal(elements.liveToggle.style.display,'inline-flex');
ctx.currentView='basins';
ctx.renderLiveToggle({enabled:true});
assert.match(elements.liveBtn.innerHTML,/Live Corrections V3/);
ctx.renderLiveToggle({enabled:false});
assert.equal(elements.liveBtn.disabled,true);
console.log('PASS independent map expiry and local report control on both views');

vm.runInContext(source.slice(source.indexOf('function liveBadgesZone('), source.indexOf('const fmtIn =')) +
  source.slice(source.indexOf('function zonesOf('), source.indexOf('const zoneRain =')), ctx);
const risk = {date:day.date, plain:{zones:{baker_china:.643,ocean:.617}},
  zones:{baker_china:1,ocean:.617},
  water_quality_advisories:{baker_china:{dates:[day.date],from:.643,to:1}}};
assert.equal(ctx.zonesOf(risk).baker_china,1);
assert.equal(ctx.zonesOf(risk).ocean,.617);
assert.equal(ctx.liveBadgesZone(risk,'ocean'),'');
assert.match(ctx.liveBadgesZone(risk,'baker_china'), /New local sewage discharge · 64% → 100%/);
const later={...risk, date:next.date, water_quality_advisories:{baker_china:{dates:[day.date],from:.192,to:.299}}};
assert.match(ctx.liveBadgesZone(later,'baker_china'), /Lingering effect.*2026-11-29 · 19% → 30%/);
ctx.showLiveCorrections=false;
assert.equal(ctx.zonesOf(risk).baker_china,.643);
assert.equal(ctx.liveBadgesZone(risk,'baker_china'),'');
ctx.currentMode='check';
assert.equal(ctx.zonesOf(risk).baker_china,1);
console.log('PASS Water Quality onset, lingering, zone isolation, and comparison toggle');

vm.runInContext(source.slice(source.indexOf('function liveFacts('), source.indexOf('function forecastTitle(')), ctx);
ctx.currentMode='live';
ctx.showLiveCorrections=true;
ctx.riskInfo=p=>({rank:p>.8?3:p>.5?2:p>.2?1:0});
ctx.current={days:[{is_forecast:true, label:'Tomorrow', zones:{baker_china:.299,ocean:.316},
  plain:{zones:{baker_china:.192,ocean:.316}}}]};
const today={...risk,is_today:true};
const facts=ctx.liveFacts(today,ctx.zonesOf(today).baker_china);
assert.match(facts,/100% at Baker &amp; China.*highest score after today is 32% \(Tomorrow\)/);
assert.doesNotMatch(facts,/staying near 100%/);
ctx.showLiveCorrections=false;
assert.match(ctx.liveFacts(today,ctx.zonesOf(today).baker_china),/64% at Baker &amp; China.*32%/);
console.log('PASS forecast summary distinguishes the first day from later scores');

// Model Check overlays the current policy without rewriting the archived stage reports.
const archive = JSON.parse(fs.readFileSync(new URL('../features/forecast/data/models/stage_builder.json', import.meta.url), 'utf8'));
const before = JSON.stringify(archive);
const builder = vm.createContext({archive, esc, fmtMonth:s=>s});
const builderCode = source.slice(source.indexOf('let SB = null'), source.indexOf('function sbControls('))
    .replace('{{ correction_policy | tojson }}', '"live_v3"');
vm.runInContext(builderCode + '\nSB = archive; sbUse(SB.chains.find(c=>c.live).set, true);', builder);
const s5 = () => vm.runInContext("sbSlot('s5', SB.windows.find(w=>w.key==='T2'))", builder);
const v3 = s5();
assert.match(v3, /value="live_v3" selected>Live Corrections V3/);
assert.match(v3, /class="sb-live"/);
assert.match(v3, /Separate replay/);
assert.doesNotMatch(v3, /perfect feed/);
vm.runInContext("sbPick.s5 = sbS5Id('live_v2')", builder);
const v2 = s5();
assert.match(v2, /selected>Basin flags \(V2\)/);
assert.match(v2, /perfect feed/);
assert.doesNotMatch(v2, /class="sb-live"|Separate replay/);
assert.equal(JSON.stringify(archive), before);
console.log('PASS Model Check keeps the live V3 label separate from archived V2 scores');
