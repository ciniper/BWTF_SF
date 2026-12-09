/* Record: local recovery drafts and Google collection submissions. */
(() => {
  'use strict';
  const config = JSON.parse(document.getElementById('record-config').textContent);
  const $ = id => document.getElementById(id);
  const sites = new Map(config.sites.map(s => [s.id, s]));
  const purposes = {overview: 'Site overview', sampling: 'Sampling location', access: 'Access / parking', signage: 'Signage'};
  const kinds = {sample: 'Sampling spot', outfall: 'Outfall / drain', unsure: 'Unsure'};
  const state = {id: crypto.randomUUID(), newId: crypto.randomUUID(), location: null, photos: []};
  let map, database, dirty = false, restoring = false, gpsRequest = 0;
  let connection = {enabled: false}, csrfToken = "";
  state.plan = null; state.submitted = null;
  const markers = new Map();
  let markerLeaders;
  let draftTimer, revision=0, writeQueue=Promise.resolve(), submitting=false;
  const markDirty = () => { if (!restoring && !state.plan && !state.submitted) { dirty = true; revision++; $('draft-status').textContent = 'Saving draft on this device…'; clearTimeout(draftTimer); draftTimer=setTimeout(autoSave,600); } };
  const el = (tag, text, className) => { const n = document.createElement(tag); if (text !== undefined) n.textContent = text; if (className) n.className = className; return n; };
  const slug = text => text.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 70) || 'site';
  const icon = (kind, selected = false) => L.divIcon({className: `record-marker ${kind}${selected ? ' selected' : ''}`, html: '<span></span>', iconSize: [14,14], iconAnchor: [7,7]});

  state.recordType = 'site';
  let readingPhotos = false;
  let picking = false, gpsFix = null, activePhoto = null, photoMap, manualPoint = false;
  const accessMode = () => state.recordType === 'access';
  const coordinates = loc => Number.isFinite(loc?.lat) && Number.isFinite(loc?.lon) ? `${loc.lat.toFixed(6)}, ${loc.lon.toFixed(6)}` : 'No precise location added';
  const locationDescription = loc => loc ? `${coordinates(loc)} · ${({exif:'GPS from photo metadata',gps:'Current device GPS','gps-adjusted':'Adjusted from device GPS',manual:'Coordinates entered manually',map:'Location selected on map'}[loc.source] || 'Volunteer-provided coordinates')}${loc.accuracy == null ? '' : ` · GPS accuracy ±${Math.round(loc.accuracy)} m`}` : 'Optional · no precise location added';
  const selectedIds = () => [sites.has(state.location?.id) ? state.location.id : null, ...(accessMode() ? Array.from(document.querySelectorAll('#related-sites input:checked')).map(input=>input.value) : [])].filter(Boolean);
  function showLocation() {
    const box = $('selected-site'); box.replaceChildren();
    const known = sites.get($('site-select').value);
    if(accessMode()){
      const ids=selectedIds(); box.append(el('strong',ids.length ? `Access serves ${ids.length} ${ids.length===1?'spot':'spots'}` : 'Select the spots this access serves'));
      for(const id of ids){const chip=el('button',sites.get(id).name+' ×','selected-access-site');chip.type='button';chip.setAttribute('aria-label',`Remove ${sites.get(id).name} from access`);chip.addEventListener('click',()=>toggleAccessSite(id));box.append(chip);}
      return;
    }
    box.append(el('strong', known?.name || ($('site-select').value === 'new' ? 'New spot' : 'Choose a site')));
    if (known) {
      box.append(el('p', `${coordinates(known)} · existing site reference`));
      const counts=coverage?.[known.id];
      box.append(el('p', counts ? `${counts.sitePhotos} site/outfall photos · ${counts.accessPhotos} parking/access photos · ${counts.status==='empty'?'No photos yet':counts.status==='partial'?'Partially documented':'Fully documented'}` : 'Photo counts unavailable until collection status loads.', 'site-photo-status'));
    }
    else if ($('site-select').value === 'new') box.append(el('p', 'Add a precise location to at least one photo to locate this new spot.'));
  }
  function highlight() { markers.forEach((marker, id) => {const selected=selectedIds().includes(id);marker.setIcon(icon(sites.get(id).kind,selected));marker.setZIndexOffset(selected?2000:sites.get(id).kind==='sample'?1000:0);}); }
  function closePicker() {
    gpsRequest++; gpsFix = null; picking = false; activePhoto = null;
    $('use-gps').disabled = false; $('photo-picker').hidden = true;
    $('latitude').disabled = true; $('longitude').disabled = true;
    $('picker-home').append($('photo-picker'));
  }
  function purposeControls() {
    $('access-details').hidden = !accessMode();
    $('selection-help').textContent=accessMode()?'Select every spot this parking or access point serves. Tap map markers to add or remove spots.':'Choose one sampling site or outfall.';
    $('site-select-label').textContent=accessMode()?'Add a spot served by this access':'Site';
    $('site-kind').hidden = $('site-select').value !== 'new';
    document.querySelector('#site-select option[value=new]').disabled = accessMode();
  }
  function selectSite(id, moveMap = true) {
    if ((state.plan || state.submitted) && !restoring) return;
    closePicker(); $('site-select').value = id;
    const isNew = id === 'new';
    $('new-site-fields').hidden = !isNew; $('site-name').required = isNew; $('site-name').disabled = !isNew;
    const known = sites.get(id); state.location = known ? {...known} : null;
    document.querySelectorAll('input[name=kind]').forEach(input => { input.checked = input.value === known?.kind; });
    document.querySelectorAll('#related-sites input').forEach(input => { input.disabled = input.value === id; if (input.disabled) input.checked = false; });
    purposeControls(); showLocation();
    if (known && map && moveMap) map.stop().setView([known.lat, known.lon], 17, {animate: false});
    highlight(); applyCoverage(); markDirty();
  }
  function toggleAccessSite(id, addOnly=false) {
    if(state.plan || state.submitted || !sites.has(id))return;
    let ids=selectedIds();
    ids=ids.includes(id)?(addOnly?ids:ids.filter(value=>value!==id)):[...ids,id];
    document.querySelectorAll('#related-sites input').forEach(input=>{input.checked=ids.slice(1).includes(input.value);});
    selectSite(ids[0]||'',false);
    fitSelectedSites();
  }
  function placePin(lat, lon, source = 'map', accuracy = null) {
    if (state.plan || state.submitted || !activePhoto) return;
    if (!Number.isFinite(lat) || !Number.isFinite(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 180) return;
    const photo = activePhoto;
    photo.coordinateOverride = {lat, lon, source, ...(accuracy == null ? {} : {accuracy})};
    closePicker(); renderPhotos(); markDirty();
    $(`location-${photo.id}`).focus();
  }
  function beginPicker(photo, host) {
    if (state.plan || state.submitted) return;
    closePicker(); activePhoto = photo; picking = true; manualPoint = false;

    host.append($('photo-picker')); $('photo-picker').hidden = false;
    $('latitude').disabled = false; $('longitude').disabled = false;
    $('latitude').value = photo.coordinateOverride?.lat ?? ''; $('longitude').value = photo.coordinateOverride?.lon ?? '';
    $('gps-status').textContent = ''; $('remove-point').hidden=!photo.coordinateOverride;
    const start = photo.coordinateOverride || sites.get($('site-select').value) || {lat:37.765,lon:-122.445};
    if (window.L) {
      if (!photoMap) {
        photoMap = L.map('photo-map', {scrollWheelZoom:false, zoomAnimation:false, fadeAnimation:false, markerZoomAnimation:false}).setView([start.lat,start.lon],18);
        const tiles = L.tileLayer(config.basemap.url, {...config.basemap.options, updateWhenIdle:false, keepBuffer:3}).addTo(photoMap);
        window.attachRecordMapRecovery(photoMap, tiles, $('photo-map'), $('photo-map-status'), null);
        photoMap.on('movestart',()=>{manualPoint=false;}); photoMap.on('moveend', updateCrosshair); compactAttribution(photoMap);
      }
      photoMap.invalidateSize({animate:false}); photoMap.stop().setView([start.lat,start.lon],18,{animate:false});
      requestAnimationFrame(() => photoMap.invalidateSize({animate:false}));
    } else $('photo-map-status').textContent = 'Map unavailable. Enter coordinates manually.';
    $('map-crosshair').hidden = !photoMap; $('confirm-point').disabled = false;
    updateCrosshair(); $('photo-picker').scrollIntoView({block:'nearest',behavior:'auto'});
  }
  function updateCrosshair() {
    if (photoMap && picking && !manualPoint) { const c = photoMap.getCenter(); $('latitude').value = c.lat.toFixed(6); $('longitude').value = c.lng.toFixed(6); }
  }
  function compactAttribution(target) {
    target.attributionControl.setPrefix(false);
    const box=target.attributionControl.getContainer();
    const details=el('details',undefined,'map-credits'), summary=el('summary','Powered by Esri · ⓘ');
    summary.setAttribute('aria-label','Expand map credits');
    const credits=el('div'); while(box.firstChild)credits.append(box.firstChild);
    details.append(summary,credits);box.append(details);
    L.DomEvent.disableClickPropagation(box); L.DomEvent.disableScrollPropagation(box);
  }
  let coverage = null;
  function siteHidden(id) {
    const kind=sites.get(id)?.kind;
    if(kind && $(kind==='sample'?'show-samples':'show-outfalls').getAttribute('aria-pressed')==='false')return true;
    if(selectedIds().includes(id))return false;
    return false;
  }
  function applyCoverage() {
    markers.forEach((marker,id)=>{if(siteHidden(id)){if(map.hasLayer(marker))map.removeLayer(marker);}else if(!map.hasLayer(marker))marker.addTo(map);});
    document.querySelectorAll('#site-select option').forEach(option=>{option.hidden=siteHidden(option.value); option.disabled=siteHidden(option.value)||(option.value==='new' && accessMode());});
    if(coverage)$('coverage-status').hidden=true;
    layoutSamplingMarkers();
  }
  function fitSelectedSites(){
    const selected=selectedIds().map(id=>sites.get(id));
    if(map && selected.length)map.stop().fitBounds(selected.map(s=>[s.lat,s.lon]),{paddingTopLeft:[36,64],paddingBottomRight:[36,72],maxZoom:16,animate:false});
  }
  // Navigation zones only: never change coordinates, selection, or filters.
  const siteZone = site => site.zone;
  function zoomZone(zone){
    const members=config.sites.filter(site=>siteZone(site)===zone);
    if(!map || !members.length)return;
    map.closePopup();
    map.stop().fitBounds(members.map(site=>[site.lat,site.lon]),{paddingTopLeft:[24,56],paddingBottomRight:[24,68],maxZoom:16,animate:false});
  }
  for(const zone of ['ocean','baker_china','north','east'])$('zone-'+zone).addEventListener('click',()=>zoomZone(zone));
  function fitVisibleSites(){
    const visible=config.sites.filter(s=>!siteHidden(s.id));
    if(map && visible.length)map.stop().fitBounds(visible.map(s=>[s.lat,s.lon]),{paddingTopLeft:[18,56],paddingBottomRight:[18,68],maxZoom:17,animate:false});
  }
  async function loadCoverage(){
    try{
      const response=await fetch('/api/record/coverage',{cache:'no-store'});
      if(!response.ok)throw new Error('unavailable');
      coverage=(await response.json()).sites;
      applyCoverage(); showLocation(); lockPending();
    }catch(_){$('coverage-status').hidden=false; $('coverage-status').textContent='Collection status unavailable. All sites remain visible.';}
  }
  for(const id of ['show-samples','show-outfalls'])$(id).addEventListener('click',()=>{
    $(id).setAttribute('aria-pressed',String($(id).getAttribute('aria-pressed')!=='true'));applyCoverage();
  });
  function offsetSamplingPoint(point, outfalls, occupied, zone='ocean') {
    const distance=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y);
    if(!outfalls.some(other=>distance(point,other)<22))return point;
    const direction={ocean:Math.PI,baker_china:-3*Math.PI/4,north:-Math.PI/2,east:0}[zone];
    if(direction===undefined)return point;
    for(const radius of [28,44,60])for(const adjustment of [0,-Math.PI/12,Math.PI/12]){
      const angle=direction+adjustment;
      const candidate={x:point.x+radius*Math.cos(angle),y:point.y+radius*Math.sin(angle)};
      if(occupied.every(other=>distance(candidate,other)>=22))return candidate;
    }
    return point;
  }
  function layoutSamplingMarkers(){
    if(!map || !markerLeaders)return;
    markerLeaders.clearLayers();
    const visible=config.sites.filter(site=>!siteHidden(site.id));
    const projected=new Map(visible.map(site=>[site.id,map.latLngToContainerPoint([site.lat,site.lon])]));
    const outfalls=visible.filter(site=>site.kind==='outfall').map(site=>projected.get(site.id));
    const occupied=[...projected.values()];
    for(const site of config.sites){
      const marker=markers.get(site.id);if(!marker)continue;
      const actual=[site.lat,site.lon];marker.setLatLng(actual);
      if(site.kind!=='sample' || !projected.has(site.id))continue;
      const original=projected.get(site.id),point=offsetSamplingPoint(original,outfalls,occupied,site.zone);
      if(point===original)continue;
      occupied.push(point);
      const displayed=map.containerPointToLatLng([point.x,point.y]);marker.setLatLng(displayed);
      L.polyline([actual,displayed],{color:'#0079ba',weight:2,opacity:1,interactive:false}).addTo(markerLeaders);
    }
  }
  function nearbySites(site) {
    const point=map.latLngToContainerPoint(markers.get(site.id)?.getLatLng()||[site.lat,site.lon]);
    return config.sites.filter(candidate=>!siteHidden(candidate.id) && point.distanceTo(map.latLngToContainerPoint(markers.get(candidate.id)?.getLatLng()||[candidate.lat,candidate.lon]))<=20);
  }
  function chooseMapSite(site) {
    const choose=id=>{map.closePopup();accessMode()?toggleAccessSite(id):selectSite(selectedIds().includes(id)?'':id);};
    if(selectedIds().includes(site.id)){choose(site.id);return;}
    const nearby=nearbySites(site);
    if(nearby.length===1){choose(site.id);return;}
    const list=el('div',undefined,'overlap-choices');list.append(el('strong','Choose a spot here'));
    nearby.forEach(candidate=>{const button=el('button',`${candidate.name} · ${candidate.kind==='sample'?'Sampling spot':'Outfall'}`);button.type='button';button.addEventListener('click',()=>choose(candidate.id));list.append(button);});
    L.popup({maxWidth:280}).setLatLng([site.lat,site.lon]).setContent(list).openOn(map);
  }
  function setupMap() {
    if (!window.L) { $('map-status').textContent = 'Map unavailable. Choose a site from the dropdown.'; return; }
    map = L.map('record-map', {zoomSnap:0.1, scrollWheelZoom:false, zoomAnimation:false, fadeAnimation:false, markerZoomAnimation:false}).setView([37.775,-122.485],13);
    const tiles = L.tileLayer(config.basemap.url, {...config.basemap.options, updateWhenIdle:false, keepBuffer:3}).addTo(map);
    window.attachRecordMapRecovery(map, tiles, $('record-map'), $('map-status'), $('reload-map'));
    for (const site of config.sites) {
      const marker = L.marker([site.lat,site.lon], {icon:icon(site.kind),title:site.name,alt:site.name,zIndexOffset:site.kind==='sample'?1000:0}).addTo(map);
      marker.bindTooltip(el('span',site.name)); marker.on('click', () => {if(!state.plan && !state.submitted)chooseMapSite(site);}); markers.set(site.id,marker);
    }
    markerLeaders=L.layerGroup().addTo(map);
    map.on('zoomend moveend',layoutSamplingMarkers);
    compactAttribution(map);
    fitVisibleSites();
    layoutSamplingMarkers();
    $('show-all').addEventListener('click', fitVisibleSites);
  }
  function revealPhotoStep(focus=true){
    state.photoStep=true; $('photo-step').hidden=false;$('next-photo').hidden=true;
    $('selection-step').hidden=true;$('selection-summary').hidden=false;
    $('selection-summary-text').textContent=(accessMode()?'Parking & access · ':'Site · ')+(selectedIds().map(id=>sites.get(id)?.name).join(', ') || $('site-name').value || 'New spot');
    if(focus){$('photos-title').focus();$('photo-step').scrollIntoView({block:'start',behavior:'auto'});}
  }
  function nextPhotoStep(){
    for(const control of document.querySelectorAll('.location-card input, .location-card select')){
      if(!control.disabled && !control.checkValidity()){control.reportValidity();return;}
    }
    revealPhotoStep(); markDirty();
  }
  $('edit-selection').addEventListener('click',()=>{if(state.plan||state.submitted)return;state.photoStep=false;$('selection-step').hidden=false;$('selection-summary').hidden=true;$('photo-step').hidden=true;$('next-photo').hidden=false;map?.invalidateSize({pan:false});$('site-select').focus();markDirty();});
  $('next-photo').addEventListener('click',nextPhotoStep);
  $('site-select').addEventListener('change', e=>{if(accessMode() && e.target.value)toggleAccessSite(e.target.value,true);else selectSite(e.target.value);});
  $('site-name').addEventListener('input', () => {$('site-name').setCustomValidity(''); showLocation();});
  document.querySelectorAll('input[name=record-type]').forEach(input=>input.addEventListener('change',()=>{
    closePicker(); state.recordType = input.value;
    if (accessMode() && $('site-select').value === 'new') selectSite('');
    purposeControls(); showLocation(); highlight(); applyCoverage();
    // Photo coordinates stay attached to the image when its documentation category changes.
    state.photos.forEach(photo=>{photo.purpose=accessMode()?'access':'overview';});
    renderPhotos(); markDirty();
  }));
  $('cancel-point').addEventListener('click', closePicker);
  $('remove-point').addEventListener('click',()=>{if(!activePhoto || state.plan || state.submitted)return;activePhoto.coordinateOverride=null;renderPhotos();markDirty();});
  for (const id of ['latitude','longitude']) $(id).addEventListener('input',()=>{ manualPoint = true; });
  $('confirm-point').addEventListener('click',()=>{
    const lat=$('latitude'),lon=$('longitude');
    if (!lat.value || !lon.value || !lat.checkValidity() || !lon.checkValidity()) {$('gps-status').textContent='Enter valid latitude and longitude first.'; return;}
    const source=manualPoint?'manual':gpsFix?(photoMap && photoMap.distance([Number(lat.value),Number(lon.value)],[gpsFix.lat,gpsFix.lon])>1?'gps-adjusted':'gps'):'map';
    placePin(Number(lat.value),Number(lon.value),source,manualPoint?null:gpsFix?.accuracy??null);
  });
  $('use-gps').addEventListener('click',()=>{
    if (!navigator.geolocation) {$('gps-status').textContent='GPS is unavailable. Use the map or enter coordinates.'; return;}
    const request=++gpsRequest; $('use-gps').disabled=true; $('gps-status').textContent='Finding your current location…';
    navigator.geolocation.getCurrentPosition(position=>{
      if (request!==gpsRequest || state.plan || state.submitted || !picking) return;
      $('use-gps').disabled=false;
      manualPoint=false; const {latitude,longitude,accuracy}=position.coords; gpsFix={lat:latitude,lon:longitude,accuracy};
      if (photoMap) photoMap.stop().setView([latitude,longitude],19,{animate:false});
      else {$('latitude').value=latitude; $('longitude').value=longitude;}
      $('gps-status').textContent=photoMap?`GPS accuracy: about ${Math.round(accuracy)} metres. Adjust the crosshair, then confirm.`:'GPS filled the coordinates. Choose “Save location” to confirm.';
      updateCrosshair();
    },error=>{
      if(request!==gpsRequest)return;
      $('use-gps').disabled=false; $('gps-status').textContent=error.code===1?'Location permission declined. Use the map or enter coordinates.':'Could not get your location. Use the map or enter coordinates.';
    },{enableHighAccuracy:true,timeout:15000,maximumAge:0});
  });
  $('record-form').addEventListener('input',markDirty);

  function preview(photo, className = '') {
    const wrapper = el('div', undefined, className);
    const image = el('img'); image.src = photo.url; image.alt = photo.caption || photo.file.name;
    image.addEventListener('error', () => { wrapper.replaceChildren(el('span', /\.hei[cf]$/i.test(photo.file.name) ? 'HEIC photo added. This browser cannot show its preview; you can still submit the original.' : 'Preview unavailable · original kept')); }, {once: true});
    wrapper.append(image); return wrapper;
  }
  function renderPhotos() {
    closePicker(); $('photo-list').replaceChildren();
    $('photo-empty').hidden = state.photos.length > 0;
    $('photo-count').textContent = state.photos.length>1?`${state.photos.length} photos from saved draft`:state.photos.length?'Photo added':'';
    state.photos.forEach((photo,index)=>{
      const row=el('article',undefined,'photo-row');
      row.append(el('h3',state.photos.length>1?`Photo ${index+1}`:'Photo'),preview(photo,'photo-preview'));
      const fields=el('div',undefined,'photo-fields');
      fields.append(el('p',photo.file.name,'filename'));
      function field(key,title,type,max,required=false) {
        const label=el('label',title); label.htmlFor=`${key}-${photo.id}`;
        const input=el(type==='textarea'?'textarea':'input'); input.id=label.htmlFor;
        if(type!=='textarea')input.type=type;
        input.value=photo[key]||''; input.required=required;
        if(max)input.maxLength=max;
        if(type==='date')input.max=config.today;
        if(type==='textarea')input.rows=3;
        input.addEventListener('input',()=>{photo[key]=input.value; if(key==='photographedOn'){photo.dateSource='manual'; dateHelp.textContent='Date edited by volunteer.';} input.setCustomValidity(''); markDirty();});
        fields.append(label,input); return input;
      }
      field('photographer','Photographer','text',100,true);
      field('photographedOn','Date photographed','date',null,true);
      const dateHelp=el('p',photo.dateSource==='exif'?'Date from photo metadata — edit if needed.':photo.dateSource==='manual'?'Date edited by volunteer.':'No usable capture date found; check the suggested date.','field-help'); fields.append(dateHelp);
      if(photo.metadataFailed)fields.append(el('p','Could not read this photo’s metadata. You can enter its date and location yourself.','field-help'));

      field('observations','Notes/Observations (optional)','textarea',4000);
      const locationSection=el('section',undefined,'photo-location'); locationSection.setAttribute('aria-label',`Location for photo ${index+1}`); locationSection.append(el('h4','Location (optional)'));
      const summary=el('p',locationDescription(photo.coordinateOverride),'field-help');
      if(photo.coordinateOverride?.source==='exif')summary.append(' · Adjust if the site or access point is elsewhere.');
      const edit=el('button',photo.coordinateOverride?'Adjust precise location':'Add precise location (optional)','record-secondary'); edit.type='button'; edit.id=`location-${photo.id}`;
      const host=el('div',undefined,'photo-picker-host');
      edit.addEventListener('click',()=>beginPicker(photo,host));
      locationSection.append(edit);
      if(photo.coordinateOverride){
        const clear=el('button','Remove location','record-danger location-remove'); clear.type='button';
        clear.addEventListener('click',()=>{photo.coordinateOverride=null; renderPhotos();markDirty();}); locationSection.append(clear);
      }
      const remove=el('button','Remove photo','remove-photo');remove.type='button';remove.setAttribute('aria-label',`Remove ${photo.file.name}`);
      remove.addEventListener('click',()=>{URL.revokeObjectURL(photo.url);state.photos=state.photos.filter(p=>p.id!==photo.id);renderPhotos();markDirty();$('choose-photos').focus();});
      locationSection.append(summary,host);fields.append(locationSection,remove);row.append(fields);$('photo-list').append(row);
    });
    lockPending();
  }
  async function addPhotos(files) {
    if (state.plan || state.submitted || readingPhotos) return;
    readingPhotos = true; $('choose-photos').disabled = true; $('take-photo').disabled = true;
    $('metadata-status').textContent = 'Reading photo dates and GPS on this device…';
    try {
    const errors = [];
    for (const file of files) {
      if (state.photos.length >= 1) { errors.push('Use one photo per entry. Remove the current photo to choose another.'); break; }
      if (!/\.(jpe?g|png|webp|heic|heif)$/i.test(file.name) || (file.type && !/^image\/(jpeg|png|webp|heic|heif)$/.test(file.type))) { errors.push(`${file.name}: choose a JPEG, PNG, WebP, HEIC, or HEIF image.`); continue; }
      if (!file.size || file.size > 25 * 1024 * 1024) { errors.push(`${file.name}: photos must be nonempty and no larger than 25 MB.`); continue; }
      if (state.photos.some(p => p.file.name === file.name && p.file.size === file.size && p.file.lastModified === file.lastModified)) { errors.push(`${file.name} is already added.`); continue; }
      const metadata = await window.recordMetadata.read(file, config.today);
      const previous = state.photos.at(-1);
      state.photos.push({photographer: previous?.photographer || state.defaultPhotographer || '', photographedOn: metadata.photographedOn || previous?.photographedOn || config.today, dateSource: metadata.photographedOn ? 'exif' : 'suggested', metadataFailed: metadata.failed, observations: '', coordinateOverride: metadata.coordinateOverride, id: crypto.randomUUID(), file, purpose: accessMode() ? 'access' : 'overview', caption: '', url: URL.createObjectURL(file)});
    }
    $('photo-error').textContent = errors.join(' '); renderPhotos(); markDirty();
    } finally { readingPhotos = false; $('choose-photos').disabled = false; $('take-photo').disabled = false; $('metadata-status').textContent = ''; lockPending(); }
  }
  $('choose-photos').addEventListener('click', () => $('photo-files').click());
  $('take-photo').addEventListener('click', () => $('camera-file').click());
  for (const id of ['photo-files', 'camera-file']) $(id).addEventListener('change', e => { addPhotos(Array.from(e.target.files)); e.target.value = ''; });

  function report() {
    const first = state.photos[0];
    const location = $('site-select').value === 'new' ? {id: 'new-'+state.newId, name: $('site-name').value.trim(), ...state.photos.find(p=>p.coordinateOverride)?.coordinateOverride} : {...state.location};
    return {version: 2, photoStep:!!state.photoStep, plan: state.plan, submitted: state.submitted, id: state.id, newId: state.newId, selectedSite: $('site-select').value, location,
      reportType: state.recordType, accessName: $('access-name').value.trim(),
      relatedSiteIds: accessMode() ? Array.from(document.querySelectorAll('#related-sites input:checked')).map(input=>input.value) : [],
      kind: document.querySelector('input[name=kind]:checked')?.value || 'unsure',
      photographer: first?.photographer.trim() || state.defaultPhotographer || '', photographedOn: first?.photographedOn, notes: state.legacyNotes || '', savedAt: new Date().toISOString(),
      photos: state.photos.map((photo,i)=>({...photo, photographer:photo.photographer.trim(), observations:photo.observations.trim(),
        proposedFilename: `${slug(location.name || 'site')}_${photo.photographedOn}_${photo.purpose}_${state.id.slice(0,8)}_${String(i+1).padStart(2,'0')}.${photo.file.name.split('.').pop().toLowerCase()}`}))};
  }
  $('record-form').addEventListener('submit',event=>{
    event.preventDefault(); if(state.submitted)return;
    if(readingPhotos){$('metadata-status').textContent='Please wait for photo metadata to finish loading.';return;}
    if(picking){$('gps-status').textContent='Confirm or cancel this photo’s location before reviewing.';$('cancel-point').focus();return;}
    if($('site-select').value==='new' && !$('site-name').value.trim()){$('site-name').setCustomValidity('Please enter a spot name.');$('site-name').reportValidity();return;}
    if(!state.photos.length){$('photo-error').textContent='Add at least one photo before reviewing.';$('choose-photos').focus();return;}
    const invalid=state.photos.find(p=>!p.photographer.trim());
    if(invalid){const field=$(`photographer-${invalid.id}`);field.setCustomValidity('Please enter a photographer.');field.reportValidity();return;}
    if($('site-select').value==='new' && !state.photos.some(p=>p.coordinateOverride)){$('photo-error').textContent='Add a precise location to at least one photo of the new spot.';return;}
    const data=report(),content=$('review-content');content.replaceChildren();
    content.append(el('h3',accessMode()?(data.accessName||'Parking & access'):data.location.name),el('p',accessMode()?`Serves: ${[data.selectedSite,...data.relatedSiteIds].map(id=>sites.get(id)?.name).filter(Boolean).join(', ')}`:'The site itself · precise locations are suggestions for review'));
    if(state.legacyNotes)content.append(el('p',`Earlier record notes: ${state.legacyNotes}`));
    data.photos.forEach((photo,i)=>{
      const row=el('div',undefined,'review-photo');row.append(preview(state.photos[i]));
      const detail=el('div');detail.append(el('strong',`Photo ${i+1} · ${photo.photographer}`),el('p',photo.photographedOn),el('p',photo.observations,'review-copy'),el('p',locationDescription(photo.coordinateOverride)),el('p',`Planned filename: ${photo.proposedFilename}`,'field-help'));
      row.append(detail);content.append(row);
    });
    $('save-status').textContent='';$('review-dialog').showModal();
  });
  for (const id of ['close-review', 'back-edit']) $(id).addEventListener('click', () => $('review-dialog').close());

  function openDatabase() {
    return new Promise((resolve, reject) => {
      const request = indexedDB.open('bwtf-record-drafts', 1);
      request.onupgradeneeded = () => request.result.createObjectStore('drafts');
      request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error);
    });
  }
  function readDraft() { return new Promise((resolve, reject) => { const request = database.transaction('drafts').objectStore('drafts').get('current'); request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error); }); }
  function storeDraft(data) { return new Promise((resolve, reject) => { const transaction = database.transaction('drafts', 'readwrite'); transaction.objectStore('drafts').put(data, 'current'); transaction.oncomplete = resolve; transaction.onerror = () => reject(transaction.error); transaction.onabort = () => reject(transaction.error); }); }
  function writeDraft(data) {
    const snapshot=structuredClone(data);
    const next=writeQueue.then(async()=>{if(!database)database=await openDatabase();return storeDraft(snapshot);});
    writeQueue=next.catch(()=>{}); return next;
  }
  async function autoSave(){
    clearTimeout(draftTimer);
    if(!dirty||restoring||submitting||state.plan||state.submitted)return;
    const savedRevision=revision;
    try { await writeDraft(report());
      if(revision===savedRevision&&!submitting&&!state.plan&&!state.submitted){dirty=false;$('draft-status').textContent='Draft saved on this device. Nothing uploaded yet.';}
    } catch(_){$('draft-status').textContent='Draft could not be saved on this device. Keep this page open and your original photo until you submit.';}
  }
  document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='hidden')autoSave();});
  window.addEventListener('pagehide',autoSave);
  $('save-draft').addEventListener('click', async () => {
    $('save-draft').disabled = true; $('save-status').textContent = 'Saving photos and notes on this device…';
    try {
      if (!database) database = await openDatabase();
      await writeDraft(report()); dirty = false;
      $('review-dialog').close(); $('draft-status').textContent = state.plan ? 'Draft saved on this device. Submission is unfinished; some photos may already be in Drive. Review and retry this same record to finish.' : `Draft saved on this device with ${state.photos.length} photo${state.photos.length === 1 ? '' : 's'}. Nothing has been uploaded. You can keep editing and save again.`;
      $('draft-status').scrollIntoView({block: 'center', behavior: 'auto'});
    } catch (error) { $('save-status').textContent = 'Could not save this draft. Browser storage may be unavailable or full. Your photos and notes are still here; keep this page open and try again.'; }
    finally { $('save-draft').disabled = false; }
  });
  window.addEventListener('beforeunload', event => { if (dirty) { event.preventDefault(); event.returnValue = ''; } });
  async function init() {
    setupMap();
    // Do not allow edits to race with asynchronous draft restoration.
    const controls = Array.from($('record-form').elements); controls.forEach(c => { c.disabled = true; });
    try {
      database = await openDatabase(); const draft = await readDraft(); restoring = true;
      if (draft && [1, 2].includes(draft.version)) {
        state.defaultPhotographer=draft.photographer || '';state.photoStep=!!draft.photoStep;
        state.id = draft.id; state.newId = draft.newId; state.plan = draft.plan || null; state.submitted = draft.submitted || null;
        state.recordType = draft.reportType === 'access' ? 'access' : 'site';
        document.querySelector(`input[name=record-type][value=${state.recordType}]`).checked = true;
        $('access-name').value = draft.accessName || '';
        document.querySelectorAll('#related-sites input').forEach(input => { input.checked = (draft.relatedSiteIds || []).includes(input.value); });
        selectSite(draft.selectedSite, false);
        if (draft.selectedSite === 'new') $('site-name').value = draft.location.name;
        const kindInput = document.querySelector(`input[name=kind][value=${draft.kind === 'sample' ? 'sample' : 'outfall'}]`);
        document.querySelectorAll('input[name=kind]').forEach(input => { input.checked = false; });
        if (draft.kind === 'sample' || draft.kind === 'outfall') kindInput.checked = true;
        state.legacyNotes = draft.notes || '';
        state.photos = draft.photos.map(p => ({...p,
          photographer: p.photographer ?? draft.photographer ?? '',
          photographedOn: p.photographedOn ?? draft.photographedOn ?? config.today,
          observations: p.observations ?? p.caption ?? '',
          coordinateOverride: draft.version === 2 ? (p.coordinateOverride || null) : (draft.coordinateOverride || (draft.selectedSite === 'new' ? {lat:draft.location.lat,lon:draft.location.lon,source:'map'} : null)),
          url: URL.createObjectURL(p.file)})); renderPhotos();
        if (map && Number.isFinite(state.location?.lat)) map.stop().setView([state.location.lat, state.location.lon], 16, {animate: false});
        $('draft-status').textContent = `Restored your saved draft with ${state.photos.length} photos. This draft exists only on this device.`;
      }
    } catch (error) { $('draft-status').textContent = 'Browser draft storage is unavailable. You can try the form, but keep your original photos and notes.'; }
    finally {
      restoring = false; dirty = false; controls.forEach(c => { c.disabled = false; });
      $('site-name').disabled = $('site-select').value !== 'new'; $('site-name').required = $('site-select').value === 'new';
      closePicker(); purposeControls();
      document.querySelectorAll('#related-sites input').forEach(input => { input.disabled = input.value === $('site-select').value; });
      $('show-all').disabled = !map; $('reload-map').disabled = !map;
      for(const zone of ['ocean','baker_china','north','east'])$('zone-'+zone).disabled=!map;
      if(state.photoStep || state.photos.length || state.plan || state.submitted)revealPhotoStep(false);
      lockPending();
      if (state.submitted) showSubmitted();
      else if (state.plan) $('draft-status').textContent = 'Submission needs to finish. Review this saved record and choose Submit to collection to retry. Its details are locked to avoid duplicates.';
    }
  }

  function lockPending() {
    $('choose-photos').disabled = $('take-photo').disabled = readingPhotos || state.photos.length>0;
    $('edit-selection').disabled=!!state.plan||!!state.submitted;
    if (!state.plan && !state.submitted) return;
    for (const control of $('record-form').elements) control.disabled = !!state.submitted || control.type !== 'submit';
  }
  async function api(path, data, extra = {}) {
    const response = await fetch('/api/record/' + path, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Record-CSRF': csrfToken, ...(extra.headers || {})}, body: data instanceof Blob ? data : JSON.stringify(data)});
    let body;
    try { body = await response.json(); } catch (_) { throw new Error('The server could not finish this step. Keep the draft and retry.'); }
    if (!response.ok) throw new Error(body.error || 'Submission interrupted. Keep the draft and retry.');
    return body;
  }
  async function loadConnection() {
    try {
      const response = await fetch('/api/record/config', {cache: 'no-store'});
      if (!response.ok) throw new Error('Connection unavailable');
      connection = await response.json(); csrfToken = connection.csrf;
      $('connection-status').textContent = connection.enabled ? 'Photos go to the shared site collection in Google Drive. Notes and photo links go to its Google Sheet.' : 'Google submissions need coordinator setup. For now, save photos and notes as a draft on this device.';
      $('submit-record').disabled = !connection.enabled || !!state.submitted;
    } catch (_) { $('connection-status').textContent = 'The collection connection is unavailable. You can still save a draft on this device.'; }
  }
  function showSubmitted() {
    dirty = false; lockPending();
    loadCoverage();
    $('draft-status').textContent = `Submitted ${state.photos.length} photos. Original photos are verified in Drive, and the report and photo links are saved in Google Sheets.`;
    const box = $('submission-links'); box.replaceChildren(); box.hidden = false;
    for (const [title, url] of [['Open photos in Drive', state.submitted.folderUrl], ['Open report sheet', state.submitted.sheetUrl]]) {
      const link = el('a', title); link.href = url; link.target = '_blank'; link.rel = 'noopener'; link.className = 'record-secondary'; box.append(link);
    }
    $('another-photo').hidden=false; $('upload-progress').value=100;
    $('new-record').hidden = false; $('submit-record').disabled = true;
  }
  $('another-photo').addEventListener('click',async()=>{
    if(!state.submitted)return;
    try {clearTimeout(draftTimer);const next={...report(),id:crypto.randomUUID(),plan:null,submitted:null,photos:[],notes:'',photoStep:true};await writeDraft(next);dirty=false;location.reload();}
    catch(_){$('draft-status').textContent='Could not start another local draft. Your submitted photo is safe. Try again.';}
  });
  $('new-record').addEventListener('click', async () => {
    // Only offered after confirmed completion. The shared report remains intact.
    try {
      clearTimeout(draftTimer);await writeQueue;
      await new Promise((resolve, reject) => { const tx = database.transaction('drafts', 'readwrite'); tx.objectStore('drafts').delete('current'); tx.oncomplete = resolve; tx.onerror = () => reject(tx.error); });
      dirty = false; location.reload();
    } catch (_) { $('draft-status').textContent = 'Could not clear the completed local draft. Your shared report is safe.'; }
  });
  $('submit-record').addEventListener('click', async () => {
    if (!connection.enabled || state.submitted) return;
    if(submitting)return;submitting=true;clearTimeout(draftTimer);
    $('upload-progress').hidden=false;$('upload-progress').removeAttribute('value');
    $('submit-record').disabled = true; $('save-draft').disabled = true;
    for (const id of ['close-review', 'back-edit']) $(id).disabled = true;
    let draftStored=false;
    const preventClose = event => event.preventDefault(); $('review-dialog').addEventListener('cancel', preventClose);
    try {
      if (!database) database = await openDatabase();
      // Persist originals before beginning network writes, and freeze the report after a plan exists.
      await writeDraft(report()); draftStored=true;
      if (!state.plan) {
        $('save-status').textContent = 'Preparing original photos…';
        const data = report();
        data.photos = await Promise.all(data.photos.map(async p => ({id: p.id, name: p.file.name, size: p.file.size, purpose: p.purpose, caption: p.caption, photographer:p.photographer, photographedOn:p.photographedOn, dateSource:p.dateSource, observations:p.observations, coordinateOverride:p.coordinateOverride,
          sha256: Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', await p.file.arrayBuffer()))).map(b => b.toString(16).padStart(2, '0')).join('')})));
        state.plan = (await api('plan', data)).plan;
        lockPending(); await writeDraft(report()); dirty = false;
      }
      for (let i = 0; i < state.photos.length; i++) {
        $('save-status').textContent = `Checking photo ${i + 1} of ${state.photos.length}…`;
        const upload = await api('photo', {plan: state.plan, index: i});
        if (upload.complete) continue;
        const file = state.photos[i].file;
        let offset = 0;
        while (offset < file.size) {
          const part = file.slice(offset, Math.min(file.size, offset + upload.chunkSize));
          const next = await api('chunk', part, {headers: {'Content-Type': 'application/octet-stream', 'X-Record-Upload': upload.upload, 'X-Record-Offset': String(offset)}});
          if (next.offset <= offset || next.offset > file.size) throw new Error('Photo transfer did not advance. Retry submission.');
          offset = next.offset; $('upload-progress').value=Math.round((i+offset/file.size)/state.photos.length*100);
          $('save-status').textContent = `Uploading photo ${i + 1} of ${state.photos.length} · ${Math.round(offset / file.size * 100)}%`;
        }
      }
      $('upload-progress').removeAttribute('value');
      $('save-status').textContent = 'Verifying photos and saving the report to Google Sheets…';
      state.submitted = await api('finish', {plan: state.plan});
      try { await writeDraft(report()); } catch (_) { /* Shared submission is confirmed even if local storage is full. */ }
      showSubmitted(); $('review-dialog').close(); $('draft-status').scrollIntoView({block: 'center'});
    } catch (error) {
      $('upload-progress').hidden=true;
      $('save-status').textContent = draftStored ? error.message + ' Your saved draft is kept. Retry this same record; completed photos will be reused.' : 'Could not save the draft before upload. Keep this page open and your original photo. Check browser storage and try again.';
    } finally {
      submitting=false;$('submit-record').textContent=state.plan&&!state.submitted?'Retry submission':'Submit to collection';
      $('submit-record').disabled = !connection.enabled || !!state.submitted; $('save-draft').disabled = false;
      for (const id of ['close-review', 'back-edit']) $(id).disabled = false;
      $('review-dialog').removeEventListener('cancel', preventClose);
    }
  });

  init();
  loadConnection();
  loadCoverage();
})();
