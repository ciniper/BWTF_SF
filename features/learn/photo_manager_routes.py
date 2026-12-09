"""Admin-only photo management API; public submission access never authorizes edits."""
import hmac
from functools import wraps
import requests
from flask import current_app, jsonify, render_template, request, session
from shared.clock import now_pacific
from features.learn.record import record_sites
from features.learn.record_routes import csrf
from features.learn.record_store import GoogleStore, StorageError, configured
from features.learn.photo_manager import read_catalog, save_edit


def register(app, gated_page):
    def page():
        return render_template('learn/photo_manager.html', now_date=now_pacific().date().isoformat())
    app.add_url_rule('/alerts/photos', 'photo-manager', gated_page(page, '/alerts/photos'))

    def manager(fn):
        @wraps(fn)
        def wrapped():
            if session.get('alerts_unlocked') is not True:
                return jsonify(error='Open Photo manager and enter the coordinator Admin passphrase.'), 401
            if not configured():
                return jsonify(error='Google connection is not configured.'), 503
            if request.method != 'GET':
                if not request.content_length or request.content_length > 20000:
                    return jsonify(error='Invalid request size.'), 413
                if request.headers.get('Origin') and request.headers['Origin'] != request.host_url.rstrip('/'):
                    return jsonify(error='Use the photo manager to edit.'), 403
                token = request.headers.get('X-Record-CSRF', '')
                if not token or not hmac.compare_digest(token.encode(), session.get('record_csrf', '').encode()):
                    return jsonify(error='Reload Photo manager before editing.'), 403
            try:
                return fn()
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                return jsonify(error=str(exc) if isinstance(exc, ValueError) else 'Invalid edit.'), 400
            except (StorageError, requests.RequestException):
                return jsonify(error='Google could not confirm this operation. Refresh to check the saved state before retrying.'), 502
        return wrapped

    @app.get('/api/record/manage/health')
    @manager
    def connection_health():
        checked = now_pacific().isoformat()
        try:
            return jsonify(**GoogleStore().connection_health(), checkedAt=checked)
        except (StorageError, requests.RequestException):
            return jsonify(ok=False, checkedAt=checked, message='Google connection needs attention. Check the authorization, collection folder sharing, and Sheet columns. Submissions may fail until this is resolved.'), 503

    @app.get('/api/record/manage')
    @manager
    def catalog():
        photos, _, _ = read_catalog(GoogleStore(), record_sites())
        return jsonify(photos=photos, sites=record_sites(), csrf=csrf())

    @app.post('/api/record/manage')
    @manager
    def edit():
        result = save_edit(GoogleStore(), request.get_json(), record_sites())
        current_app.extensions.pop('record_coverage', None)
        return jsonify(result)

    @app.after_request
    def private_manager(response):
        if request.path == '/alerts/photos':
            response.headers['Cache-Control'] = 'private, no-store'
        return response
