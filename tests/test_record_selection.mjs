import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {webcrypto} from 'node:crypto';

function setup(fetch=async()=>({ok:false,json:async()=>({})})){
  const element=()=>({value:'',checked:false,disabled:false,hidden:false,children:[],attrs:{},events:{},elements:[],
    focus(){},scrollIntoView(){},close(){},removeAttribute(k){delete this.attrs[k];},removeEventListener(k){delete this.events[k];},
    addEventListener(name,fn){this.events[name]=fn;},setAttribute(k,v){this.attrs[k]=v;},getAttribute(k){return this.attrs[k];},
    append(...items){this.children.push(...items);},replaceChildren(){this.children=[];}});
  const elements=new Map(), get=id=>{if(!elements.has(id))elements.set(id,element());return elements.get(id);};
  const sites=[{id:'a',name:'Sample',kind:'sample',zone:'east',lat:37,lon:-122},{id:'b',name:'Outfall',kind:'outfall',zone:'east',lat:37.1,lon:-122.1},{id:'c',name:'Other',kind:'sample',zone:'east',lat:37.2,lon:-122.2}];
  get('record-config').textContent=JSON.stringify({sites});
  get('show-samples').attrs['aria-pressed']='true';get('show-outfalls').attrs['aria-pressed']='true';get('hide-complete').attrs['aria-pressed']='false';
  const related=sites.map(s=>Object.assign(element(),{value:s.id}));
  const options=['','a','b','c','new'].map(value=>Object.assign(element(),{value}));
  const document={addEventListener(){},getElementById:get,createElement:element,querySelector:()=>element(),querySelectorAll(selector){
    if(selector==='#related-sites input')return related;
    if(selector==='#related-sites input:checked')return related.filter(i=>i.checked);
    if(selector==='#site-select option')return options;
    return [];
  }};
  const window={addEventListener(){},recordMetadata:{read:async()=>({failed:true})}};
  const navigator={geolocation:{getCurrentPosition(success,error){error({code:1});}}};
  const layers=[];const layer=(point)=>{const result={point,addTo(){layers.push(this);return this;},bindTooltip(){},setLatLng(p){this.point=p;return this;},setRadius(r){this.radius=r;return this;}};return result;};const L={circle:layer,circleMarker:layer};
  const source=readFileSync('app/static/record.js','utf8').replace('  init();\n  loadConnection();\n  loadCoverage();',`window.selectionTest={state,selectedIds,selectSite,toggleAccessSite,nextPhotoStep,revealPhotoStep,siteHidden,nearbySites,offsetSamplingPoint,siteZone,zoomZone,lockPending,addPhotos,markDirty,autoSave,writeDraft,setDatabase(v){database=v;},loadConnection,startAnotherPhoto,showSubmitted,report,setMap(v){map=v;},setCoverage(v){coverage=v;}};`);
  vm.runInNewContext(source,{document,window,crypto:webcrypto,Blob,fetch,AbortSignal,L,URL:{createObjectURL:()=>"blob:test",revokeObjectURL(){}},navigator,console,setTimeout:()=>1,clearTimeout(){},structuredClone});
  return {...window.selectionTest,get,related,document,navigator,layers};
}

test('unconfigured submissions explain the disabled button inside review',async()=>{
  const s=setup(async()=>({ok:true,json:async()=>({enabled:false,csrf:'test'})}));
  await s.loadConnection();
  assert.equal(s.get('submit-record').disabled,true);
  assert.match(s.get('review-connection-status').textContent,/not configured/);
  assert.equal(s.get('retry-connection').hidden,false);
});

test('failed connection can retry without losing the photo and disables stale credentials',async()=>{
  let fail=false;
  const s=setup(async()=>{if(fail)throw new Error('offline');return {ok:true,json:async()=>({enabled:true,csrf:'test'})};});
  s.state.photos=[{id:'retained'}];
  await s.loadConnection();assert.equal(s.get('submit-record').disabled,false);
  fail=true;await s.loadConnection();
  assert.equal(s.get('submit-record').disabled,true);
  assert.match(s.get('review-connection-status').textContent,/Could not connect/);
  fail=false;await s.get('retry-connection').events.click();
  assert.equal(s.get('submit-record').disabled,false);
  assert.equal(s.get('retry-connection').hidden,true);
  assert.equal(s.state.photos[0].id,'retained');
});

test('connection recheck never enables an already submitted record',async()=>{
  const s=setup(async()=>({ok:true,json:async()=>({enabled:true,csrf:'test'})}));
  s.state.submitted={};await s.loadConnection();
  assert.equal(s.get('submit-record').disabled,true);
});

test('access selection adds multiple spots, promotes another primary, and removes the last spot',()=>{
  const s=setup();s.state.recordType='access';s.toggleAccessSite('a');s.toggleAccessSite('b');
  assert.deepEqual(Array.from(s.selectedIds()),['a','b']);
  s.toggleAccessSite('b',true);assert.equal(s.selectedIds().length,2);
  s.toggleAccessSite('a');assert.equal(s.state.location.id,'b');assert.deepEqual(Array.from(s.selectedIds()),['b']);
  s.toggleAccessSite('b');assert.equal(s.state.location,null);assert.equal(s.get('site-select').value,'');
});

test('type filters hide markers while keeping selections, regardless of photo coverage',()=>{
  const s=setup();s.setCoverage({a:{sitePhotos:1,accessPhotos:1}});
  assert.equal(s.siteHidden('a'),false);
  s.state.recordType='access';s.toggleAccessSite('b');
  s.get('show-outfalls').attrs['aria-pressed']='false';assert.equal(s.siteHidden('b'),true);assert.ok(s.selectedIds().includes('b'));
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
  s.selectSite('a',false);
  s.zoomZone('east');assert.equal(fits.length,1);assert.equal(fits[0].points.length,3);
  assert.equal(s.state.location.id,'a');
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


test('Next validates selection before revealing photos and moves focus to step two',()=>{
  const s=setup();let valid=false,reported=false,focused=false;
  s.get('photo-step').hidden=true;s.get('photo-step').scrollIntoView=()=>{};s.get('photos-title').focus=()=>{focused=true;};
  s.document.querySelectorAll=()=>[{disabled:false,checkValidity:()=>valid,reportValidity(){reported=true;}}];
  s.nextPhotoStep();assert.equal(reported,true);assert.equal(s.get('photo-step').hidden,true);
  valid=true;s.nextPhotoStep();assert.equal(s.get('photo-step').hidden,false);assert.equal(s.get('next-photo').hidden,true);assert.equal(focused,true);
});

test('typing never mutates draft status text',()=>{
  const s=setup();s.get('submission-status').textContent='unchanged';
  for(let i=0;i<20;i++)s.markDirty();
  assert.equal(s.get('submission-status').textContent,'unchanged');
  assert.doesNotMatch(readFileSync('app/static/record.js','utf8'),/draft-status|Saving draft|Draft saved|save-draft/);
});

test('Next replaces selection with a compact summary and editing keeps selections',()=>{
  const s=setup();s.selectSite('a',false);s.revealPhotoStep(false);
  assert.equal(s.get('selection-step').hidden,true);assert.equal(s.get('selection-summary').hidden,false);
  assert.match(s.get('selection-summary-text').textContent,/Sample/);
  s.get('site-select').focus=()=>{};s.get('edit-selection').events.click();
  assert.equal(s.get('selection-step').hidden,false);assert.equal(s.state.location.id,'a');
});

test('GPS permission denial keeps manual location available',()=>{
  const s=setup();s.get('use-gps').events.click();
  assert.equal(s.get('use-gps').disabled,false);
  assert.match(s.get('gps-status').textContent,/permission declined.*enter coordinates/);
  assert.equal(s.state.photos.length,0);
});

test('large HEIC keeps original and manual metadata fields when metadata is unreadable',async()=>{
  const s=setup();s.state.defaultPhotographer='Volunteer';
  const file={name:'field.HEIC',type:'image/heic',size:24*1024*1024,lastModified:1};
  await s.addPhotos([file]);
  assert.equal(s.state.photos.length,1);assert.equal(s.state.photos[0].file,file);
  assert.equal(s.state.photos[0].metadataFailed,true);assert.equal(s.state.photos[0].photographer,'Volunteer');
  assert.equal(s.get('choose-photos').disabled,true);
});


test('another photo retains access selections and photographer without storage or reload',()=>{
  const s=setup();s.state.recordType='access';s.toggleAccessSite('a');s.toggleAccessSite('b');
  s.state.id='completed';s.state.plan='signed';s.state.submitted={};s.state.photos=[{photographer:'Sam',url:'blob:old'}];
  s.get('record-form').elements=[];s.get('photos-title').focus=()=>{};s.get('photo-step').scrollIntoView=()=>{};
  s.startAnotherPhoto();
  assert.deepEqual(Array.from(s.selectedIds()),['a','b']);assert.equal(s.state.defaultPhotographer,'Sam');
  assert.notEqual(s.state.id,'completed');assert.equal(s.state.plan,null);assert.equal(s.state.submitted,null);
  assert.equal(s.state.photos.length,0);assert.equal(s.get('submission-success').hidden,true);assert.equal(s.get('record-form').hidden,false);
});


test('interrupted finalization retries the same upload plan when storage is unavailable',async()=>{
  const calls=[];let finishCount=0;
  const s=setup(async(url,options)=>{
    calls.push({url,body:options?.body});
    if(url.endsWith('/config'))return {ok:true,json:async()=>({enabled:true,csrf:'test'})};
    if(url.endsWith('/coverage'))return {ok:true,json:async()=>({sites:{}})};
    if(url.endsWith('/plan'))return {ok:true,json:async()=>({plan:'same-signed-plan'})};
    if(url.endsWith('/photo'))return {ok:true,json:async()=>({complete:true})};
    if(url.endsWith('/finish')){finishCount++;return {ok:finishCount>1,json:async()=>finishCount===1?{error:'Connection interrupted'}:{folderUrl:'https://drive.google.com/drive/folders/test',sheetUrl:'https://docs.google.com/spreadsheets/d/test'}};}
    throw new Error('Unexpected request '+url);
  });
  s.selectSite('a',false);const file=new Blob(['test'],{type:'image/jpeg'});file.name='test.jpg';
  await s.addPhotos([file]);s.state.photos[0].photographer='Volunteer';
  await s.loadConnection();await s.get('submit-record').events.click();
  assert.equal(s.state.plan,'same-signed-plan');assert.equal(s.state.submitted,null);
  assert.match(s.get('save-status').textContent,/Keep this page open and retry/);
  await s.get('submit-record').events.click();
  assert.ok(s.state.submitted);assert.equal(s.get('record-form').hidden,true);assert.equal(s.get('submission-success').hidden,false);
  assert.equal(calls.filter(c=>c.url.endsWith('/plan')).length,1);
  assert.equal(calls.filter(c=>c.url.endsWith('/finish')).length,2);
});


test('silent draft writes serialize and snapshot data before upload plans',async()=>{
  const s=setup(),writes=[],transactions=[];
  s.setDatabase({transaction(){const tx={objectStore(){return {put(data){writes.push(data);}};}};transactions.push(tx);return tx;}});
  const original={id:'record',photos:[],plan:null};const first=s.writeDraft(original);original.id='changed';
  const second=s.writeDraft({id:'record',photos:[],plan:'signed-plan'});
  await new Promise(resolve=>setImmediate(resolve));assert.equal(writes.length,1);assert.equal(writes[0].id,'record');
  transactions[0].oncomplete();await first;await new Promise(resolve=>setImmediate(resolve));
  assert.equal(writes[1].plan,'signed-plan');transactions[1].oncomplete();await second;
});

test('autosave success and failure leave UI untouched and subsequent saves recover',async()=>{
  const s=setup();let fail=true,saves=0;
  s.get('submission-status').textContent='unchanged';
  s.setDatabase({transaction(){const tx={objectStore(){return {put(){saves++;queueMicrotask(()=>fail?tx.onerror():tx.oncomplete());}};}};return tx;}});
  s.markDirty();await s.autoSave();assert.equal(s.get('submission-status').textContent,'unchanged');
  fail=false;s.markDirty();await s.autoSave();assert.equal(saves,2);assert.equal(s.get('submission-status').textContent,'unchanged');
  s.state.plan='locked';s.markDirty();await s.autoSave();assert.equal(saves,2);
});

test('submission confirmation names the site or every spot served by access',()=>{
  const s=setup();s.selectSite('a',false);s.state.submitted={folderUrl:'https://drive.google.com/test',sheetUrl:'https://docs.google.com/test'};
  s.showSubmitted();assert.equal(s.get('submitted-sites').textContent,'Site: Sample');
  s.state.submitted=null;s.state.recordType='access';s.toggleAccessSite('b');s.get('access-name').value='Beach stairs';
  s.state.submitted={};s.showSubmitted();assert.equal(s.get('submitted-sites').textContent,'Beach stairs · Serves: Sample, Outfall');
});


test('camera entry suggests editable device date and time when metadata is absent',async()=>{
  const s=setup();await s.addPhotos([{name:'camera.jpg',type:'image/jpeg',size:123}],true);
  assert.equal(s.state.photos[0].dateSource,'camera');
  assert.match(s.state.photos[0].photographedTime,/^\d{2}:\d{2}:\d{2}$/);
  const uploaded=setup();await uploaded.addPhotos([{name:'old.jpg',type:'image/jpeg',size:123}]);
  assert.equal(uploaded.state.photos[0].photographedTime,'');assert.equal(uploaded.state.photos[0].coordinateOverride,undefined);
});


test('live dot tracks separately, centers only once, and ignores fixes after stop',()=>{
  const s=setup();let onFix,cleared,centers=0;
  s.navigator.geolocation.watchPosition=success=>{onFix=success;return 7;};
  s.navigator.geolocation.clearWatch=id=>{cleared=id;};
  s.setMap({stop(){return this;},setView(){centers++;},removeLayer(){}});
  s.get('locate-me').events.click();
  onFix({timestamp:Date.now(),coords:{latitude:37,longitude:-122,accuracy:12}});
  onFix({timestamp:Date.now(),coords:{latitude:37.1,longitude:-122,accuracy:15}});
  assert.equal(centers,1);assert.equal(s.layers.length,2);assert.equal(s.state.location,null);assert.equal(s.state.photos.length,0);
  s.get('locate-me').events.click();assert.equal(cleared,7);
  onFix({timestamp:Date.now(),coords:{latitude:39,longitude:-122,accuracy:5}});
  assert.equal(s.layers.length,2);assert.equal(s.get('locate-me').attrs['aria-pressed'],'false');
});
