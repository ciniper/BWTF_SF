import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import test from 'node:test';

const html = readFileSync(new URL('../app/templates/cso_history/page.html', import.meta.url), 'utf8');
const js = html.split('<script>')[1].split('</script>')[0];
new Function(js);

test('labs are lazy, range changes ignore old results, and map warnings reach the table', async () => {
  const nodes = new Map(), requests = [];
  function element(){
    return {style:{}, children:[], events:{}, classList:{add(){},remove(){}},
      clientWidth:400, get firstElementChild(){return this.children[0];},
      getBoundingClientRect(){return {left:0,right:10};},
      setAttribute(){}, replaceChildren(){this.children=[];},
      addEventListener(k,fn){this.events[k]=fn;},
      appendChild(n){this.children.push(n);},
      querySelector:get, set textContent(t){this.innerHTML=t;},get textContent(){return this.innerHTML;}};
  }
  function get(id){
    if(!nodes.has(id)){
      const n=element();
      n.parentElement=n.parentNode=element();
      nodes.set(id,n);
    }
    return nodes.get(id);
  }
  const doc={getElementById:get,querySelector:get,querySelectorAll:()=>[],createElement:element};
  const fetch=(url,opts)=>new Promise(resolve=>requests.push({url,opts,resolve}));
  const window=element();
  const search='?start=2026-10-01&end=2026-10-01';
  const location=new URL('https://example.org/cso-history'+search+'&keep=yes#view');
  window.history={replaceState(state,title,url){location.href=url.href;}};
  new Function('document','window','location','fetch',js)(doc,window,location,fetch);
  async function finish(i,data){
    requests[i].resolve({ok:true,json:()=>data});
    await new Promise(resolve=>setImmediate(resolve));
  }
  const payload=()=>({generated_at:'2026-10-02T07:00:00Z',has_warnings:true,
    stations:[{station_id:'4601',station_name:'Test',windows:[],timeline:[
      {kind:'observed',state:'posted',start:'2026-10-01T08:00:00Z',end:'2026-10-01T09:00:00Z'}]}]});
  await finish(0,payload());
  assert.equal(requests.length,1);
  assert.equal(requests[0].url,'/cso-history/api/status'+search);
  assert.equal(get('banner').style.display,'none');
  assert.equal(get('chart').children.length,2);
  const table=get('tablebox').parentElement;
  table.open=true;
  table.events.toggle();
  assert.match(get('tablebox').innerHTML,/bacteria \(map\)/);
  assert.equal(requests[1].url,'/cso-history/api/samples'+search);
  get('range-start').value=get('range-end').value='2026-10-02';
  get('date-range').events.submit({preventDefault(){}});
  assert.ok(requests[1].opts.signal.aborted);
  await finish(2,payload());
  await finish(3,{samples:{}});
  await finish(1,{samples:{old:true}});
  assert.deepEqual(window.__timeline.getData().samples,{});
  assert.equal(requests.length,4);
  assert.equal(location.search,'?start=2026-10-02&end=2026-10-02&keep=yes');
  assert.equal(location.hash,'#view');
  get('range-start').value='2026-10-04';
  get('date-range').events.submit({preventDefault(){}});
  assert.equal(location.searchParams.get('start'),'2026-10-02');
});

const {displayRuns,spaceTicks}=new Function(js.slice(js.indexOf('function displayRuns'),js.indexOf('function render()'))+
  'return {displayRuns,spaceTicks}')();

test('adjacent map colors share paint but keep original tooltip records',()=>{
  const span=(start,end,kind='observed',state='safe')=>({
    start:new Date(start).toISOString(),end:new Date(end).toISOString(),kind,state});
  const records=[span(0,10),span(10,20,'inferred'),span(20,30),span(31,40),
    span(40,50,'uncertain',undefined),span(50,60),span(60,70,'watcher','posted'),
    span(70,80,'observed','posted'),span(80,90,'observed','not_sampled'),span(90,100,'inferred','not_sampled')];
  const runs=displayRuns(records);
  assert.deepEqual(runs.map(r=>r.parts.length),[3,1,1,1,1,1,2]);
  assert.deepEqual(runs.flatMap(r=>r.parts),records);
  assert.equal(runs[0].end,30);
});

test('axes leave space for the final label and skip duplicate dates',()=>{
  const children=['Dec 20','Dec 21','Dec 22','Dec 24','Dec 23','Dec 24'].map((textContent,i)=>({
    textContent,getBoundingClientRect(){const left=[0,30,80,140,176,204][i];return {left,right:left+38};}
  }));
  spaceTicks({children});
  assert.deepEqual(children.filter(n=>!n.hidden).map(n=>n.textContent),['Dec 20','Dec 22','Dec 24']);
});
