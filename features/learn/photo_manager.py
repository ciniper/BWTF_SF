"""Coordinator photo catalog with append-only Sheet edits; Drive originals stay intact."""
import hashlib
import json
import os
import re
from datetime import date
from features.learn.record_store import GoogleStore, StorageError, DRIVE, SHEETS, REPORT_HEADERS, PHOTO_HEADERS, LEGACY_PHOTO_HEADERS, V2_PHOTO_HEADERS, text, photo_location, uuid
from shared.clock import now_pacific

TAB = 'Photo management'
EDIT_FIELDS = {'title', 'photographer', 'photographedOn', 'observations', 'location', 'review', 'reviewNote', 'archived', 'duplicate'}
HEADERS = ['Operation ID', 'Report ID', 'Photo ID', 'Revision', 'Edited at', 'Editor', 'Photo details JSON']


def management_rows(store):
    meta = store.json('GET', f'{SHEETS}/{store.sheet}', params={'fields': 'sheets.properties'})
    sheet = next((s['properties'] for s in meta['sheets'] if s['properties']['title'] == TAB), None)
    if sheet is None:
        return None, []
    rows = store.json('GET', f"{SHEETS}/{store.sheet}/values/'{TAB}'!A1:G10001").get('values', [])
    if not rows or rows[0] != HEADERS or len(rows) >= 10001:
        raise StorageError('Photo management headers or size need coordinator review.')
    return sheet['sheetId'], rows[1:]


def latest_edits(rows):
    edits = {}
    for row in rows:
        if len(row) != 7:
            raise StorageError('An audit row is incomplete. Ask the coordinator to review it.')
        try:
            key = (row[1], row[2]); revision = int(row[3]); details = json.loads(row[6])
            if not isinstance(details, dict) or set(details) != EDIT_FIELDS or revision < 1 or type(details.get('archived')) is not bool or type(details.get('duplicate')) is not bool:
                raise ValueError()
            if key in edits and edits[key]['revision'] >= revision:
                if edits[key]['revision'] == revision:
                    raise ValueError()
                continue
            edits[key] = {'revision': revision, 'details': details, 'editedAt': row[4], 'editor': row[5], 'operationId': row[0]}
        except (ValueError, TypeError):
            raise StorageError('An audit row needs coordinator review.')
    return edits


def read_catalog(store, inventory):
    data = store.json('GET', f'{SHEETS}/{store.sheet}/values:batchGet', params={'ranges': ['Reports!A1:M10001', 'Photos!A1:Q10001']})
    tables = [r.get('values', []) for r in data.get('valueRanges', [])]
    if len(tables) != 2 or any(not t or len(t) >= 10001 for t in tables) or tables[0][0] != REPORT_HEADERS or tables[1][0] not in (PHOTO_HEADERS, LEGACY_PHOTO_HEADERS, V2_PHOTO_HEADERS):
        raise StorageError('Collection headers or size need coordinator review.')
    tab, audit = management_rows(store); edits = latest_edits(audit)
    reports = {r[0]: dict(zip(REPORT_HEADERS, r)) for r in tables[0][1:] if len(r) >= 10}
    registry = {s['id']: s['name'] for s in inventory}; photos = []; seen = set()
    for row in tables[1][1:]:
        if len(row) < 11 or row[0] not in reports:
            continue
        p = dict(zip(PHOTO_HEADERS, row)); r = reports[row[0]]; key = (row[0], row[1])
        if key in seen:
            raise StorageError('Duplicate photo rows need coordinator review.')
        seen.add(key)
        if p['Site ID'] != r['Site ID']:
            raise StorageError('Photo and report site IDs disagree.')
        match = re.fullmatch(r'https://drive\.google\.com/file/d/([A-Za-z0-9_-]+)/view', p['Drive file'])
        if not match:
            raise StorageError('A photo link needs coordinator review.')
        access = r['Type'] == 'Parking & access' or p['Purpose'] == 'access'
        access_name = ''
        if access:
            access_name = next((line.removeprefix('Access: ').strip() for line in r['Notes'].splitlines() if line.startswith('Access: ')), '')
        related = {p['Site ID']}
        if r['Type'] == 'Parking & access':
            serves = next((line for line in r['Notes'].splitlines() if line.startswith('Serves: ')), '')
            related.update(sid for sid in re.findall(r'\[([^\]]+)\]', serves) if sid in registry)
        loc = None
        try:
            if p.get('Latitude', '') != '' and p.get('Longitude', '') != '':
                lat, lon = float(p['Latitude']), float(p['Longitude'])
                if -90 <= lat <= 90 and -180 <= lon <= 180:
                    loc = {'lat': lat, 'lon': lon, 'source': p.get('Coordinate source', '')}
        except (ValueError, TypeError):
            pass
        details = {'title': p['Stored filename'] or p['Original filename'], 'photographer': p['Photographer'], 'photographedOn': p['Photo date'],
                   'observations': p.get('Observations') or p['Caption'], 'location': loc,
                   'review': 'pending' if loc else 'none', 'reviewNote': '', 'archived': False, 'duplicate': False}
        edit = edits.get(key)
        if edit:
            details.update(edit['details'])
        photos.append({'reportId': row[0], 'photoId': row[1], 'siteId': p['Site ID'], 'site': r['Site'],
                       'photographedTime': p.get('Photo time (local)', ''), 'accessName': access_name, 'relatedSiteIds': sorted(related), 'category': 'access' if access else 'site',
                       'driveUrl': p['Drive file'], 'fileId': match[1], 'originalFolderUrl': r.get('Drive folder', ''), 'storedFilename': p['Stored filename'],
                       'checksum': p['SHA-256'], 'revision': edit['revision'] if edit else 0,
                       'editedAt': edit['editedAt'] if edit else None, 'editor': edit['editor'] if edit else None, **details})
    return photos, tab, audit


def validate_edit(data, original):
    editor = text(data.get('editor'), 100, True)
    photographed = date.fromisoformat(data.get('photographedOn', ''))
    if photographed > now_pacific().date():
        raise ValueError('Photo date cannot be in the future.')
    location = data.get('location')
    if location is not None:
        # Preserve provenance unless a coordinator actually changes coordinates.
        old = original.get('location')
        checked = photo_location({'lat': location.get('lat'), 'lon': location.get('lon'), 'source': 'manual'})
        location = old if old and (old['lat'], old['lon']) == (checked['lat'], checked['lon']) else {'lat': checked['lat'], 'lon': checked['lon'], 'source': 'Coordinator-entered coordinates'}
    review = data.get('review')
    if review not in ('none', 'pending', 'approved', 'rejected') or (location is None and review != 'none') or (location is not None and review == 'none'):
        raise ValueError('Choose a valid location review status.')
    for field in ('archived', 'duplicate'):
        if type(data.get(field)) is not bool:
            raise ValueError('Invalid photo status.')
    details = {k: text(data.get(k, ''), limit, required) for k, limit, required in [
        ('title', 255, True), ('photographer', 100, True), ('observations', 4000, False), ('reviewNote', 1000, False)]}
    details.update(photographedOn=str(photographed), location=location, review=review, archived=data['archived'], duplicate=data['duplicate'])
    return editor, details


def ensure_audit(store):
    tab, _ = management_rows(store)
    if tab is not None:
        return tab
    # Deterministic ID: concurrent first writers cannot create two audit tabs.
    tab = 1904172601
    cells = [{'userEnteredValue': {'stringValue': h}} for h in HEADERS]
    try:
        store.json('POST', f'{SHEETS}/{store.sheet}:batchUpdate', json={'requests': [
            {'addSheet': {'properties': {'sheetId': tab, 'title': TAB, 'gridProperties': {'columnCount': 7, 'rowCount': 1000, 'frozenRowCount': 1}}}},
            {'updateCells': {'start': {'sheetId': tab, 'rowIndex': 0, 'columnIndex': 0}, 'rows': [{'values': cells}], 'fields': 'userEnteredValue'}}]})
    except StorageError:
        existing, _ = management_rows(store)
        if existing is None:
            raise
        return existing
    return tab



class ArchiveSyncError(StorageError):
    """The audit saved, but the Drive move still needs a retry."""


def sync_archive(store, photo):
    """Reconcile with the latest audit, including retries of older operations."""
    match = re.fullmatch(r'https://drive\.google\.com/drive/folders/([A-Za-z0-9_-]+)', photo.get('originalFolderUrl', ''))
    if not match:
        raise StorageError('Original folder is missing.')
    original = match[1]
    root = os.environ.get('RECORD_DRIVE_ROOT_ID', '1_6XC-BmAqGm58kdHzRbdvldvo4MHWq85')
    archive = store.folder(root, 'Archived Photos')
    url = f"{DRIVE}/files/{photo['fileId']}"
    params = {'fields': 'id,parents,trashed', 'supportsAllDrives': True}
    key = (photo['reportId'], photo['photoId'])
    # If a concurrent coordinator changes the status during the move, reconcile
    # again rather than allowing an old operation retry to undo a newer restore.
    for _ in range(3):
        _, rows = management_rows(store)
        edit = latest_edits(rows).get(key)
        archived = edit['details']['archived'] if edit else False
        target, source = (archive, original) if archived else (original, archive)
        metadata = store.json('GET', url, params=params)
        parents = metadata.get('parents', [])
        if metadata.get('trashed') or not ({source, target} & set(parents)):
            raise StorageError('Photo was moved outside its managed folders.')
        if target not in parents or source in parents:
            move = dict(params)
            if target not in parents:
                move['addParents'] = target
            if source in parents:
                move['removeParents'] = source
            store.json('PATCH', url, params=move, json={})
        verified = store.json('GET', url, params=params)
        if target not in verified.get('parents', []) or source in verified.get('parents', []):
            raise StorageError('Drive move was not confirmed.')
        _, rows = management_rows(store)
        latest = latest_edits(rows).get(key)
        if (latest['details']['archived'] if latest else False) == archived:
            return
    raise StorageError('Archive status changed during the move.')


def finish_save(store, photo, details, audit, revision):
    # Ordinary label edits need no Drive calls unless this photo has an archive
    # history (which may include a previously interrupted move).
    was_archived = any(r[1:3] == [photo['reportId'], photo['photoId']] and
                       json.loads(r[6]).get('archived') for r in audit)
    if details['archived'] or photo['archived'] or was_archived:
        try:
            sync_archive(store, photo)
        except StorageError as exc:
            raise ArchiveSyncError('Changes saved, but the Drive move was not confirmed. Press Save changes again to retry.') from exc
    return {'ok': True, 'revision': revision}


def save_edit(store, data, inventory):
    operation = uuid(data.get('operationId'))
    photos, tab, audit = read_catalog(store, inventory)
    photo = next((p for p in photos if p['photoId'] == data.get('photoId') and p['reportId'] == data.get('reportId')), None)
    if photo is None:
        raise ValueError('Photo not found in the collection.')
    editor, details = validate_edit(data, photo)
    prior = next((r for r in audit if r[0] == operation), None)
    if prior:
        if prior[1:3] == [photo['reportId'], photo['photoId']] and prior[5] == editor and json.loads(prior[6]) == details:
            return finish_save(store, photo, details, audit, int(prior[3]))
        raise ValueError('That operation ID already has different changes.')
    if type(data.get('revision')) is not int or data['revision'] != photo['revision']:
        raise ValueError('This photo changed since you opened it. Refresh before editing.')
    tab = tab if tab is not None else ensure_audit(store)
    revision = photo['revision'] + 1
    key = f"photo-edit:{photo['reportId']}:{photo['photoId']}:{revision}"
    mid = int(hashlib.sha256(key.encode()).hexdigest()[:8], 16) % 2147483646 + 1
    row = [operation, photo['reportId'], photo['photoId'], str(revision), now_pacific().isoformat(), editor, json.dumps(details, separators=(',', ':'))]
    try:
        store.json('POST', f'{SHEETS}/{store.sheet}:batchUpdate', json={'requests': [
            {'createDeveloperMetadata': {'developerMetadata': {'metadataId': mid, 'metadataKey': key, 'metadataValue': operation, 'visibility': 'DOCUMENT', 'location': {'spreadsheet': True}}}},
            {'appendCells': {'sheetId': tab, 'rows': [{'values': [{'userEnteredValue': {'stringValue': v}} for v in row]}], 'fields': 'userEnteredValue'}}]})
    except StorageError:
        _, rows = management_rows(store)
        if any(r[0] == operation and r[1:3] == row[1:3] and r[6] == row[6] for r in rows):
            return finish_save(store, photo, details, audit, revision)
        raise StorageError('Save was not confirmed or another coordinator edited this photo. Refresh before retrying.')
    return finish_save(store, photo, details, audit, revision)
