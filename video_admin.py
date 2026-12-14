"""Authenticated video editing; public overrides are separate from YouTube imports."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
from datetime import datetime, timezone
from urllib.parse import urlparse, parse_qs
from flask import Blueprint, abort, redirect, render_template, request, session, url_for, flash

bp = Blueprint('video_admin', __name__)
ROOT = Path(__file__).resolve().parent
STORE = ROOT/'data/video_editor.json'
CATEGORIES = ['Quiz', 'Custom Pet Art','Behind the Scenes','Wallpaper Reveals','Dog Adventures','Wallpaper Collections','More videos']

def records():
    if not STORE.exists(): return {}
    data = json.loads(STORE.read_text(encoding='utf-8'))
    if not isinstance(data, dict): raise ValueError('Invalid video editor data')
    return data

def revision(record):
    return hashlib.sha256(json.dumps(record,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def editor_items(imported):
    edits = records()
    merged = [dict(v) for v in imported]
    ids = {v.get('id') for v in merged}
    for key, edit in edits.items():
        source = edit.get('source')
        if isinstance(source,dict):
            if key not in ids:
                merged.append(dict(source)); ids.add(key)
            else:
                # Preserve the URL first created by this editor if the importer catches up.
                for v in merged:
                    if v.get('id') == key: v['slug'] = source['slug']
    return merged

def apply_public_edits(v):
    edit = records().get(v['id'], {})
    if edit.get('title'): v['display_title'] = edit['title']
    if edit.get('category') in CATEGORIES: v['category'] = edit['category']
    return v

def edited_description(video_id):
    edit = records().get(video_id,{})
    return edit.get('description') if 'description' in edit else None

def parse_id(value):
    value = value.strip()
    if re.fullmatch(r'[A-Za-z0-9_-]{11}', value): return value
    parsed = urlparse(value)
    host = (parsed.hostname or '').lower()
    parts = parsed.path.strip('/').split('/')
    if host in ['youtu.be','www.youtu.be']: candidate = parts[0]
    elif host in ['youtube.com','www.youtube.com','m.youtube.com']:
        candidate = parts[1] if len(parts)>1 and parts[0] in ['shorts','embed','live'] else parse_qs(parsed.query).get('v',[''])[0]
    else: candidate = ''
    if not re.fullmatch(r'[A-Za-z0-9_-]{11}',candidate): raise ValueError('Enter a valid YouTube link or video ID.')
    return candidate

def save_record(video_id, value, expected):
    STORE.parent.mkdir(parents=True,exist_ok=True)
    with (STORE.parent/'.video-editor.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        data = records()
        if revision(data.get(video_id)) != expected:
            abort(409,description='This video changed in another tab. Reload before saving again.')
        if STORE.exists():
            backup=ROOT/'backups/video_editor_history'
            backup.mkdir(parents=True,exist_ok=True)
            (backup/(datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')+'.json')).write_bytes(STORE.read_bytes())
        data[video_id]=value
        temp=STORE.with_name('video_editor.json.tmp')
        try:
            temp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            temp.chmod(0o600); os.replace(str(temp),str(STORE))
        finally:
            if temp.exists(): temp.unlink()

def csrf():
    if not session.get('csrf_token'): session['csrf_token']=secrets.token_urlsafe(24)
    return session['csrf_token']

@bp.before_request
def protect():
    request.max_content_length=32768
    if not session.get('laifudreams_admin'):
        if request.method=='POST': abort(403)
        return redirect('/admin/login?next=/admin/videos')
    if request.method=='POST':
        if not session.get('csrf_token') or not secrets.compare_digest(request.form.get('csrf_token',''), session['csrf_token']):
            abort(400,description='Invalid form token. Reload the page and try again.')

@bp.after_request
def private_response(response):
    response.headers['Cache-Control']='no-store, max-age=0'
    response.headers['X-Robots-Tag']='noindex, nofollow'
    return response

@bp.route('/admin/videos')
def index():
    from video_hub import catalog, watch_description
    videos = catalog()
    for v in videos: v['has_description']=bool(watch_description(v['id']))
    return render_template('admin_videos.html',videos=videos,meta_title='Videos | LaifuDreams Admin',robots_content='noindex,nofollow')

@bp.route('/admin/videos/new',methods=['GET','POST'])
@bp.route('/admin/videos/<video_id>/edit',methods=['GET','POST'])
def edit(video_id=None):
    from video_hub import catalog, watch_description
    video = next((v for v in catalog() if v['id']==video_id),None) if video_id else None
    if video_id and not video: abort(404)
    current = records().get(video_id) if video_id else None
    form = {'title':video['display_title'] if video else '', 'description':watch_description(video_id) if video else '',
            'category':video['category'] if video else 'More videos','link':'','revision':revision(current)}
    error=None
    if request.method=='POST':
        form.update({k:request.form.get(k,'') for k in form})
        try:
            title=form['title'].strip();description=form['description'].strip();category=form['category']
            if not 1<=len(title)<=160: raise ValueError('Use a title between 1 and 160 characters.')
            if len(description)>4000: raise ValueError('Keep the description under 4,000 characters.')
            if category not in CATEGORIES: raise ValueError('Choose a category from the list.')
            target = video_id or parse_id(form['link'])
            if not video_id and any(v['id']==target for v in catalog()):
                raise ValueError('That video is already in your library. Open it from the Videos list to edit it.')
            value=dict(current or {})
            value.update(title=title,description=description,category=category)
            if not video_id:
                value['source']={'id':target,'slug':'video-'+target,'title':title,'published_at':'',
                    'thumbnail':'https://i.ytimg.com/vi/'+target+'/hqdefault.jpg',
                    'approved':False,'article':'','highlights':[],'youtube_description':'','duration':''}
            save_record(target,value,form['revision'])
            flash('Video saved. Your website changes are live.')
            return redirect(url_for('video_admin.edit',video_id=target))
        except ValueError as exc: error=str(exc)
    return render_template('admin_video_edit.html',video=video,form=form,error=error,categories=CATEGORIES,token=csrf(),
        meta_title='Edit video | LaifuDreams Admin',robots_content='noindex,nofollow'), 400 if error else 200
