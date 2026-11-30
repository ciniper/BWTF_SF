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
const day = {is_today:true, stage3_zones:{ocean:.647,baker_china:1},
  plain:{stage3_zones:{ocean:.007,baker_china:.009}},
  stage3_observations:{baker_china:[{name:'Baker Beach West',evidence:'sfpuc_advisory_onset'}]}};
ctx.renderStage3Cards(day);
let html = elements.detail.innerHTML;
assert.match(html, /100%.*Observed/);
assert.match(html, /Discharge reported for this day.*Baker Beach West/);
assert.equal((html.match(/>Observed</g)||[]).length, 1);
assert.match(html, /65%/);
assert.match(html, /Current SFPUC discharge advisory active: Baker Beach West/);
assert.equal(ctx.currentDischargeBadge(day,'ocean'), '');
assert.equal(ctx.currentDischargeBadge({...day,is_today:false},'baker_china'), '');
assert.equal(ctx.stage3ObservedZones(day).join(','),'baker_china');
ctx.showLiveCorrections=false;
ctx.renderStage3Cards(day);
assert.doesNotMatch(elements.detail.innerHTML, />Observed<|100%|Discharge reported for this day/);
assert.match(elements.detail.innerHTML, /Current SFPUC discharge advisory active/); // facts stay visible with model-only toggle
ctx.renderBeaches(beaches);
assert.match(elements.beachGrid.children[0].innerHTML, /Baker Beach West.*Discharge advisory active/);
assert.match(elements.beachGrid.children[1].innerHTML, /Baker Beach East.*Bacteria advisory posted/);
assert.equal(beaches[0].name, 'Ocean Beach at Lincoln Way'); // don't reorder the API object
ctx.lastLiveData.beach_status = [{name:'<script>bad</script>',zone:'baker_china',has_cso:true}];
assert.doesNotMatch(ctx.currentDischargeBadge(day,'baker_china'), /<script>/);
assert.match(source, /currentDischargeBadge\(day, zk\)/); // Water Quality Forecast also displays current status
assert.match(source, /<h2>Discharge reported in /);
console.log('PASS observed/local-only score, model-only toggle, dated status, explicit labels, sorting, and escaping');
