"""Google-backed Record storage. OAuth credentials never leave the server.

Original images use resumable uploads; each proxied chunk is <= 2 MiB. A signed
plan fixes metadata and generated Drive IDs across retries. Sheets' atomic
batch includes a unique developerMetadata ID to make finalization idempotent.
"""
from __future__ import annotations
import hashlib
import json
import os
import re
import unicodedata
from datetime import date
from urllib.parse import urlparse
from uuid import UUID

import requests
from shared.clock import now_pacific

DRIVE = 'https://www.googleapis.com/drive/v3'
SHEETS = 'https://sheets.googleapis.com/v4/spreadsheets'
CHUNK = 2 * 1024 * 1024
MAX_PHOTO = 25 * 1024 * 1024
PURPOSES = {'overview', 'sampling', 'access', 'signage'}
KINDS = {'sample', 'outfall'}
MIMES = {'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'png': 'image/png', 'webp': 'image/webp', 'heic': 'image/heic', 'heif': 'image/heif'}
REPORT_HEADERS = ['Report ID', 'Photo date', 'Photographer', 'Site ID', 'Site', 'Type', 'Latitude', 'Longitude', 'Coordinate source', 'Notes', 'Photo count', 'Drive folder', 'Recorded at']
PHOTO_HEADERS = ['Report ID', 'Photo ID', 'Site ID', 'Photo date', 'Photographer', 'Purpose', 'Caption', 'Original filename', 'Stored filename', 'Drive file', 'SHA-256']
LEGACY_PHOTO_HEADERS = list(PHOTO_HEADERS)
PHOTO_HEADERS += ['Observations', 'Latitude', 'Longitude', 'Coordinate source', 'GPS accuracy (m)']
V2_PHOTO_HEADERS = list(PHOTO_HEADERS)
PHOTO_HEADERS += ['Photo time (local)']
REQUIRED = ('FLASK_SECRET_KEY', 'RECORD_GOOGLE_CLIENT_ID', 'RECORD_GOOGLE_CLIENT_SECRET', 'RECORD_GOOGLE_REFRESH_TOKEN', 'RECORD_SHEET_ID')


class StorageError(Exception):
    pass


def configured():
    return all(os.environ.get(key) for key in REQUIRED)


def text(value, limit, required=False):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError('A required text field is missing or too long.')
    return value.strip()


def uuid(value):
    return str(UUID(value))


def slug(value):
    clean = unicodedata.normalize('NFKD', value).encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z0-9]+', '-', clean).strip('-')[:70] or 'site'


def photo_location(value):
    if value is None:
        return None
    if not isinstance(value, dict) or value.get('source') not in ('manual', 'gps', 'gps-adjusted', 'map', 'exif'):
        raise ValueError('Invalid photo coordinate source.')
    lat, lon, accuracy = value.get('lat'), value.get('lon'), value.get('accuracy')
    if type(lat) not in (int, float) or type(lon) not in (int, float) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError('Choose valid photo coordinates.')
    if accuracy is not None and (type(accuracy) not in (int, float) or not 0 <= accuracy < float('inf') or value['source'] not in ('gps', 'gps-adjusted')):
        raise ValueError('Invalid photo GPS accuracy.')
    return {'lat': lat, 'lon': lon, 'source': value['source'], 'accuracy': accuracy}


def validate_report(data, inventory):
    if not isinstance(data, dict):
        raise ValueError('Invalid record.')
    rid = uuid(data.get('id'))
    kind = data.get('kind')
    if kind not in KINDS:
        raise ValueError('Choose a location type.')
    photographed = date.fromisoformat(data.get('photographedOn', ''))
    if photographed > now_pacific().date():
        raise ValueError('Photo date cannot be in the future.')
    report_type = data.get('reportType', 'site')
    if report_type not in ('site', 'access'):
        raise ValueError('Choose site or access.')
    selected = data.get('selectedSite')
    if report_type == 'access' and selected == 'new':
        raise ValueError('Choose an existing site for access.')
    if selected == 'new':
        loc = data.get('location') or {}
        lat, lon = float(loc.get('lat')), float(loc.get('lon'))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError('Choose a valid location.')
        location = {'id': 'new-' + uuid(data.get('newId')), 'name': text(loc.get('name'), 120, True),
                    'lat': lat, 'lon': lon, 'source': 'Volunteer-selected pin; needs verification'}
    else:
        location = next((dict(s) for s in inventory if s['id'] == selected), None)
        if not location:
            raise ValueError('Choose a known site or add a new spot.')
    original_location = dict(location)
    if selected != 'new':
        kind = location['kind']
    related_ids = data.get('relatedSiteIds', [])
    if not isinstance(related_ids, list) or len(related_ids) > len(inventory) or any(not isinstance(i, str) for i in related_ids):
        raise ValueError('Invalid related sites.')
    if report_type != 'access' and related_ids:
        raise ValueError('Only access can serve additional sites.')
    related = []
    for sid in dict.fromkeys([selected] + related_ids):
        site = next((s for s in inventory if s['id'] == sid), None)
        if not site and sid != 'new':
            raise ValueError('Unknown related site.')
        if site:
            related.append({'id': site['id'], 'name': site['name'], 'kind': site['kind']})
    if report_type == 'access':
        location.update(lat=None, lon=None, source='Access location not provided')
    override = data.get('coordinateOverride')
    if override is not None:
        if not isinstance(override, dict) or override.get('source') not in ('manual', 'gps', 'gps-adjusted', 'map'):
            raise ValueError('Invalid coordinate source.')
        lat, lon = override.get('lat'), override.get('lon')
        if type(lat) not in (int, float) or type(lon) not in (int, float) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError('Choose valid coordinates.')
        source = {'manual': 'Volunteer-entered coordinates', 'gps': 'Device GPS', 'gps-adjusted': 'Map-adjusted GPS', 'map': 'Volunteer-selected pin'}[override['source']]
        accuracy = override.get('accuracy')
        if accuracy is not None:
            if type(accuracy) not in (int, float) or not 0 <= accuracy < float('inf') or override['source'] not in ('gps', 'gps-adjusted'):
                raise ValueError('Invalid GPS accuracy.')
            source += f' (accuracy ±{accuracy:.0f} m)'
        location.update(lat=lat, lon=lon, source=source + '; report only, needs verification')
        if report_type == 'access':
            location['source'] = 'Access point · ' + location['source']
    photos = data.get('photos')
    if not isinstance(photos, list) or not 1 <= len(photos) <= 12:
        raise ValueError('Add between 1 and 12 photos.')
    out = []
    for i, photo in enumerate(photos):
        if not isinstance(photo, dict):
            raise ValueError('Invalid photo.')
        name = text(photo.get('name'), 255, True)
        ext = name.rsplit('.', 1)[-1].lower()
        size = photo.get('size')
        if ext not in MIMES or type(size) is not int or not 0 < size <= MAX_PHOTO:
            raise ValueError('Choose supported images no larger than 25 MB each.')
        if photo.get('purpose') not in PURPOSES or not re.fullmatch(r'[0-9a-f]{64}', photo.get('sha256', '')):
            raise ValueError('Invalid photo purpose or checksum.')
        purpose = 'access' if report_type == 'access' else photo['purpose']
        per_photo = data.get('version') == 2
        photo_date = date.fromisoformat(photo.get('photographedOn', '' if per_photo else str(photographed)))
        if photo_date > now_pacific().date():
            raise ValueError('Photo date cannot be in the future.')
        photographer = text(photo.get('photographer', '' if per_photo else data.get('photographer')), 100, True)
        precise = photo_location(photo.get('coordinateOverride'))
        date_source = photo.get('dateSource', 'manual')
        if date_source not in ('exif', 'manual', 'suggested', 'camera'):
            raise ValueError('Invalid photo date source.')
        photo_time = text(photo.get('photographedTime', ''), 8)
        if photo_time and not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9])?', photo_time):
            raise ValueError('Invalid photo time.')
        out.append({'photographedTime': photo_time, 'photographer': photographer, 'photographedOn': str(photo_date), 'dateSource': date_source,
                    'observations': text(photo.get('observations', ''), 4000), 'coordinateOverride': precise,
                    'id': uuid(photo.get('id')), 'name': name, 'mime': MIMES[ext], 'size': size,
                    'purpose': purpose, 'caption': text(photo.get('caption', ''), 300),
                    'sha256': photo['sha256'],
                    'filename': f"{slug(location['name'])}_{photo_date}_{purpose}_{rid[:8]}_{i+1:02d}.{ext}"})
    if len({p['id'] for p in out}) != len(out):
        raise ValueError('Duplicate photo identifiers.')
    return {'id': rid, 'location': location, 'kind': kind, 'reportType': report_type,
            'accessName': text(data.get('accessName', ''), 120), 'relatedSites': related,
            'originalLocation': original_location, 'locationReview': 'pending' if override else 'not-requested', 'photographedOn': str(photographed),
            'photographer': text(data.get('photographer'), 100, True), 'notes': text(data.get('notes', ''), 4000), 'photos': out}


def collection_coverage(report_rows, photo_rows, inventory):
    """Count photos only when their report exists in the finalized Reports table."""
    result = {s['id']: {'sitePhotos': 0, 'accessPhotos': 0, 'status': 'empty'} for s in inventory}
    reports = {r[0]: r for r in report_rows if len(r) >= 10}
    seen = set()
    for photo in photo_rows:
        if len(photo) < 6 or (photo[0], photo[1]) in seen:
            continue
        report = reports.get(photo[0])
        if not report or photo[2] != report[3]:
            continue
        seen.add((photo[0], photo[1]))
        access = report[5] == 'Parking & access' or photo[5] == 'access'
        targets = {report[3]}
        if report[5] == 'Parking & access':
            serves = next((line for line in report[9].splitlines() if line.startswith('Serves: ')), '')
            targets.update(re.findall(r'\[([^\]]+)\]', serves))
        for sid in targets & result.keys():
            result[sid]['accessPhotos' if access else 'sitePhotos'] += 1
    for counts in result.values():
        counts['status'] = 'complete' if counts['sitePhotos'] and counts['accessPhotos'] else 'partial' if counts['sitePhotos'] or counts['accessPhotos'] else 'empty'
    return result


def image_signature(content, mime):
    """Reject non-image payloads before the first chunk reaches Drive."""
    if mime == 'image/jpeg':
        return content.startswith(b'\xff\xd8\xff')
    if mime == 'image/png':
        return content.startswith(b'\x89PNG\r\n\x1a\n')
    if mime == 'image/webp':
        return content[:4] == b'RIFF' and content[8:12] == b'WEBP'
    if mime in ('image/heic', 'image/heif'):
        return content[4:8] == b'ftyp' and any(brand in content[8:64] for brand in (b'heic', b'heix', b'hevc', b'hevx', b'mif1', b'msf1'))
    return False


def fingerprint(report):
    return hashlib.sha256(json.dumps(report, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


class GoogleStore:
    def __init__(self):
        self.http = requests.Session()
        try:
            response = self.http.post('https://oauth2.googleapis.com/token', data={
                'client_id': os.environ['RECORD_GOOGLE_CLIENT_ID'],
                'client_secret': os.environ['RECORD_GOOGLE_CLIENT_SECRET'],
                'refresh_token': os.environ['RECORD_GOOGLE_REFRESH_TOKEN'], 'grant_type': 'refresh_token'}, timeout=20)
            response.raise_for_status()
            self.http.headers['Authorization'] = 'Bearer ' + response.json()['access_token']
        except (requests.RequestException, KeyError, ValueError) as exc:
            raise StorageError('Google authorization is unavailable. Keep this page open and retry.') from exc
        self.sheet = os.environ.get('RECORD_SHEET_ID', '')

    def request(self, method, url, **kwargs):
        try:
            response = self.http.request(method, url, timeout=kwargs.pop("timeout", 35), **kwargs)
            response.raise_for_status()
            return response
        except requests.RequestException as exc:
            # Never send upstream response bodies, credentials, or upload URLs to logs/UI.
            raise StorageError('Google could not finish this step. Keep your draft and retry.') from exc

    def json(self, method, url, **kwargs):
        return self.request(method, url, **kwargs).json()

    def connection_health(self):
        root = os.environ.get('RECORD_DRIVE_ROOT_ID', '1_6XC-BmAqGm58kdHzRbdvldvo4MHWq85')
        folder = self.json('GET', DRIVE + '/files/' + root, params={'fields': 'trashed,mimeType,capabilities(canAddChildren)', 'supportsAllDrives': 'true'}, timeout=8)
        sheet = self.json('GET', DRIVE + '/files/' + self.sheet, params={'fields': 'trashed,capabilities(canEdit)', 'supportsAllDrives': 'true'}, timeout=8)
        if folder.get('trashed') or folder.get('mimeType') != 'application/vnd.google-apps.folder' or not folder.get('capabilities', {}).get('canAddChildren'):
            raise StorageError('The collection folder is unavailable or uploads are not permitted. Check its Drive access.')
        if sheet.get('trashed') or not sheet.get('capabilities', {}).get('canEdit'):
            raise StorageError('The collection Sheet is unavailable or cannot be edited. Check its Drive access.')
        data = self.json('GET', f'{SHEETS}/{self.sheet}/values:batchGet', params={'ranges': ['Reports!A1:M1', 'Photos!A1:Q1']}, timeout=8)
        tables = [r.get('values', []) for r in data.get('valueRanges', [])]
        if len(tables) != 2 or not all(tables) or tables[0][0] != REPORT_HEADERS or tables[1][0] not in (PHOTO_HEADERS, LEGACY_PHOTO_HEADERS, V2_PHOTO_HEADERS):
            raise StorageError('Collection Sheet columns need coordinator review.')
        return {'ok': True, 'message': 'Google authorization, folder access, and Sheet access checked. No test files were created.'}

    def folder(self, parent, name):
        safe = name.replace('\\', '\\\\').replace("'", "\\'")
        q = f"'{parent}' in parents and trashed=false and mimeType='application/vnd.google-apps.folder' and name='{safe}'"
        found = self.json('GET', DRIVE + '/files', params={'q': q, 'fields': 'files(id)', 'pageSize': 100, 'supportsAllDrives': 'true', 'includeItemsFromAllDrives': 'true'})['files']
        if found:
            return found[0]['id']
        return self.json('POST', DRIVE + '/files', params={'supportsAllDrives': 'true'}, json={'name': name, 'mimeType': 'application/vnd.google-apps.folder', 'parents': [parent]})['id']

    def sheet_layout(self):
        meta = self.json('GET', f'{SHEETS}/{self.sheet}', params={'fields': 'sheets.properties'})
        tabs = {s['properties']['title']: s['properties']['sheetId'] for s in meta['sheets']}
        if not {'Reports', 'Photos'} <= tabs.keys():
            raise StorageError('The Google Sheet needs Reports and Photos tabs. Ask the coordinator to finish setup.')
        for name, headers in [('Reports', REPORT_HEADERS), ('Photos', PHOTO_HEADERS)]:
            values = self.json('GET', f"{SHEETS}/{self.sheet}/values/{name}!A1:{chr(64+len(headers))}1").get('values', [])
            if name == 'Photos' and values in ([LEGACY_PHOTO_HEADERS], [V2_PHOTO_HEADERS]):
                properties = next(s['properties'] for s in meta['sheets'] if s['properties']['title'] == 'Photos')
                columns = properties.get('gridProperties', {}).get('columnCount', len(PHOTO_HEADERS))
                if columns < len(PHOTO_HEADERS):
                    self.json('POST', f'{SHEETS}/{self.sheet}:batchUpdate', json={'requests': [{'appendDimension': {'sheetId': tabs['Photos'], 'dimension': 'COLUMNS', 'length': len(PHOTO_HEADERS)-columns}}]})
                # Append fields only after verifying the entire legacy header. Preserve existing rows.
                self.json('PUT', f'{SHEETS}/{self.sheet}/values/Photos!{chr(65+len(values[0]))}1:Q1',
                          params={'valueInputOption': 'RAW'}, json={'values': [PHOTO_HEADERS[len(values[0]):]]})
                values = [PHOTO_HEADERS]
            if not values or values[0] != headers:
                raise StorageError('The Google Sheet headers need coordinator review before submitting.')
        return tabs

    def coverage(self, inventory):
        data = self.json('GET', f'{SHEETS}/{self.sheet}/values:batchGet', params={
            'ranges': ['Reports!A1:M10001', 'Photos!A1:F10001']})
        ranges = data.get('valueRanges', [])
        if len(ranges) != 2:
            raise StorageError('Collection status unavailable.')
        reports, photos = [r.get('values', []) for r in ranges]
        if not reports or reports[0] != REPORT_HEADERS or not photos or photos[0] != PHOTO_HEADERS[:6] or max(len(reports), len(photos)) >= 10001:
            raise StorageError('Collection status needs coordinator review.')
        from features.learn.photo_manager import management_rows, latest_edits
        _, audit = management_rows(self)
        edits = latest_edits(audit)
        active = [p for p in photos[1:] if len(p) >= 2 and not edits.get((p[0], p[1]), {}).get('details', {}).get('archived', False)]
        return collection_coverage(reports[1:], active, inventory)

    def plan(self, report):
        tabs = self.sheet_layout()  # Fail before creating folders or uploading if setup is incomplete.
        root = os.environ.get('RECORD_DRIVE_ROOT_ID', '1_6XC-BmAqGm58kdHzRbdvldvo4MHWq85')
        category = {'sample': 'Sample Sites', 'outfall': 'Outfalls', 'unsure': 'Unverified Spots'}[report['kind']]
        if report.get('reportType') == 'access':
            parent = self.folder(root, 'Parking & Access')
            folder = self.folder(parent, f"{report.get('accessName') or report['location']['name']} [access-{report['id']}]")
        else:
            parent = self.folder(root, category)
            folder = self.folder(parent, f"{report['location']['name']} [{report['location']['id']}]")
        ids = self.json('GET', DRIVE + '/files/generateIds', params={'count': len(report['photos']), 'space': 'drive', 'type': 'files'})['ids']
        return {'report': report, 'fingerprint': fingerprint(report), 'folder': folder, 'fileIds': ids, 'tabs': tabs, 'sheet': self.sheet, 'recordedAt': now_pacific().isoformat()}

    def file(self, fid):
        response = self.http.get(DRIVE + '/files/' + fid, params={'fields': 'id,name,size,mimeType,parents,appProperties,sha256Checksum,webViewLink,trashed', 'supportsAllDrives': 'true'}, timeout=20)
        if response.status_code == 404:
            return None
        if not response.ok:
            raise StorageError('Could not verify the uploaded photo. Keep your draft and retry.')
        return response.json()

    def verify_photo(self, plan, index, file):
        photo = plan['report']['photos'][index]
        return bool(file and not file.get('trashed') and file.get('size') == str(photo['size'])
                    and plan['folder'] in file.get('parents', [])
                    and file.get('sha256Checksum') == photo['sha256']
                    and file.get('name') == photo['filename']
                    and file.get('appProperties', {}).get('recordHash') == plan['fingerprint'])

    def begin_photo(self, plan, index):
        photo = plan['report']['photos'][index]
        existing = self.file(plan['fileIds'][index])
        if existing:
            if not self.verify_photo(plan, index, existing):
                raise StorageError('An existing photo does not match this record. Keep this page open and ask the coordinator to review.')
            return None
        response = self.request('POST', 'https://www.googleapis.com/upload/drive/v3/files', params={'uploadType': 'resumable', 'supportsAllDrives': 'true'}, headers={'X-Upload-Content-Type': photo['mime'], 'X-Upload-Content-Length': str(photo['size'])}, json={
            'id': plan['fileIds'][index], 'name': photo['filename'], 'mimeType': photo['mime'], 'parents': [plan['folder']],
            'description': f"{photo.get('observations') or photo['caption']}\nPhotographer: {photo.get('photographer', plan['report']['photographer'])}\nDate: {photo.get('photographedOn', plan['report']['photographedOn'])}\nPhoto location: {json.dumps(photo.get('coordinateOverride'))}\nPurpose: {photo['purpose']}\nReport: {plan['report']['id']}",
            'appProperties': {'recordId': plan['report']['id'], 'photoId': photo['id'], 'recordHash': plan['fingerprint']}})
        url = response.headers.get('Location', '')
        parsed = urlparse(url)
        if parsed.scheme != 'https' or parsed.netloc != 'www.googleapis.com' or not parsed.path.startswith('/upload/'):
            raise StorageError('Google did not return a valid upload session.')
        return url

    def chunk(self, url, size, offset, content):
        # URL comes exclusively from a server-signed upload token, never a raw client URL.
        response = self.http.put(url, data=content, headers={'Content-Type': 'application/octet-stream', 'Content-Range': f'bytes {offset}-{offset+len(content)-1}/{size}'}, timeout=35, allow_redirects=False)
        if response.status_code in (200, 201):
            return size
        if response.status_code == 308:
            match = re.fullmatch(r'bytes=0-(\d+)', response.headers.get('Range', ''))
            return int(match[1]) + 1 if match else 0
        raise StorageError('Photo transfer was interrupted. Retry submission to resume completed photos.')

    def completed(self, plan):
        mid = int(hashlib.sha256(plan['report']['id'].encode()).hexdigest()[:8], 16) % 2147483646 + 1
        response = self.http.get(f'{SHEETS}/{self.sheet}/developerMetadata/{mid}', timeout=20)
        if response.status_code == 404:
            return mid, False
        if not response.ok:
            raise StorageError('Could not check the report status. Retry before creating another record.')
        value = response.json()
        if value.get('metadataKey') != plan['report']['id'] or value.get('metadataValue') != plan['fingerprint']:
            raise StorageError('This report identifier already has different content. Ask the coordinator to review.')
        return mid, True

    def finish(self, plan):
        mid, done = self.completed(plan)
        result = {'reportId': plan['report']['id'], 'folderUrl': 'https://drive.google.com/drive/folders/' + plan['folder'], 'sheetUrl': 'https://docs.google.com/spreadsheets/d/' + self.sheet}
        if done:
            return result
        for i, fid in enumerate(plan['fileIds']):
            if not self.verify_photo(plan, i, self.file(fid)):
                raise StorageError('Not all original photos are verified in Drive yet. Retry submission.')
        r = plan['report']; loc = r['location']
        notes = r['notes']
        record_type = r['kind']
        if r.get('reportType') == 'access':
            record_type = 'Parking & access'
            serves = '; '.join(f"{s['name']} [{s['id']}]" for s in r['relatedSites'])
            notes = f"Access: {r.get('accessName') or 'Parking & access'}\nServes: {serves}\n\n{notes}"
        elif r.get('locationReview') == 'pending':
            old = r['originalLocation']
            notes = f"Suggested site correction — pending coordinator review.\nOriginal reference: {old['lat']}, {old['lon']}\n\n{notes}"
        row = [r['id'], r['photographedOn'], r['photographer'], loc['id'], loc['name'], record_type, loc['lat'] if loc['lat'] is not None else '', loc['lon'] if loc['lon'] is not None else '', loc['source'], notes, len(r['photos']), result['folderUrl'], plan['recordedAt']]
        photos = [[r['id'], p['id'], loc['id'], p.get('photographedOn', r['photographedOn']), p.get('photographer', r['photographer']), p['purpose'], p['caption'], p['name'], p['filename'], 'https://drive.google.com/file/d/' + fid + '/view', p['sha256']] for p, fid in zip(r['photos'], plan['fileIds'])]
        for photo_row, photo in zip(photos, r['photos']):
            precise = photo.get('coordinateOverride') or {}
            photo_row.extend([photo.get('observations', ''), precise.get('lat', ''), precise.get('lon', ''),
                        precise.get('source', '') + ('; suggested position, needs review' if precise and r.get('reportType', 'site') == 'site' else ''),
                        precise.get('accuracy') if precise.get('accuracy') is not None else '', photo.get('photographedTime', '')])
        def cells(rows):
            # Explicit stringValue prevents spreadsheet formula injection in volunteer text.
            return [{'values': [{'userEnteredValue': {'stringValue': str(v)}} for v in row]} for row in rows]
        batch = [
            {'createDeveloperMetadata': {'developerMetadata': {'metadataId': mid, 'metadataKey': r['id'], 'metadataValue': plan['fingerprint'], 'visibility': 'DOCUMENT', 'location': {'spreadsheet': True}}}},
            {'appendCells': {'sheetId': plan['tabs']['Reports'], 'rows': cells([row]), 'fields': 'userEnteredValue'}},
            {'appendCells': {'sheetId': plan['tabs']['Photos'], 'rows': cells(photos), 'fields': 'userEnteredValue'}},
        ]
        try:
            self.json('POST', f'{SHEETS}/{self.sheet}:batchUpdate', json={'requests': batch})
        except StorageError:
            if not self.completed(plan)[1]:
                raise
        return result
