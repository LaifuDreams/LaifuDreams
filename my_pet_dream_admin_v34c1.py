"""Admin-only controls for the installed My Pet Dream tracker."""
import hmac
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from datetime import datetime, timezone
from flask import Blueprint, render_template, request, session, redirect, url_for, abort
from my_pet_dream_v34b import Portal, REF, STAGES

PAGE = 'admin_pet_dream_v34c1.html'
NONCE = 'ld_tracking_admin_action'

def list_trackers(portal):
    if not portal.path.exists():
        return []
    with closing(portal.connect()) as con:
        rows = con.execute('SELECT ref,stage,expires,updated FROM tracking ORDER BY updated DESC LIMIT 100').fetchall()
    now = int(time.time())
    return [dict(ref=ref, stage=STAGES.get(stage, ('Unknown', ''))[0],
                 active=expires>now, expires=datetime.fromtimestamp(expires,timezone.utc).strftime('%Y-%m-%d %H:%M UTC'),
                 updated=datetime.fromtimestamp(updated,timezone.utc).strftime('%Y-%m-%d %H:%M UTC'))
            for ref,stage,expires,updated in rows]

def register(app, sales_path, admin_required):
    portal = Portal(sales_path, Path(app.root_path).parent/'LaifuDreams Private Portal')
    bp = Blueprint('my_pet_dream_admin_v34c1', __name__)

    @bp.after_request
    def private_headers(response):
        response.headers['Cache-Control'] = 'private, no-store, max-age=0'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['X-Robots-Tag'] = 'noindex, nofollow'
        response.headers['X-Frame-Options'] = 'DENY'
        return response

    def page(message='', code=None, status=200):
        nonce = secrets.token_urlsafe(32)
        session[NONCE] = nonce
        try:
            rows = list_trackers(portal)
        except (OSError, sqlite3.Error, ValueError, OverflowError):
            rows = None
            message = message or 'Tracking storage is unavailable. No customer records displayed.'
            if status == 200: status = 503
        return render_template(PAGE, rows=rows, stages=STAGES, nonce=nonce, message=message, code=code), status

    @bp.route('/admin/custom-orders/tracking', methods=['GET','POST'])
    @admin_required
    def manage():
        # Defense in depth: do not depend on the template or a hidden link for access control.
        if not session.get('laifudreams_admin'):
            abort(403)
        if request.method == 'GET':
            return page()
        expected = session.get('csrf_token', '')
        supplied = request.form.get('csrf_token', '')
        if not isinstance(expected,str) or not expected or not supplied or not hmac.compare_digest(expected.encode(),supplied.encode()):
            return page('Please reload and try again.', status=400)
        expected_nonce = session.pop(NONCE, '')
        supplied_nonce = request.form.get('action_nonce', '')
        if not expected_nonce or not supplied_nonce or not hmac.compare_digest(expected_nonce.encode(),supplied_nonce.encode()):
            return page('This form is no longer current. Please submit again from this page.',status=409)
        action = request.form.get('action','')
        ref = request.form.get('ref','').strip()
        stage = request.form.get('stage','')
        if not REF.fullmatch(ref) or action not in ('issue','update','revoke') or (action!='revoke' and stage not in STAGES):
            return page('Check the order reference, action and artwork stage.',status=400)
        if request.form.get('confirm') != 'yes':
            return page('Confirm that you intend to perform this action.',status=400)
        try:
            if action == 'issue':
                code = portal.issue(ref,stage)
                return page('Tracking code created. Any earlier code for this order is invalid.',code=code)
            if action == 'update':
                portal.update(ref,stage)
                return page('Artwork stage updated. No email was sent.')
            portal.revoke(ref)
            return page('Tracking access revoked. No email was sent.')
        except ValueError as exc:
            return page(str(exc),status=400)
        except (OSError,sqlite3.Error):
            return page('Order tracking is temporarily unavailable. Check storage and try again.',status=503)

    app.register_blueprint(bp)
