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
      setAttribute(){}, replaceChildren(){this.children=[];},
      addEventListener(k,fn){this.events[k]=fn;},
      appendChild(n){this.children.push(n);},
      querySelector:get, set textContent(t){this.innerHTML=t;}};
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
  new Function('document','window','location','fetch',js)(doc,window,{search},fetch);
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
});
