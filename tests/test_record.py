"""Record boundaries: inventory identity, untrusted payloads, auth and atomic persistence."""
from unittest.mock import Mock, patch
import pytest
from app.wsgi import create_app
from features.learn.record import record_sites
from features.learn import record_store as S


@pytest.fixture
def payload():
    return {'id': '10000000-0000-4000-8000-000000000001', 'selectedSite': 'sample-4607', 'kind': 'sample', 'photographedOn': '2026-11-13', 'photographer': 'Chase', 'notes': '=IMPORTXML("bad")', 'photos': [
        {'id': '20000000-0000-4000-8000-000000000001', 'name': 'IMG_01.JPG', 'size': 400, 'sha256': 'a'*64, 'purpose': 'access', 'caption': 'Stairs'}]}


def test_existing_location_is_canonical(payload):
    payload['location'] = {'lat': 0, 'lon': 0, 'name': 'wrong'}
    record = S.validate_report(payload, record_sites())
    assert record['location']['name'] == 'China Beach'
    assert record['location']['lat'] == 37.788167
    assert record['photos'][0]['filename'].startswith('china-beach_2026-11-13_access_')
    assert len({s['id'] for s in record_sites()}) == len(record_sites())


@pytest.mark.parametrize('field,value', [('kind', 'combined-sewer'), ('selectedSite', 'unknown'), ('photographer', ' '), ('photographedOn', '2999-01-01'), ('photos', [])])
def test_invalid_records(payload, field, value):
    payload[field] = value
    with pytest.raises((ValueError, TypeError)):
        S.validate_report(payload, record_sites())


@pytest.mark.parametrize('field,value', [('size', S.MAX_PHOTO+1), ('size', True), ('name', 'evil.svg'), ('sha256', 'bad'), ('purpose', 'conditions')])
def test_invalid_photos(payload, field, value):
    payload['photos'][0][field] = value
    with pytest.raises(ValueError):
        S.validate_report(payload, record_sites())


def test_new_pin_requires_valid_coordinates(payload):
    payload.update(selectedSite='new', newId=payload['id'], location={'name': 'Unknown pipe', 'lat': float('nan'), 'lon': -122.4})
    with pytest.raises(ValueError):
        S.validate_report(payload, record_sites())
    payload['location']['lat'] = 37.78
    assert 'needs verification' in S.validate_report(payload, record_sites())['location']['source']


@pytest.fixture
def client(monkeypatch):
    for key in S.REQUIRED:
        monkeypatch.setenv(key, 'test-only-not-a-real-credential')
    app = create_app(); app.config.update(TESTING=True)
    return app.test_client()


def authorize(client):
    csrf = client.get('/api/record/config').json['csrf']
    headers = {'X-Record-CSRF': csrf}
    return headers


def test_config_disabled_by_default(client, monkeypatch):
    monkeypatch.delenv('RECORD_GOOGLE_REFRESH_TOKEN')
    assert not client.get('/api/record/config').json['enabled']
    assert client.post('/api/record/plan', json={}).status_code == 503


def test_public_upload_requires_csrf_and_same_origin(client, payload):
    assert client.post('/api/record/plan', json=payload).status_code == 403
    csrf = client.get('/api/record/config').json['csrf']
    store = Mock(); store.plan.return_value = make_plan(payload)
    with patch('features.learn.record_routes.GoogleStore', return_value=store):
        assert client.post('/api/record/plan', json=payload, headers={'X-Record-CSRF': csrf}).status_code == 200
    headers = authorize(client)
    assert client.post('/api/record/plan', json=payload, headers={**headers, 'Origin': 'https://untrusted.example'}).status_code == 403
    assert client.post('/api/record/photo', json={'plan': 'forged', 'index': 0}, headers=headers).status_code == 400


def test_registered_page_and_siblings(client):
    response = client.get('/learn/record')
    assert response.status_code == 200
    assert b'Collect a sample' in response.data and b'Record' in response.data
    assert b'capture="environment"' in response.data
    assert b'id="connection-status">Checking the photo collection connection' in response.data  # runtime status, not build-title text
    assert b'name="conditions"' not in response.data


def make_plan(payload):
    report = S.validate_report(payload, record_sites())
    return {'report': report, 'fingerprint': S.fingerprint(report), 'folder': 'folder', 'fileIds': ['file'], 'tabs': {'Reports': 0, 'Photos': 1}, 'sheet': 'sheet', 'recordedAt': '2026-12-04'}


def store_without_network():
    store = object.__new__(S.GoogleStore); store.sheet = 'sheet'; store.http = Mock(); return store


def test_finish_atomic_and_formula_safe(payload):
    store = store_without_network(); plan = make_plan(payload)
    store.completed = Mock(return_value=(123, False)); store.file = Mock(return_value={}); store.verify_photo = Mock(return_value=True); store.json = Mock()
    result = store.finish(plan)
    batch = store.json.call_args.kwargs['json']['requests']
    assert [next(iter(r)) for r in batch] == ['createDeveloperMetadata', 'appendCells', 'appendCells']
    assert batch[1]['appendCells']['rows'][0]['values'][9] == {'userEnteredValue': {'stringValue': payload['notes']}}
    assert result['reportId'] == payload['id']


def test_finish_retry_does_not_append(payload):
    store = store_without_network(); store.completed = Mock(return_value=(123, True)); store.json = Mock()
    store.finish(make_plan(payload)); store.json.assert_not_called()


def test_finish_waits_for_all_photos(payload):
    store = store_without_network(); store.completed = Mock(return_value=(123, False)); store.file = Mock(return_value=None); store.json = Mock()
    with pytest.raises(S.StorageError, match='Not all'):
        store.finish(make_plan(payload))
    store.json.assert_not_called()


def test_checks_original_checksum_and_parent(payload):
    store = store_without_network(); plan = make_plan(payload); photo = plan['report']['photos'][0]
    file = {'size': str(photo['size']), 'name': photo['filename'], 'parents': ['folder'], 'sha256Checksum': photo['sha256'], 'appProperties': {'recordHash': plan['fingerprint']}}
    assert store.verify_photo(plan, 0, file)
    file['sha256Checksum'] = 'b'*64
    assert not store.verify_photo(plan, 0, file)


def test_chunk_is_bounded_and_signed(client):
    headers = authorize(client)
    assert client.post('/api/record/chunk', data=b'x' * (S.CHUNK+65537), headers=headers).status_code == 413
    assert client.post('/api/record/chunk', data=b'test', headers={**headers, 'X-Record-Upload': 'forged', 'X-Record-Offset': '0'}).status_code == 400


def test_full_api_flow_with_google_boundary_mocked(client, payload):
    headers = authorize(client)
    store = Mock(); store.plan.return_value = make_plan(payload)
    store.plan.return_value['sheet'] = 'test-only-not-a-real-credential'
    store.begin_photo.return_value = 'https://www.googleapis.com/upload/session'
    store.chunk.return_value = 400
    store.finish.return_value = {'reportId': payload['id'], 'folderUrl': 'https://drive.google.com/drive/folders/folder', 'sheetUrl': 'https://docs.google.com/spreadsheets/d/sheet'}
    with patch('features.learn.record_routes.GoogleStore', return_value=store):
        token = client.post('/api/record/plan', json=payload, headers=headers).json['plan']
        upload = client.post('/api/record/photo', json={'plan': token, 'index': 0}, headers=headers).json
        response = client.post('/api/record/chunk', data=b'\xff\xd8\xff' + b'x'*397, headers={**headers, 'X-Record-Upload': upload['upload'], 'X-Record-Offset': '0'})
        assert response.json == {'offset': 400}
        response = client.post('/api/record/finish', json={'plan': token}, headers=headers)
        assert response.json['ok'] and response.json['reportId'] == payload['id']
        assert 'no-store' in response.headers['Cache-Control']


def test_non_image_bytes_rejected():
    assert not S.image_signature(b'<html><script>bad</script>', 'image/jpeg')
    assert S.image_signature(b'\xff\xd8\xffabc', 'image/jpeg')
    assert S.image_signature(b'\x89PNG\r\n\x1a\nabc', 'image/png')


def test_sheet_timeout_reconciles_committed_batch(payload):
    store = store_without_network(); store.completed = Mock(side_effect=[(123, False), (123, True)])
    store.file = Mock(return_value={}); store.verify_photo = Mock(return_value=True)
    store.json = Mock(side_effect=S.StorageError('timeout'))
    assert store.finish(make_plan(payload))['reportId'] == payload['id']
    assert store.json.call_count == 1


def test_report_coordinates_override_without_changing_site_registry(payload):
    inventory = record_sites()
    payload['coordinateOverride'] = {'lat': 37.789, 'lon': -122.49, 'source': 'gps', 'accuracy': 12.5}
    report = S.validate_report(payload, inventory)
    assert report['location']['lat'] == 37.789
    assert 'Device GPS (accuracy ±12 m)' in report['location']['source']
    assert report['location']['name'] == 'China Beach'
    assert next(s for s in inventory if s['id'] == 'sample-4607')['lat'] == 37.788167


@pytest.mark.parametrize('override', [
    {'lat': float('nan'), 'lon': -122, 'source': 'manual'},
    {'lat': 91, 'lon': -122, 'source': 'gps'},
    {'lat': True, 'lon': -122, 'source': 'map'},
    {'lat': 37, 'lon': -122, 'source': 'registry'},
    {'lat': 37, 'lon': -122, 'source': 'gps', 'accuracy': -1},
])
def test_invalid_coordinate_override(payload, override):
    payload['coordinateOverride'] = override
    with pytest.raises(ValueError):
        S.validate_report(payload, record_sites())


def test_unsure_is_not_a_new_submission_type(payload):
    payload['kind'] = 'unsure'
    with pytest.raises(ValueError):
        S.validate_report(payload, record_sites())


def test_record_satellite_and_optional_coordinates(client):
    html = client.get('/learn/record').data
    assert b'World_Imagery' in html
    assert b'id="photo-map"' in html and b'id="use-gps"' in html
    assert html.index(b'What are you documenting?') < html.index(b'id="site-select"') < html.index(b'id="record-map"')
    assert html.count(b'class="step-number"') == 2
    assert b'value="unsure"' not in html


def test_access_never_reuses_site_coordinates(payload):
    payload.update(reportType='access', relatedSiteIds=['sample-4608'], accessName='Beach stairs')
    # Use a real second registry ID without relying on any particular station code.
    other = next(s['id'] for s in record_sites() if s['id'] != payload['selectedSite'])
    payload['relatedSiteIds'] = [other, other]
    r = S.validate_report(payload, record_sites())
    assert r['location']['lat'] is None and r['location']['lon'] is None
    assert len(r['relatedSites']) == 2
    assert r['photos'][0]['purpose'] == 'access'
    assert '_access_' in r['photos'][0]['filename']


def test_access_point_and_shared_sites_written_to_sheet(payload):
    other = next(s['id'] for s in record_sites() if s['id'] != payload['selectedSite'])
    payload.update(reportType='access', relatedSiteIds=[other], accessName='Shared parking',
                   coordinateOverride={'lat': 37.79, 'lon': -122.49, 'source': 'gps-adjusted', 'accuracy': 8})
    plan = make_plan(payload); store = store_without_network()
    store.completed = Mock(return_value=(123, False)); store.file = Mock(return_value={}); store.verify_photo = Mock(return_value=True); store.json = Mock()
    store.finish(plan)
    row = store.json.call_args.kwargs['json']['requests'][1]['appendCells']['rows'][0]['values']
    values = [c['userEnteredValue']['stringValue'] for c in row]
    assert values[5] == 'Parking & access' and values[6] == '37.79'
    assert 'Access point' in values[8] and '8 m' in values[8]
    assert other in values[9] and payload['selectedSite'] in values[9]


def test_site_correction_retains_original_and_requires_review(payload):
    payload['coordinateOverride'] = {'lat': 37.79, 'lon': -122.49, 'source': 'map'}
    r = S.validate_report(payload, record_sites())
    assert r['originalLocation']['lat'] == 37.788167
    assert r['location']['lat'] == 37.79 and r['locationReview'] == 'pending'


@pytest.mark.parametrize('changes', [
    {'reportType': 'other'}, {'reportType': 'access', 'relatedSiteIds': ['invalid']},
    {'reportType': 'site', 'relatedSiteIds': ['sample-4607']},
    {'reportType': 'access', 'selectedSite': 'new'},
])
def test_invalid_access_relationships(payload, changes):
    payload.update(changes)
    with pytest.raises(ValueError):
        S.validate_report(payload, record_sites())


def test_access_uses_one_shared_folder(payload):
    payload['reportType'] = 'access'
    store = store_without_network(); store.sheet_layout = Mock(return_value={'Reports': 0, 'Photos': 1})
    store.folder = Mock(side_effect=['access-root', 'access-report-folder'])
    store.json = Mock(return_value={'ids': ['photo-id']})
    p = store.plan(S.validate_report(payload, record_sites()))
    assert store.folder.call_args_list[0].args[1] == 'Parking & Access'
    assert p['folder'] == 'access-report-folder'
    assert store.folder.call_count == 2


def test_per_photo_metadata_reaches_sheet_and_filename(payload):
    payload['version'] = 2
    first = payload['photos'][0]
    first.update(photographer='First volunteer', photographedOn='2026-11-10', observations='=literal observation',
                 coordinateOverride={'lat': 37.78, 'lon': -122.49, 'source': 'gps', 'accuracy': 7})
    payload['photos'].append(dict(first, id='20000000-0000-4000-8000-000000000002',
                                 photographer='Second volunteer', photographedOn='2026-11-11', observations='Entrance', coordinateOverride=None))
    plan = make_plan(payload)
    assert '_2026-11-10_' in plan['report']['photos'][0]['filename']
    assert '_2026-11-11_' in plan['report']['photos'][1]['filename']
    assert plan['report']['location']['lat'] == 37.788167
    plan['fileIds'] = ['file1', 'file2']
    store = store_without_network()
    store.completed = Mock(return_value=(123, False)); store.file = Mock(return_value={}); store.verify_photo = Mock(return_value=True); store.json = Mock()
    store.finish(plan)
    rows = store.json.call_args.kwargs['json']['requests'][2]['appendCells']['rows']
    values = [[c['userEnteredValue']['stringValue'] for c in row['values']] for row in rows]
    assert values[0][3:5] == ['2026-11-10', 'First volunteer']
    assert values[1][3:5] == ['2026-11-11', 'Second volunteer']
    assert values[0][11:14] == ['=literal observation', '37.78', '-122.49']
    assert values[0][15] == '7'
    assert values[1][11:] == ['Entrance', '', '', '', '', '']


@pytest.mark.parametrize('field,value', [('photographer', ''), ('photographedOn', '2999-01-01'),
    ('observations', 'x'*4001), ('coordinateOverride', {'lat': True, 'lon': 0, 'source': 'map'}),
    ('coordinateOverride', {'lat': 37, 'lon': -122, 'source': 'manual', 'accuracy': 5}),
    ('coordinateOverride', {'lat': float('nan'), 'lon': 0, 'source': 'gps'})])
def test_per_photo_metadata_validation(payload, field, value):
    payload['version'] = 2
    payload['photos'][0].update(photographer='Volunteer', photographedOn='2026-11-10')
    payload['photos'][0][field] = value
    with pytest.raises(ValueError):
        S.validate_report(payload, record_sites())


def test_legacy_sheet_upgrade_only_appends_photo_headers():
    store = store_without_network()
    store.json = Mock(side_effect=[{'sheets': [{'properties': {'title': 'Reports', 'sheetId': 0}}, {'properties': {'title': 'Photos', 'sheetId': 1}}]},
        {'values': [S.REPORT_HEADERS]}, {'values': [S.LEGACY_PHOTO_HEADERS]}, {}])
    assert store.sheet_layout() == {'Reports': 0, 'Photos': 1}
    upgrade = store.json.call_args
    assert upgrade.args[0] == 'PUT' and upgrade.args[1].endswith('/values/Photos!L1:Q1')
    assert upgrade.kwargs['json']['values'] == [S.PHOTO_HEADERS[11:]]


def test_unrecognized_sheet_headers_are_not_overwritten():
    store = store_without_network()
    store.json = Mock(side_effect=[{'sheets': [{'properties': {'title': 'Reports', 'sheetId': 0}}, {'properties': {'title': 'Photos', 'sheetId': 1}}]},
        {'values': [S.REPORT_HEADERS]}, {'values': [S.LEGACY_PHOTO_HEADERS + ['Volunteer custom column']]}])
    with pytest.raises(S.StorageError):
        store.sheet_layout()
    assert all(call.args[0] == 'GET' for call in store.json.call_args_list)


def test_exif_photo_coordinates_and_date_source_survive_validation(payload):
    payload['version'] = 2
    payload['photos'][0].update(photographer='Volunteer', photographedOn='2026-11-10', dateSource='exif',
                               coordinateOverride={'lat': 37.78, 'lon': -122.49, 'source': 'exif'})
    result = S.validate_report(payload, record_sites())
    assert result['photos'][0]['dateSource'] == 'exif'
    assert result['photos'][0]['coordinateOverride'] == {'lat':37.78,'lon':-122.49,'source':'exif','accuracy':None}
    assert result['location']['lat'] == 37.788167
    payload['photos'][0]['coordinateOverride']['accuracy'] = 10
    with pytest.raises(ValueError):
        S.validate_report(payload, record_sites())


def test_collection_coverage_shared_access_partial_complete_and_orphans():
    inventory = [{'id': 'a'}, {'id': 'b'}, {'id': 'c'}]
    reports = [
        ['r1', '', '', 'a', '', 'sample', '', '', '', ''],
        ['r2', '', '', 'a', '', 'Parking & access', '', '', '', 'Access: stairs\nServes: A [a]; B [b]'],
    ]
    photos = [['r1', 'p1', 'a', '', '', 'overview'], ['r2', 'p2', 'a', '', '', 'access'],
              ['r2', 'p2', 'a', '', '', 'access'], ['unfinished', 'p3', 'c', '', '', 'overview']]
    result = S.collection_coverage(reports, photos, inventory)
    assert result['a'] == {'sitePhotos': 1, 'accessPhotos': 1, 'status': 'complete'}
    assert result['b'] == {'sitePhotos': 0, 'accessPhotos': 1, 'status': 'partial'}
    assert result['c'] == {'sitePhotos': 0, 'accessPhotos': 0, 'status': 'empty'}


def test_coverage_endpoint_returns_counts_only_and_caches(client):
    counts = {'sample-4607': {'sitePhotos': 2, 'accessPhotos': 0, 'status': 'partial'}}
    with patch('features.learn.record_routes.GoogleStore') as store:
        store.return_value.coverage.return_value = counts
        response = client.get('/api/record/coverage')
        assert response.status_code == 200 and response.json == {'sites': counts}
        assert client.get('/api/record/coverage').json == response.json
        assert store.return_value.coverage.call_count == 1


def test_coverage_failure_does_not_claim_sites_are_empty(client):
    with patch('features.learn.record_routes.GoogleStore', side_effect=S.StorageError('Unavailable')):
        response = client.get('/api/record/coverage')
        assert response.status_code == 503 and 'sites' not in response.json


def test_record_zone_order_matches_today_grid(client):
    from app.landing import TILE_GRID
    from shared.zones import ZONE_GRID_ORDER
    html = client.get('/learn/record').data
    assert TILE_GRID == ZONE_GRID_ORDER == ('baker_china', 'north', 'ocean', 'east')
    positions = [html.index(f'id="zone-{key}"'.encode()) for key in TILE_GRID]
    assert positions == sorted(positions)


def test_submission_configuration_does_not_require_passcode(client, monkeypatch):
    monkeypatch.delenv('RECORD_ACCESS_CODE', raising=False)
    assert client.get('/api/record/config').json['enabled']
    assert b'id="access-code"' not in client.get('/learn/record').data


def test_connection_health_checks_permissions_and_schema_without_writes():
    store = store_without_network(); store.sheet = 'sheet'
    responses = [{'mimeType':'application/vnd.google-apps.folder','capabilities':{'canAddChildren':True}}, {'capabilities':{'canEdit':True}}, {'valueRanges':[{'values':[S.REPORT_HEADERS]},{'values':[S.PHOTO_HEADERS]}]}]
    store.json = Mock(side_effect=responses)
    assert store.connection_health()['ok']
    assert all(c.args[0] == 'GET' for c in store.json.call_args_list)
    store.json = Mock(side_effect=[responses[0], {'capabilities':{'canEdit':False}}])
    with pytest.raises(S.StorageError): store.connection_health()


def test_photo_time_is_validated_and_saved(payload):
    payload['photos'][0]['photographedTime']='14:35:20'
    plan=make_plan(payload)
    assert plan['report']['photos'][0]['photographedTime']=='14:35:20'
    store=store_without_network();store.completed=Mock(return_value=(123,False));store.file=Mock(return_value={});store.verify_photo=Mock(return_value=True);store.json=Mock()
    store.finish(plan)
    row=store.json.call_args.kwargs['json']['requests'][2]['appendCells']['rows'][0]['values']
    assert row[16]['userEnteredValue']['stringValue']=='14:35:20'
    payload['photos'][0]['photographedTime']='25:99'
    with pytest.raises(ValueError,match='photo time'): make_plan(payload)


def test_v2_sheet_appends_time_column_without_rewriting_existing_columns():
    store=store_without_network()
    store.json=Mock(side_effect=[{'sheets':[{'properties':{'title':'Reports','sheetId':0}},{'properties':{'title':'Photos','sheetId':1,'gridProperties':{'columnCount':16}}}]}, {'values':[S.REPORT_HEADERS]},{'values':[S.V2_PHOTO_HEADERS]}, {}, {}])
    store.sheet_layout()
    assert store.json.call_args.args[1].endswith('Photos!Q1:Q1')
    assert store.json.call_args.kwargs['json']['values']==[['Photo time (local)']]
