"""Public Record submissions with CSRF, signed upload plans, and image validation."""
import hmac
import os
import secrets
import time
from functools import wraps

import requests
from flask import current_app, jsonify, request, session
from itsdangerous import URLSafeTimedSerializer, BadSignature

from features.learn.record import record_sites
from features.learn.record_store import CHUNK, GoogleStore, StorageError, configured, validate_report, image_signature


def signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt='record-upload-v1')


def csrf():
    if 'record_csrf' not in session:
        session['record_csrf'] = secrets.token_urlsafe(32)
    return session['record_csrf']


def decode(token):
    value = signer().loads(token, max_age=6 * 24 * 3600)
    if value['sheet'] != os.environ['RECORD_SHEET_ID']:
        raise ValueError('Upload destination changed; ask the coordinator to review this submission.')
    return value


def guard(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not configured():
            return jsonify(error='Google submissions are not configured yet. Keep your original photo and try again later.'), 503
        if request.content_length is None or request.content_length > CHUNK + 65536:
            return jsonify(error='Request is too large.'), 413
        if request.headers.get('Origin') and request.headers['Origin'] != request.host_url.rstrip('/'):
            return jsonify(error='Use the Record page to submit.'), 403
        provided = request.headers.get('X-Record-CSRF', '')
        if not provided or not hmac.compare_digest(provided.encode(), session.get('record_csrf', '').encode()):
            return jsonify(error='Reload the page before submitting. Your saved draft will be restored.'), 403
        try:
            return fn(*args, **kwargs)
        except (ValueError, TypeError, KeyError, IndexError, BadSignature):
            return jsonify(error='Invalid or expired submission. Keep this page open and ask the coordinator to review.'), 400
        except (StorageError, requests.RequestException) as exc:
            message = str(exc) if isinstance(exc, StorageError) else 'Google is unavailable. Keep this page open and retry.'
            return jsonify(error=message), 502
    return wrapped


def register(app):
    @app.after_request
    def private_record_responses(response):
        if request.path.startswith('/api/record/'):
            response.headers['Cache-Control'] = 'private, no-store'
        return response

    @app.get('/api/record/config')
    def record_config():
        return jsonify(enabled=configured(), unlocked=True, csrf=csrf())

    @app.get('/api/record/coverage')
    def record_coverage():
        if not configured():
            return jsonify(error='Collection status unavailable.'), 503
        cached = current_app.extensions.get('record_coverage')
        if cached and cached['expires'] > time.time():
            return jsonify(sites=cached['sites'])
        try:
            sites = GoogleStore().coverage(record_sites())
        except (StorageError, requests.RequestException, ValueError, KeyError, TypeError):
            return jsonify(error='Collection status unavailable.'), 503
        current_app.extensions['record_coverage'] = {'sites': sites, 'expires': time.time() + 60}
        return jsonify(sites=sites)

    @app.post('/api/record/unlock')
    @guard
    def unlock():
        # Compatibility for a Record page opened before passcodes were removed.
        return jsonify(ok=True)

    @app.post('/api/record/plan')
    @guard
    def plan():
        report = validate_report(request.get_json(), record_sites())
        value = GoogleStore().plan(report)
        return jsonify(plan=signer().dumps(value), filenames=[p['filename'] for p in report['photos']])

    @app.post('/api/record/photo')
    @guard
    def photo():
        data = request.get_json(); value = decode(data['plan']); index = data['index']
        if type(index) is not int or not 0 <= index < len(value['fileIds']):
            raise ValueError('Invalid photo index')
        url = GoogleStore().begin_photo(value, index)
        if url is None:
            return jsonify(complete=True)
        token = signer().dumps({'sheet': value['sheet'], 'url': url, 'size': value['report']['photos'][index]['size'], 'mime': value['report']['photos'][index]['mime']})
        return jsonify(complete=False, upload=token, chunkSize=CHUNK)

    @app.post('/api/record/chunk')
    @guard
    def chunk():
        value = decode(request.headers['X-Record-Upload']); content = request.get_data()
        offset = int(request.headers['X-Record-Offset'])
        size = value['size']
        if not 0 < len(content) <= CHUNK or offset < 0 or offset % (256 * 1024) or offset + len(content) > size:
            raise ValueError('Invalid upload chunk')
        if offset + len(content) != size and len(content) % (256 * 1024):
            raise ValueError('Invalid chunk boundary')
        if offset == 0 and not image_signature(content, value['mime']):
            raise ValueError('Photo contents do not match a supported image')
        return jsonify(offset=GoogleStore().chunk(value['url'], size, offset, content))

    @app.post('/api/record/finish')
    @guard
    def finish():
        value = decode(request.get_json()['plan'])
        result = GoogleStore().finish(value)
        current_app.extensions.pop('record_coverage', None)
        return jsonify(ok=True, **result)
