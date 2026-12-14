"""Optional helpers for future forms; existing authentication remains authoritative.
Flask's session cookie is signed, not encrypted: never put secrets in it.
"""
import hmac,secrets
from datetime import timedelta
from flask import abort,request,session

def configure_session(app):
    app.config.update(SESSION_COOKIE_SECURE=True,SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Lax',PERMANENT_SESSION_LIFETIME=timedelta(hours=12))

def csrf_token():
    if '_form_csrf' not in session:session['_form_csrf']=secrets.token_urlsafe(32)
    return session['_form_csrf']

def require_csrf():
    expected=session.get('_form_csrf','');supplied=request.headers.get('X-CSRF-Token') or request.form.get('csrf_token','')
    if not expected or not supplied or not hmac.compare_digest(expected,supplied):abort(400)
