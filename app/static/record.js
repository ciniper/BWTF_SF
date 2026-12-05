/* Record: local recovery drafts and authenticated Google collection submissions. */
(() => {
  'use strict';
  const config = JSON.parse(document.getElementById('record-config').textContent);
  const $ = id => document.getElementById(id);
  const sites = new Map(config.sites.map(s => [s.id, s]));
  const purposes = {overview: 'Site overview', sampling: 'Sampling location', access: 'Access / parking', signage: 'Signage'};
  const kinds = {sample: 'Sampling spot', outfall: 'Outfall / drain', unsure: 'Unsure'};
  const state = {id: crypto.randomUUID(), newId: crypto.randomUUID(), location: null, photos: []};
  let map, newMarker, database, dirty = false, restoring = false, gpsRequest = 0;
  state.coordinateOverride = null;
  let connection = {enabled: false, unlocked: false}, csrfToken = "";
  state.plan = null; state.submitted = null;
  const markers = new Map();
  const markDirty = () => { if (!restoring && !state.plan && !state.submitted) { dirty = true; $('draft-status').textContent = 'Unsaved changes. Review your record to save a draft on this device.'; } };
  const el = (tag, text, className) => { const n = document.createElement(tag); if (text !== undefined) n.textContent = text; if (className) n.className = className; return n; };
  const slug = text => text.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 70) || 'site';
  const icon = (kind, selected = false) => L.divIcon({className: `record-marker ${kind}${selected ? ' selected' : ''}`, html: '<span></span>', iconSize: [18, 18], iconAnchor: [9, 9]});

  function showLocation() {
    const box = $('selected-site'); box.replaceChildren();
    if (!state.location) {
      box.append(el('strong', $('site-select').value === 'new' ? 'Place your new spot on the map' : 'No spot selected yet'));
      box.append(el('p', 'The selected site’s location will be attached to your report.'));
      return;
    }
    const s = state.location;
    box.append(el('strong', s.name || 'New spot'));
    box.append(el('p', `${s.lat.toFixed(6)}, ${s.lon.toFixed(6)}`));
    box.append(el('p', s.source));
    if (s.note) box.append(el('p', s.note));
  }
  function highlight() {
    markers.forEach((marker, id) => marker.setIcon(icon(sites.get(id).kind, id === $('site-select').value)));
  }
  function selectSite(id, moveMap = true) {
    if ((state.plan || state.submitted) && !restoring) return;
    $('site-select').value = id;
    const isNew = id === 'new';
    gpsRequest++; $('use-gps').disabled = false; $('gps-status').textContent = '';
    state.coordinateOverride = null;
    $('new-site-fields').hidden = !isNew;
    $('site-name').required = isNew; $('site-name').disabled = !isNew;
    $('custom-coordinates').checked = isNew;
    $('coordinate-option').hidden = isNew;
    coordinateControls();
    if (newMarker && map) { map.removeLayer(newMarker); newMarker = null; }
    state.location = sites.has(id) ? {...sites.get(id)} : null;
    if (state.location) {
      document.querySelector(`input[name=kind][value=${state.location.kind}]`).checked = true;
      if (map && moveMap) map.stop().setView([state.location.lat, state.location.lon], 16, {animate: false});
    } else {
      document.querySelectorAll('input[name=kind]').forEach(input => { input.checked = false; });
      if (isNew) { $('latitude').value = ''; $('longitude').value = ''; }
    }
    highlight(); showLocation(); markDirty();
  }
  function coordinateControls() {
    const enabled = $('custom-coordinates').checked;
    $('coordinate-fields').hidden = !enabled;
    for (const id of ['latitude', 'longitude']) { $(id).disabled = !enabled; $(id).required = enabled; }
  }
  function placePin(lat, lon, source = 'map', accuracy = null) {
    if ((state.plan || state.submitted) && !restoring) return;
    if (!Number.isFinite(lat) || !Number.isFinite(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 180) return;
    gpsRequest++; $('use-gps').disabled = false;
    $('latitude').value = lat.toFixed(6); $('longitude').value = lon.toFixed(6);
    const known = sites.get($('site-select').value);
    state.coordinateOverride = {lat, lon, source, ...(accuracy === null ? {} : {accuracy})};
    const label = {manual: 'Volunteer-entered coordinates', gps: 'Device GPS', map: 'Volunteer-selected pin'}[source];
    state.location = {...(known || {id: 'new-' + state.newId, name: $('site-name').value.trim()}), lat, lon,
      source: `${label}${accuracy === null ? '' : ` (accuracy ±${Math.round(accuracy)} m)`}; report only, needs verification`};
    if (map) {
      if (newMarker) newMarker.setLatLng([lat, lon]);
      else { newMarker = L.marker([lat, lon], {draggable: true, icon: icon('new', true), title: 'Report location: drag to adjust'}).addTo(map); newMarker.on('dragend', () => { const p = newMarker.getLatLng(); placePin(p.lat, p.lng); }); }
    }
    showLocation(); markDirty();
  }
  function setupMap() {
    if (!window.L) {
      $('map-status').textContent = 'Map unavailable. Use the site dropdown, or enter coordinates for a new spot.';
      $('show-all').disabled = true; $('reload-map').disabled = true; return;
    }
    map = L.map('record-map', {scrollWheelZoom: false, zoomAnimation: false, fadeAnimation: false, markerZoomAnimation: false}).setView([37.765, -122.445], 12);
    const tiles = L.tileLayer(config.basemap.url, {...config.basemap.options, updateWhenIdle: false, keepBuffer: 3}).addTo(map);
    window.attachRecordMapRecovery(map, tiles, $('record-map'), $('map-status'), $('reload-map'));
    for (const site of config.sites) {
      const marker = L.marker([site.lat, site.lon], {icon: icon(site.kind), title: site.name, alt: site.name}).addTo(map);
      marker.bindTooltip(el('span', site.name)); marker.on('click', () => selectSite(site.id)); markers.set(site.id, marker);
    }
    map.on('click', event => { if ($('custom-coordinates').checked) placePin(event.latlng.lat, event.latlng.lng); });
    $('show-all').addEventListener('click', () => map.stop().fitBounds(config.sites.map(s => [s.lat, s.lon]), {padding: [25, 25], animate: false}));
  }
  $('site-select').addEventListener('change', e => selectSite(e.target.value));
  $('site-name').addEventListener('input', () => { if (state.location && $('site-select').value === 'new') { state.location.name = $('site-name').value.trim(); showLocation(); } });
  for (const id of ['latitude', 'longitude']) $(id).addEventListener('change', () => {
    if ($('latitude').value !== '' && $('longitude').value !== '') placePin(Number($('latitude').value), Number($('longitude').value), 'manual');
  });
  $('custom-coordinates').addEventListener('change', () => {
    gpsRequest++; $('use-gps').disabled = false; $('gps-status').textContent = '';
    coordinateControls();
    if (!$('custom-coordinates').checked) {
      state.coordinateOverride = null; state.location = sites.has($('site-select').value) ? {...sites.get($('site-select').value)} : null;
      if (newMarker && map) { map.removeLayer(newMarker); newMarker = null; }
      showLocation();
    } else { $('latitude').value = ''; $('longitude').value = ''; }
    markDirty();
  });
  $('use-gps').addEventListener('click', () => {
    if (!navigator.geolocation) { $('gps-status').textContent = 'GPS is unavailable. Enter coordinates or choose a map pin.'; return; }
    const request = ++gpsRequest;
    $('use-gps').disabled = true; $('gps-status').textContent = 'Finding your location…';
    navigator.geolocation.getCurrentPosition(position => {
      if (request !== gpsRequest || state.plan || state.submitted) return;
      $('use-gps').disabled = false;
      const {latitude, longitude, accuracy} = position.coords;
      placePin(latitude, longitude, 'gps', accuracy);
      if (map) map.stop().setView([latitude, longitude], 18, {animate: false});
      $('gps-status').textContent = `GPS accuracy: about ${Math.round(accuracy)} metres. Check that this is the spot you want to record.`;
    }, error => {
      if (request !== gpsRequest) return;
      $('use-gps').disabled = false;
      $('gps-status').textContent = error.code === 1 ? 'Location permission was declined. You can enter coordinates or choose a map pin.' : 'Could not get your location. Try again, enter coordinates, or choose a map pin.';
    }, {enableHighAccuracy: true, timeout: 15000, maximumAge: 0});
  });
  $('record-form').addEventListener('input', markDirty);

  function preview(photo, className = '') {
    const wrapper = el('div', undefined, className);
    const image = el('img'); image.src = photo.url; image.alt = photo.caption || photo.file.name;
    image.addEventListener('error', () => { wrapper.replaceChildren(el('span', 'Preview unavailable · original kept')); }, {once: true});
    wrapper.append(image); return wrapper;
  }
  function renderPhotos() {
    $('photo-list').replaceChildren();
    $('photo-empty').hidden = state.photos.length > 0;
    $('photo-count').textContent = `${state.photos.length} / 12`;
    state.photos.forEach((photo, index) => {
      const row = el('div', undefined, 'photo-row'); row.append(preview(photo, 'photo-preview'));
      const fields = el('div'); fields.append(el('p', `${index + 1}. ${photo.file.name} · ${(photo.file.size / 1024 / 1024).toFixed(1)} MB`, 'filename'));
      const label = el('label', 'Photo purpose'); label.htmlFor = `purpose-${photo.id}`;
      const select = el('select'); select.id = label.htmlFor;
      for (const [key, title] of Object.entries(purposes)) { const option = el('option', title); option.value = key; select.append(option); }
      select.value = photo.purpose; select.addEventListener('change', () => { photo.purpose = select.value; markDirty(); });
      const captionLabel = el('label', 'Caption (optional)'); captionLabel.htmlFor = `caption-${photo.id}`;
      const caption = el('input'); caption.id = captionLabel.htmlFor; caption.maxLength = 300; caption.value = photo.caption; caption.placeholder = 'e.g. Take the stairs beside the sign';
      caption.addEventListener('input', () => { photo.caption = caption.value; });
      const remove = el('button', 'Remove photo'); remove.type = 'button'; remove.setAttribute('aria-label', `Remove ${photo.file.name}`);
      remove.addEventListener('click', () => { URL.revokeObjectURL(photo.url); state.photos = state.photos.filter(p => p.id !== photo.id); renderPhotos(); markDirty(); $('choose-photos').focus(); });
      fields.append(label, select, captionLabel, caption, remove); row.append(fields); $('photo-list').append(row);
    });
  }
  function addPhotos(files) {
    if (state.plan || state.submitted) return;
    const errors = [];
    for (const file of files) {
      if (state.photos.length >= 12) { errors.push('A record can contain up to 12 photos.'); break; }
      if (!/\.(jpe?g|png|webp|heic|heif)$/i.test(file.name) || (file.type && !/^image\/(jpeg|png|webp|heic|heif)$/.test(file.type))) { errors.push(`${file.name}: choose a JPEG, PNG, WebP, HEIC, or HEIF image.`); continue; }
      if (!file.size || file.size > 25 * 1024 * 1024) { errors.push(`${file.name}: photos must be nonempty and no larger than 25 MB.`); continue; }
      if (state.photos.some(p => p.file.name === file.name && p.file.size === file.size && p.file.lastModified === file.lastModified)) { errors.push(`${file.name} is already added.`); continue; }
      state.photos.push({id: crypto.randomUUID(), file, purpose: 'overview', caption: '', url: URL.createObjectURL(file)});
    }
    $('photo-error').textContent = errors.join(' '); renderPhotos(); markDirty();
  }
  $('choose-photos').addEventListener('click', () => $('photo-files').click());
  $('take-photo').addEventListener('click', () => $('camera-file').click());
  for (const id of ['photo-files', 'camera-file']) $(id).addEventListener('change', e => { addPhotos(Array.from(e.target.files)); e.target.value = ''; });

  function report() {
    const location = {...state.location};
    if ($('site-select').value === 'new') location.name = $('site-name').value.trim();
    return {version: 1, plan: state.plan, submitted: state.submitted, id: state.id, newId: state.newId, selectedSite: $('site-select').value, location, coordinateOverride: state.coordinateOverride,
      kind: document.querySelector('input[name=kind]:checked')?.value || 'unsure',
      photographer: $('photographer').value.trim(), photographedOn: $('photo-date').value,
      notes: $('notes').value.trim(), savedAt: new Date().toISOString(),
      photos: state.photos.map((photo, i) => ({id: photo.id, file: photo.file, purpose: photo.purpose, caption: photo.caption.trim(),
        proposedFilename: `${slug(location.name)}_${$('photo-date').value}_${photo.purpose}_${state.id.slice(0, 8)}_${String(i + 1).padStart(2, '0')}.${photo.file.name.split('.').pop().toLowerCase()}`}))};
  }
  $('record-form').addEventListener('submit', event => {
    event.preventDefault();
    if (state.submitted) return;
    if ($('custom-coordinates').checked && $('latitude').value !== '' && $('longitude').value !== '') {
      const lat = Number($('latitude').value), lon = Number($('longitude').value);
      if (!state.coordinateOverride || Math.abs(lat - state.coordinateOverride.lat) > 0.00000051 || Math.abs(lon - state.coordinateOverride.lon) > 0.00000051) placePin(lat, lon, 'manual');
    }
    if (!state.location) { $('map-status').textContent = 'Choose a site or place a pin before reviewing.'; $('site-select').focus(); return; }
    if (!$('photographer').value.trim() || ($('site-select').value === 'new' && !$('site-name').value.trim())) {
      const field = !$('photographer').value.trim() ? $('photographer') : $('site-name'); field.setCustomValidity('Please enter a name.'); field.reportValidity(); field.addEventListener('input', () => field.setCustomValidity(''), {once: true}); return;
    }
    if (!state.photos.length) { $('photo-error').textContent = 'Add at least one photo before reviewing.'; $('choose-photos').focus(); return; }
    const data = report(), content = $('review-content'); content.replaceChildren();
    content.append(el('h3', data.location.name), el('p', `${kinds[data.kind]} · ${data.photographedOn} · ${data.photographer}`));
    content.append(el('p', `${data.location.lat.toFixed(6)}, ${data.location.lon.toFixed(6)} · ${data.location.source}`, 'field-help'));
    if (data.notes) content.append(el('p', data.notes, 'review-copy'));
    data.photos.forEach((photo, i) => { const row = el('div', undefined, 'review-photo'); row.append(preview(state.photos[i])); const text = el('div'); text.append(el('strong', purposes[photo.purpose])); if (photo.caption) text.append(el('p', photo.caption)); text.append(el('p', `Planned filename: ${photo.proposedFilename}`, 'field-help')); row.append(text); content.append(row); });
    $('save-status').textContent = ''; $('review-dialog').showModal();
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
  function writeDraft(data) { return new Promise((resolve, reject) => { const transaction = database.transaction('drafts', 'readwrite'); transaction.objectStore('drafts').put(data, 'current'); transaction.oncomplete = resolve; transaction.onerror = () => reject(transaction.error); transaction.onabort = () => reject(transaction.error); }); }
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
      if (draft && draft.version === 1) {
        state.id = draft.id; state.newId = draft.newId; state.plan = draft.plan || null; state.submitted = draft.submitted || null;
        selectSite(draft.selectedSite, false);
        if (draft.selectedSite === 'new') { $('site-name').value = draft.location.name; placePin(draft.location.lat, draft.location.lon); }
        const kindInput = document.querySelector(`input[name=kind][value=${draft.kind === 'sample' ? 'sample' : 'outfall'}]`);
        document.querySelectorAll('input[name=kind]').forEach(input => { input.checked = false; });
        if (draft.kind === 'sample' || draft.kind === 'outfall') kindInput.checked = true;
        if (draft.coordinateOverride) {
          $('custom-coordinates').checked = true; coordinateControls();
          const c = draft.coordinateOverride; placePin(c.lat, c.lon, c.source, c.accuracy ?? null);
        }
        $('photographer').value = draft.photographer; $('photo-date').value = draft.photographedOn; $('notes').value = draft.notes;
        state.photos = draft.photos.map(p => ({...p, url: URL.createObjectURL(p.file)})); renderPhotos();
        if (map && state.location) map.stop().setView([state.location.lat, state.location.lon], 16, {animate: false});
        $('draft-status').textContent = `Restored your saved draft with ${state.photos.length} photos. This draft exists only on this device.`;
      }
    } catch (error) { $('draft-status').textContent = 'Browser draft storage is unavailable. You can try the form, but keep your original photos and notes.'; }
    finally {
      restoring = false; dirty = false; controls.forEach(c => { c.disabled = false; });
      $('site-name').disabled = $('site-select').value !== 'new'; $('site-name').required = $('site-select').value === 'new';
      coordinateControls();
      $('show-all').disabled = !map; $('reload-map').disabled = !map;
      lockPending();
      if (state.submitted) showSubmitted();
      else if (state.plan) $('draft-status').textContent = 'Submission needs to finish. Review this saved record and choose Submit to collection to retry. Its details are locked to avoid duplicates.';
    }
  }

  function lockPending() {
    if (!state.plan && !state.submitted) return;
    for (const control of $('record-form').elements) control.disabled = !!state.submitted || control.type !== 'submit';
  }
  async function api(path, data, extra = {}) {
    const response = await fetch('/api/record/' + path, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Record-CSRF': csrfToken, ...(extra.headers || {})}, body: data instanceof Blob ? data : JSON.stringify(data)});
    let body;
    try { body = await response.json(); } catch (_) { throw new Error('The server could not finish this step. Keep the draft and retry.'); }
    if (response.status === 401) { connection.unlocked = false; $('access-fields').hidden = false; }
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
      $('access-fields').hidden = !connection.enabled || connection.unlocked;
    } catch (_) { $('connection-status').textContent = 'The collection connection is unavailable. You can still save a draft on this device.'; }
  }
  function showSubmitted() {
    dirty = false; lockPending();
    $('draft-status').textContent = `Submitted ${state.photos.length} photos. Original photos are verified in Drive, and the report and photo links are saved in Google Sheets.`;
    const box = $('submission-links'); box.replaceChildren(); box.hidden = false;
    for (const [title, url] of [['Open photos in Drive', state.submitted.folderUrl], ['Open report sheet', state.submitted.sheetUrl]]) {
      const link = el('a', title); link.href = url; link.target = '_blank'; link.rel = 'noopener'; link.className = 'record-secondary'; box.append(link);
    }
    $('new-record').hidden = false; $('submit-record').disabled = true;
  }
  $('new-record').addEventListener('click', async () => {
    // Only offered after confirmed completion. The shared report remains intact.
    try {
      await new Promise((resolve, reject) => { const tx = database.transaction('drafts', 'readwrite'); tx.objectStore('drafts').delete('current'); tx.oncomplete = resolve; tx.onerror = () => reject(tx.error); });
      dirty = false; location.reload();
    } catch (_) { $('draft-status').textContent = 'Could not clear the completed local draft. Your shared report is safe.'; }
  });
  $('submit-record').addEventListener('click', async () => {
    if (!connection.enabled || state.submitted) return;
    $('submit-record').disabled = true; $('save-draft').disabled = true;
    for (const id of ['close-review', 'back-edit']) $(id).disabled = true;
    const preventClose = event => event.preventDefault(); $('review-dialog').addEventListener('cancel', preventClose);
    try {
      if (!connection.unlocked) {
        await api('unlock', {code: $('access-code').value}); $('access-code').value = ''; connection.unlocked = true; $('access-fields').hidden = true;
      }
      if (!database) database = await openDatabase();
      // Persist originals before beginning network writes, and freeze the report after a plan exists.
      await writeDraft(report());
      if (!state.plan) {
        $('save-status').textContent = 'Preparing original photos…';
        const data = report();
        data.photos = await Promise.all(data.photos.map(async p => ({id: p.id, name: p.file.name, size: p.file.size, purpose: p.purpose, caption: p.caption,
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
          offset = next.offset;
          $('save-status').textContent = `Uploading photo ${i + 1} of ${state.photos.length} · ${Math.round(offset / file.size * 100)}%`;
        }
      }
      $('save-status').textContent = 'Verifying photos and saving the report to Google Sheets…';
      state.submitted = await api('finish', {plan: state.plan});
      try { await writeDraft(report()); } catch (_) { /* Shared submission is confirmed even if local storage is full. */ }
      showSubmitted(); $('review-dialog').close(); $('draft-status').scrollIntoView({block: 'center'});
    } catch (error) {
      $('save-status').textContent = error.message + ' Your saved draft is kept. Retry this same record; completed photos will be reused.';
      if (!connection.unlocked) $('access-fields').hidden = false;
    } finally {
      $('submit-record').disabled = !connection.enabled || !!state.submitted; $('save-draft').disabled = false;
      for (const id of ['close-review', 'back-edit']) $(id).disabled = false;
      $('review-dialog').removeEventListener('cancel', preventClose);
    }
  });

  init();
  loadConnection();
})();
