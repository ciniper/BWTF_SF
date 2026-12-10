/* Coordinator UI. Render volunteer strings as text, never HTML. */
(() => {
  'use strict';
  const $=id=>document.getElementById(id), node=(tag,text,cls)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;};
  let photos=[],sites=[],csrf='',selected=null,limit=30,saving=false,operation=null;
  const controls=['manager-site','manager-category','manager-review','manager-archive','manager-search'];
  const servedNames=p=>p.relatedSiteIds.map(id=>sites.find(s=>s.id===id)?.name||(id===p.siteId?p.site:id));
  async function checkConnection(){
    $('check-connection').disabled=true;$('manager-health').textContent='Checking Google connection…';
    try{
      const response=await fetch('/api/record/manage/health',{cache:'no-store'}),result=await response.json();
      $('manager-health').textContent=(result.message||result.error||'Connection check failed.')+(result.checkedAt?` Checked ${new Date(result.checkedAt).toLocaleTimeString()}.`:'');
      $('manager-health').classList.toggle('connection-error',!response.ok||!result.ok);
    }catch(_){$('manager-health').textContent='Could not check Google. Check your connection and try again.';$('manager-health').classList.add('connection-error');}
    finally{$('check-connection').disabled=false;}
  }
  $('check-connection').addEventListener('click',checkConnection);
  setInterval(()=>{if(document.visibilityState==='visible')checkConnection();},300000);
  checkConnection();
  function coverage(){
    const id=$('manager-site').value;
    const active=photos.filter(p=>!p.archived && (!id || p.relatedSiteIds.includes(id)));
    if(id){const site=active.filter(p=>p.category==='site').length, access=active.filter(p=>p.category==='access').length;
      $('manager-coverage').textContent=`${site} site/outfall photos · ${access} access photos · ${site&&access?'Fully documented':site||access?'Partially documented':'No photos yet'}`;
    }else{
      const complete=sites.filter(s=>active.some(p=>p.category==='site'&&p.relatedSiteIds.includes(s.id))&&active.some(p=>p.category==='access'&&p.relatedSiteIds.includes(s.id))).length;
      $('manager-coverage').textContent=`${active.length} active photos · ${complete} of ${sites.length} registry sites have both site and access photos.`;
    }
  }
  function render(){
    const id=$('manager-site').value,category=$('manager-category').value,review=$('manager-review').value,archive=$('manager-archive').value,q=$('manager-search').value.trim().toLowerCase();
    const filtered=photos.filter(p=>(!id||p.relatedSiteIds.includes(id))&&(!category||p.category===category)&&(!review||(review==='duplicate'?p.duplicate:p.review===review))&&(archive==='all'||p.archived===(archive==='archived'))&&(!q||[p.title,p.accessName,...servedNames(p),p.photographer,p.observations].join(' ').toLowerCase().includes(q)));
    $('manager-grid').replaceChildren();coverage();
    $('manager-status').textContent=`${filtered.length} matching photos${filtered.length>limit?` · showing ${limit}`:''}.`;
    if(!filtered.length)$('manager-grid').append(node('p','No photos match these filters.'));
    filtered.slice(0,limit).forEach(p=>{
      const card=node('article',undefined,'managed-photo'),img=node('img');img.loading='lazy';img.alt=p.title;img.referrerPolicy='no-referrer';img.src=`https://drive.google.com/thumbnail?id=${encodeURIComponent(p.fileId)}&sz=w400`;
      img.addEventListener('error',()=>img.replaceWith(node('div','Preview unavailable · open original in Drive','photo-preview-fallback')),{once:true});
      const body=node('div',undefined,'photo-content');body.append(node('h3',p.title),node('p',p.category==='access'?`Parking & access · serves ${p.relatedSiteIds.length} ${p.relatedSiteIds.length===1?'spot':'spots'}`:p.site),node('p',`${p.photographedOn}${p.photographedTime ? ' · '+p.photographedTime+' local time' : ''} · ${p.photographer}`));
      if(p.category==='access'){if(p.accessName)body.append(node('p',p.accessName,'access-name'));const served=node('ul',undefined,'served-sites');servedNames(p).forEach(name=>served.append(node('li',name)));body.append(served);}
      body.append(node('p',`${p.archived?'Archived · ':''}${p.duplicate?'Duplicate flagged · ':''}${p.review==='none'?'No location':(p.review==='approved'?'Coordinates reviewed':`Location: ${p.review}`)}`,'photo-badges'));
      if(p.location)body.append(node('p',`${p.location.lat}, ${p.location.lon}`));
      if(p.observations)body.append(node('p',p.observations));
      const link=node('a','Open original','photo-open');link.href=p.driveUrl;link.target='_blank';link.rel='noopener noreferrer';
      const edit=node('button','Review / edit');edit.type='button';edit.addEventListener('click',()=>openEdit(p));body.append(link,edit);card.append(img,body);$('manager-grid').append(card);
    });
    $('manager-more').hidden=filtered.length<=limit;
  }
  async function load(){
    $('manager-refresh').disabled=true;$('manager-status').textContent='Loading collection…';
    try{const response=await fetch('/api/record/manage',{cache:'no-store'}),data=await response.json();if(!response.ok)throw new Error(data.error||'Could not load collection.');
      photos=data.photos;sites=data.sites;csrf=data.csrf;
      const previous=$('manager-site').value;$('manager-site').replaceChildren();const all=node('option','All sites');all.value='';$('manager-site').append(all);
      const entries=new Map(sites.map(s=>[s.id,s.name]));photos.forEach(p=>{if(!entries.has(p.siteId))entries.set(p.siteId,p.site);});
      for(const [id,name] of entries){const option=node('option',name);option.value=id;$('manager-site').append(option);}
      $('manager-site').value=previous;render();
    }catch(error){$('manager-status').textContent=error.message;}
    finally{$('manager-refresh').disabled=false;}
  }
  function openEdit(photo){
    selected=photo;operation=null;
    $('edit-site').textContent=`${photo.category==='access'?`${photo.accessName || 'Parking & access'} · Serves: ${servedNames(photo).join(', ')}`:`${photo.site} · Site / outfall`}${photo.editor?` · Last edited by ${photo.editor}`:''}`;
    for(const [id,key] of [['edit-label','title'],['edit-photographer','photographer'],['edit-date','photographedOn'],['edit-observations','observations'],['edit-review','review'],['edit-review-note','reviewNote']])$(id).value=photo[key]||'';
    $('edit-lat').value=photo.location?.lat??'';$('edit-lon').value=photo.location?.lon??'';
    $('edit-duplicate').checked=photo.duplicate;$('edit-archived').checked=photo.archived;
    $('edit-status').textContent='';$('manager-dialog').showModal();
  }
  for(const id of ['edit-lat','edit-lon'])$(id).addEventListener('input',()=>{$('edit-review').value=$('edit-lat').value||$('edit-lon').value?'pending':'none';});
  $('edit-cancel').addEventListener('click',()=>{if(!saving)$('manager-dialog').close();});
  $('manager-dialog').addEventListener('cancel',e=>{if(saving)e.preventDefault();});
  $('manager-edit').addEventListener('input',()=>{operation=null;});
  $('manager-edit').addEventListener('submit',async event=>{
    event.preventDefault();if(saving||!selected)return;
    const lat=$('edit-lat').value,lon=$('edit-lon').value;
    if((lat==='')!==(lon==='')){$('edit-status').textContent='Enter both coordinates, or leave both blank.';return;}
    operation=operation||crypto.randomUUID();
    const data={operationId:operation,reportId:selected.reportId,photoId:selected.photoId,revision:selected.revision,
      editor:$('edit-editor').value,title:$('edit-label').value,photographer:$('edit-photographer').value,photographedOn:$('edit-date').value,
      observations:$('edit-observations').value,location:lat===''?null:{lat:Number(lat),lon:Number(lon)},review:$('edit-review').value,reviewNote:$('edit-review-note').value,duplicate:$('edit-duplicate').checked,archived:$('edit-archived').checked};
    saving=true;const controls=Array.from($('manager-edit').elements);controls.forEach(c=>c.disabled=true);$('edit-status').textContent='Saving to the collection audit history…';
    try{const response=await fetch('/api/record/manage',{method:'POST',headers:{'Content-Type':'application/json','X-Record-CSRF':csrf},body:JSON.stringify(data)});const result=await response.json();if(!response.ok)throw new Error(result.error||'Save not confirmed.');
      $('manager-dialog').close();await load();$('manager-status').textContent+=' Changes saved.';
    }catch(error){$('edit-status').textContent=error.message;}
    finally{saving=false;controls.forEach(c=>c.disabled=false);}
  });
  controls.forEach(id=>$(id).addEventListener(id==='manager-search'?'input':'change',()=>{limit=30;render();}));
  $('manager-more').addEventListener('click',()=>{limit+=30;render();});$('manager-refresh').addEventListener('click',load);load();
})();
