import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

function setup(){
  const element=()=>({value:'',checked:false,disabled:false,hidden:false,children:[],attrs:{},events:{},
    addEventListener(name,fn){this.events[name]=fn;},setAttribute(k,v){this.attrs[k]=v;},getAttribute(k){return this.attrs[k];},
    append(...items){this.children.push(...items);},replaceChildren(){this.children=[];}});
  const elements=new Map(), get=id=>{if(!elements.has(id))elements.set(id,element());return elements.get(id);};
  const sites=[{id:'a',name:'Sample',kind:'sample',zone:'east',lat:37,lon:-122},{id:'b',name:'Outfall',kind:'outfall',zone:'east',lat:37.1,lon:-122.1},{id:'c',name:'Other',kind:'sample',zone:'east',lat:37.2,lon:-122.2}];
  get('record-config').textContent=JSON.stringify({sites});
  get('show-samples').attrs['aria-pressed']='true';get('show-outfalls').attrs['aria-pressed']='true';get('hide-complete').attrs['aria-pressed']='false';
  const related=sites.map(s=>Object.assign(element(),{value:s.id}));
  const options=['','a','b','c','new'].map(value=>Object.assign(element(),{value}));
  const document={getElementById:get,createElement:element,querySelector:()=>element(),querySelectorAll(selector){
    if(selector==='#related-sites input')return related;
    if(selector==='#related-sites input:checked')return related.filter(i=>i.checked);
    if(selector==='#site-select option')return options;
    return [];
  }};
  const window={addEventListener(){}};
  const source=readFileSync('app/static/record.js','utf8').replace('  init();\n  loadConnection();\n  loadCoverage();',`window.selectionTest={state,selectedIds,selectSite,toggleAccessSite,siteHidden,nearbySites,offsetSamplingPoint,siteZone,zoomZone,lockPending,setMap(v){map=v;},setCoverage(v){coverage=v;}};`);
  vm.runInNewContext(source,{document,window,crypto:{randomUUID:()=> 'test'},URL:{},console});
  return {...window.selectionTest,get,related};
}

test('access selection adds multiple spots, promotes another primary, and removes the last spot',()=>{
  const s=setup();s.state.recordType='access';s.toggleAccessSite('a');s.toggleAccessSite('b');
  assert.deepEqual(Array.from(s.selectedIds()),['a','b']);
  s.toggleAccessSite('b',true);assert.equal(s.selectedIds().length,2);
  s.toggleAccessSite('a');assert.equal(s.state.location.id,'b');assert.deepEqual(Array.from(s.selectedIds()),['b']);
  s.toggleAccessSite('b');assert.equal(s.state.location,null);assert.equal(s.get('site-select').value,'');
});

test('completion follows the chosen photo category and selected sites stay visible',()=>{
  const s=setup();s.setCoverage({a:{sitePhotos:1,accessPhotos:0},b:{sitePhotos:0,accessPhotos:1}});s.get('hide-complete').attrs['aria-pressed']='true';
  assert.equal(s.siteHidden('a'),true);assert.equal(s.siteHidden('b'),false);
  s.state.recordType='access';assert.equal(s.siteHidden('a'),false);assert.equal(s.siteHidden('b'),true);
  s.toggleAccessSite('b');assert.equal(s.siteHidden('b'),false);
  s.get('show-outfalls').attrs['aria-pressed']='false';assert.equal(s.siteHidden('b'),true);assert.ok(s.selectedIds().includes('b'));
  s.get('show-samples').attrs['aria-pressed']='false';assert.equal(s.siteHidden('a'),true);
});

test('site mode selects only one spot and a locked submission cannot change selections',()=>{
  const s=setup();s.state.recordType='access';s.toggleAccessSite('a');s.toggleAccessSite('b');
  s.state.recordType='site';assert.deepEqual(Array.from(s.selectedIds()),['a']);s.selectSite('c');assert.deepEqual(Array.from(s.selectedIds()),['c']);
  s.state.plan={};s.selectSite('a');s.toggleAccessSite('b');assert.equal(s.state.location.id,'c');
});


test('access selection fits all selected spots with a capped neighborhood zoom',()=>{
  const s=setup(),fits=[];const map={stop(){return this;},fitBounds(points,options){fits.push({points,options});}};
  s.setMap(map);s.state.recordType='access';s.toggleAccessSite('a');s.toggleAccessSite('b');
  assert.equal(fits.length,2);assert.equal(fits[1].points.length,2);assert.equal(fits[1].options.maxZoom,16);
  s.toggleAccessSite('a');assert.equal(fits.at(-1).points.length,1);
});

test('one-photo entry disables adding more without removing existing draft photos',()=>{
  const s=setup();s.state.photos=[{id:'legacy1'},{id:'legacy2'}];s.lockPending();
  assert.equal(s.get('choose-photos').disabled,true);assert.equal(s.get('take-photo').disabled,true);assert.equal(s.state.photos.length,2);
  s.state.photos=[];s.lockPending();assert.equal(s.get('choose-photos').disabled,false);
});


test('overlapping spots remain individually selectable without moving coordinates',()=>{
  const s=setup();s.setMap({latLngToContainerPoint([lat]){return {distanceTo(other){return Math.abs(lat-other.lat)*100;},lat};}});
  const nearby=s.nearbySites({lat:37,lon:-122});assert.ok(nearby.some(p=>p.id==='a'));assert.ok(nearby.some(p=>p.id==='b'));
  assert.equal(nearby.find(p=>p.id==='b').lat,37.1);
  s.get('show-outfalls').attrs['aria-pressed']='false';assert.equal(s.nearbySites({lat:37,lon:-122}).some(p=>p.id==='b'),false);
});


test('four coastal zones assign geographic areas without changing selection or filters',()=>{
  const s=setup();
  for(const [lat,lon,zone] of [[37.75,-122.51,'ocean'],[37.79,-122.49,'baker_china'],[37.80,-122.43,'north'],[37.75,-122.38,'east']])assert.equal(s.siteZone({lat,lon,zone}),zone);
  const fits=[];s.setMap({closePopup(){},stop(){return this;},fitBounds(points,options){fits.push({points,options});}});
  s.selectSite('a',false);s.get('hide-complete').attrs['aria-pressed']='true';
  s.zoomZone('east');assert.equal(fits.length,1);assert.equal(fits[0].points.length,3);
  assert.equal(s.state.location.id,'a');assert.equal(s.get('hide-complete').attrs['aria-pressed'],'true');
  s.zoomZone('unknown');assert.equal(fits.length,1);
});


test('sampling dots offset only for visible outfalls and return when those outfalls are absent',()=>{
  const s=setup(),point={x:100,y:100},outfall={x:102,y:100};
  const shifted=s.offsetSamplingPoint(point,[outfall],[point,outfall]);
  assert.notEqual(shifted,point);assert.ok(Math.hypot(shifted.x-outfall.x,shifted.y-outfall.y)>=22);
  assert.equal(s.offsetSamplingPoint(point,[],[point,{x:101,y:100}]),point);
  assert.equal(s.offsetSamplingPoint(point,[{x:200,y:200}],[point]),point);
  assert.deepEqual(point,{x:100,y:100});
});


test('offset candidates stay on the water-facing side of each canonical zone',()=>{
  const s=setup(),p={x:100,y:100};
  for(const zone of ['ocean','baker_china','north','east']){
    const q=s.offsetSamplingPoint(p,[p],[p],zone);
    if(zone==='ocean')assert.ok(q.x<p.x);
    if(zone==='baker_china')assert.ok(q.x<p.x && q.y<p.y);
    if(zone==='north')assert.ok(q.y<p.y);
    if(zone==='east')assert.ok(q.x>p.x);
  }
});
