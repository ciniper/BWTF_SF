import json
from unittest.mock import Mock, patch
import pytest
from app.wsgi import create_app
from features.learn import photo_manager as M
from features.learn import record_store as S

REPORT = ['r1', '2026-11-10', 'Volunteer', 'a', 'Beach A', 'sample', '37', '-122', 'registry', '', '1', 'folder', 'time']
PHOTO = ['r1','p1','a','2026-11-10','Volunteer','overview','','IMG.JPG','stored.jpg','https://drive.google.com/file/d/file1/view','a'*64,'Original observation','37','-122','exif','']
INVENTORY = [{'id':'a','name':'Beach A'}, {'id':'b','name':'Beach B'}]
DETAILS = {'title':'Updated label','photographer':'New name','photographedOn':'2026-11-09','observations':'=literal', 'location':{'lat':37.,'lon':-122.,'source':'exif'},'review':'approved','reviewNote':'Checked','archived':False,'duplicate':True}


def store_catalog(audit=None):
    store = Mock(sheet='sheet')
    meta = {'sheets': [] if audit is None else [{'properties': {'sheetId':99,'title':M.TAB}}]}
    responses = [{'valueRanges':[{'values':[S.REPORT_HEADERS,REPORT]},{'values':[S.PHOTO_HEADERS,PHOTO]}]},meta]
    if audit is not None: responses.append({'values':[M.HEADERS]+audit})
    store.json.side_effect=responses
    return store


def test_catalog_applies_edits_without_touching_original_identity():
    audit=[['op','r1','p1','1','time','Coordinator',json.dumps(DETAILS)]]
    photos,tab,_=M.read_catalog(store_catalog(audit),INVENTORY)
    assert tab==99 and photos[0]['title']=='Updated label'
    assert photos[0]['fileId']=='file1' and photos[0]['siteId']=='a' and photos[0]['revision']==1
    assert photos[0]['observations']=='=literal'


def test_malformed_audit_cannot_override_drive_links():
    details=dict(DETAILS,driveUrl='javascript:alert(1)')
    with pytest.raises(S.StorageError):
        M.latest_edits([['op','r1','p1','1','time','Coordinator',json.dumps(details)]])


def payload():
    return dict(DETAILS,operationId='10000000-0000-4000-8000-000000000001',reportId='r1',photoId='p1',revision=0,editor='Coordinator')


def test_save_atomic_audit_and_revision_claim():
    store=Mock(sheet='sheet');original=dict(DETAILS,reportId='r1',photoId='p1',revision=0)
    with patch.object(M,'read_catalog',return_value=([original],99,[])):
        assert M.save_edit(store,payload(),INVENTORY)=={'ok':True,'revision':1}
    requests=store.json.call_args.kwargs['json']['requests']
    assert [next(iter(r)) for r in requests]==['createDeveloperMetadata','appendCells']
    row=requests[1]['appendCells']['rows'][0]['values']
    assert json.loads(row[6]['userEnteredValue']['stringValue'])['observations']=='=literal'
    assert store.json.call_args.args[0]=='POST' # no Drive rename/delete or original-row edits


def test_stale_edit_is_rejected_before_write():
    store=Mock();original=dict(DETAILS,reportId='r1',photoId='p1',revision=2)
    with patch.object(M,'read_catalog',return_value=([original],99,[])),pytest.raises(ValueError,match='changed'):
        M.save_edit(store,payload(),INVENTORY)
    store.json.assert_not_called()


def test_same_operation_retry_is_idempotent():
    store=Mock();data=payload();original=dict(DETAILS,reportId='r1',photoId='p1',revision=1)
    audit=[[data['operationId'],'r1','p1','1','time','Coordinator',json.dumps(DETAILS)]]
    with patch.object(M,'read_catalog',return_value=([original],99,audit)):
        assert M.save_edit(store,data,INVENTORY)['revision']==1
    store.json.assert_not_called()


@pytest.mark.parametrize('change',[{'location':None,'review':'approved'},{'location':{'lat':91,'lon':0}}, {'archived':'yes'}, {'photographedOn':'2999-01-01'}, {'editor':' '}])
def test_invalid_edits(change):
    data=payload();data.update(change)
    with pytest.raises((ValueError,TypeError)):
        M.validate_edit(data,DETAILS)


def test_archived_photos_do_not_count_toward_coverage():
    store=object.__new__(S.GoogleStore);store.sheet='sheet'
    store.json=Mock(return_value={'valueRanges':[{'values':[S.REPORT_HEADERS,REPORT]},{'values':[S.PHOTO_HEADERS[:6],PHOTO[:6]]}]})
    archived=dict(DETAILS,archived=True)
    audit=[['op','r1','p1','1','time','Coordinator',json.dumps(archived)]]
    with patch.object(M,'management_rows',return_value=(99,audit)):
        assert store.coverage(INVENTORY)['a']['status']=='empty'
    with patch.object(M,'management_rows',return_value=(99,[])):
        assert store.coverage(INVENTORY)['a']['sitePhotos']==1


@pytest.fixture
def client(monkeypatch):
    for key in S.REQUIRED:monkeypatch.setenv(key,'test-only')
    app=create_app();app.config.update(TESTING=True)
    return app.test_client()


def test_manager_requires_admin_not_volunteer(client):
    with client.session_transaction() as sess:sess['record_until']=9999999999
    assert client.get('/api/record/manage').status_code==401
    assert client.post('/api/record/manage',json={}).status_code==401
    assert b'passphrase' in client.get('/alerts/photos').data


def test_admin_csrf_origin_and_save(client):
    with client.session_transaction() as sess:sess['alerts_unlocked']=True;sess['record_csrf']='csrf'
    assert client.post('/api/record/manage',json={}).status_code==403
    assert client.post('/api/record/manage',json={},headers={'X-Record-CSRF':'csrf','Origin':'https://evil.test'}).status_code==403
    with patch('features.learn.photo_manager_routes.GoogleStore'),patch('features.learn.photo_manager_routes.save_edit',return_value={'ok':True,'revision':1}):
        response=client.post('/api/record/manage',json=payload(),headers={'X-Record-CSRF':'csrf'})
        assert response.status_code==200
        assert response.headers['Cache-Control']=='private, no-store'
    assert client.get('/alerts/photos').headers['Cache-Control']=='private, no-store'


def test_connection_health_is_admin_only_and_reports_failure(client):
    assert client.get('/api/record/manage/health').status_code == 401
    with client.session_transaction() as sess: sess['alerts_unlocked'] = True
    store = Mock()
    store.connection_health.return_value = {'ok': True, 'message': 'Checked'}
    with patch('features.learn.photo_manager_routes.GoogleStore', return_value=store):
        response = client.get('/api/record/manage/health')
        assert response.status_code == 200 and response.json['ok']
        assert response.headers['Cache-Control'] == 'private, no-store'
        store.connection_health.side_effect = S.StorageError('sensitive upstream details')
        response = client.get('/api/record/manage/health')
        assert response.status_code == 503 and not response.json['ok']
        assert 'sensitive' not in response.get_data(as_text=True)


def test_catalog_preserves_parking_access_name_and_all_served_sites():
    store = store_catalog()
    responses = list(store.json.side_effect)
    report = list(REPORT); report[5] = 'Parking & access'
    report[9] = 'Access: North stairs parking\nServes: Beach A [a]; Beach B [b]\n\nNotes'
    responses[0]['valueRanges'][0]['values'] = [S.REPORT_HEADERS, report]
    store.json.side_effect = responses
    photos, _, _ = M.read_catalog(store, INVENTORY)
    assert photos[0]['accessName'] == 'North stairs parking'
    assert photos[0]['relatedSiteIds'] == ['a', 'b']
    assert photos[0]['title'] == 'stored.jpg'


def test_archiving_saves_audit_then_moves_file_and_retry_retries_move():
    store = Mock(sheet='sheet')
    original = dict(DETAILS, reportId='r1', photoId='p1', revision=0)
    update = payload(); update['archived'] = True
    with patch.object(M, 'read_catalog', return_value=([original], 99, [])), patch.object(M, 'sync_archive', side_effect=S.StorageError('timeout')):
        with pytest.raises(M.ArchiveSyncError, match='Changes saved'):
            M.save_edit(store, update, INVENTORY)
    assert store.json.call_count == 1
    audit = [[update['operationId'], 'r1', 'p1', '1', 'time', 'Coordinator', json.dumps(dict(DETAILS, archived=True))]]
    with patch.object(M, 'read_catalog', return_value=([dict(original, archived=True, revision=1)], 99, audit)), patch.object(M, 'sync_archive') as sync:
        assert M.save_edit(store, update, INVENTORY)['ok']
        sync.assert_called_once()
    assert store.json.call_count == 1  # retry does not append another audit


@pytest.mark.parametrize('archived', [True, False])
def test_drive_move_and_restore_preserve_unrelated_parents(archived):
    store = Mock(); store.folder.return_value = 'archive'
    source, target = ('original', 'archive') if archived else ('archive', 'original')
    store.json.side_effect = [{'parents': [source, 'unrelated']}, {}, {'parents': [target, 'unrelated']}]
    audit = [['op', 'r1', 'p1', '1', 'time', 'Coordinator', json.dumps(dict(DETAILS, archived=archived))]]
    photo = {'reportId': 'r1', 'photoId': 'p1', 'fileId': 'file1', 'originalFolderUrl': 'https://drive.google.com/drive/folders/original'}
    with patch.object(M, 'management_rows', return_value=(99, audit)):
        M.sync_archive(store, photo)
    call = store.json.call_args_list[1]
    assert call.args == ('PATCH', S.DRIVE + '/files/file1')
    assert call.kwargs['params']['addParents'] == target
    assert call.kwargs['params']['removeParents'] == source


def test_old_archive_retry_uses_latest_restore_and_already_moved_is_noop():
    store = Mock(); store.folder.return_value = 'archive'
    store.json.return_value = {'parents': ['original']}
    audit = [['old', 'r1', 'p1', '1', 'time', 'Coordinator', json.dumps(dict(DETAILS, archived=True))],
             ['new', 'r1', 'p1', '2', 'time', 'Coordinator', json.dumps(DETAILS)]]
    photo = {'reportId': 'r1', 'photoId': 'p1', 'fileId': 'file1', 'archived': True, 'originalFolderUrl': 'https://drive.google.com/drive/folders/original'}
    with patch.object(M, 'management_rows', return_value=(99, audit)):
        M.sync_archive(store, photo)
    assert all(c.args[0] == 'GET' for c in store.json.call_args_list)


def test_move_refuses_missing_folder_and_unmanaged_file():
    store = Mock(); store.folder.return_value = 'archive'
    photo = {'reportId': 'r1', 'photoId': 'p1', 'fileId': 'file1'}
    with pytest.raises(S.StorageError):
        M.sync_archive(store, photo)
    store.json.assert_not_called()
    photo['originalFolderUrl'] = 'https://drive.google.com/drive/folders/original'
    store.json.return_value = {'parents': ['elsewhere']}
    with patch.object(M, 'management_rows', return_value=(99, [])), pytest.raises(S.StorageError):
        M.sync_archive(store, photo)
    assert store.json.call_count == 1


def test_catalog_uses_uploaded_filename_until_coordinator_sets_a_label():
    photos, _, _ = M.read_catalog(store_catalog(), INVENTORY)
    assert photos[0]['title'] == 'stored.jpg'
    audit = [['op','r1','p1','1','time','Coordinator',json.dumps(DETAILS)]]
    photos, _, _ = M.read_catalog(store_catalog(audit), INVENTORY)
    assert photos[0]['title'] == 'Updated label'
    assert photos[0]['storedFilename'] == 'stored.jpg'


def test_research_report_is_admin_only_and_does_not_fetch_on_page_load(client):
    assert client.get('/api/record/manage/research').status_code == 401
    assert client.get('/api/record/manage/research/chunk?index=0').status_code == 401
    with client.session_transaction() as sess: sess['alerts_unlocked'] = True
    with patch('features.learn.photo_manager_routes.GoogleStore') as store:
        assert b'Open research report' in client.get('/alerts/photos').data
        manifest = client.get('/api/record/manage/research')
        assert manifest.status_code == 200 and manifest.json['size'] > 8_000_000
        assert client.get('/api/record/manage/research/chunk?index=-1').status_code == 400
        assert client.get('/api/record/manage/research/chunk?index=999').status_code == 400
        store.assert_not_called()


def test_research_chunks_are_bounded_and_reject_unexpected_drive_response(client):
    from features.learn.photo_manager_routes import REPORT
    with client.session_transaction() as sess: sess['alerts_unlocked'] = True
    last = (REPORT['size'] - 1) // REPORT['chunkSize']
    start = last * REPORT['chunkSize']; end = REPORT['size'] - 1
    body = b'x' * (end - start + 1)
    upstream = Mock(status_code=206, headers={'Content-Range':f'bytes {start}-{end}/{REPORT["size"]}'})
    upstream.iter_content.return_value = [body]
    with patch('features.learn.photo_manager_routes.GoogleStore') as store:
        store.return_value.request.return_value = upstream
        response = client.get(f'/api/record/manage/research/chunk?index={last}&fileId=untrusted')
        assert response.status_code == 200 and response.data == body
        assert store.return_value.request.call_args.args[1].endswith(REPORT['fileId'])
        assert store.return_value.request.call_args.kwargs['headers']['Range'] == f'bytes={start}-{end}'
        upstream.close.assert_called_once()
        upstream.status_code = 200
        assert client.get('/api/record/manage/research/chunk?index=0').status_code == 502
