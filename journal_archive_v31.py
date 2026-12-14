"""Recoverable Journal draft archiving; never modifies published articles."""
import datetime as dt
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from laifudreams_blog.core import BASE, SLUG

DRAFTS = BASE / 'drafts'
PUBLISHED = BASE / 'published'
ARCHIVE = BASE / 'journal_studio_archive'
AUDIT = BASE / 'journal_studio_archive_audit.jsonl'

def checked(slug):
    if not isinstance(slug,str) or not SLUG.fullmatch(slug):
        raise ValueError('Invalid article slug')
    return slug + '.json'

def load(path,slug):
    if not path.is_file() or path.is_symlink():
        raise ValueError('Article not found')
    raw=path.read_bytes()
    data=json.loads(raw)
    if not isinstance(data,dict) or data.get('slug') != slug:
        raise ValueError('Article slug does not match filename')
    return data,raw

def duplicate_status(slug):
    name=checked(slug)
    try:
        draft,_=load(DRAFTS/name,slug)
    except (OSError,ValueError,TypeError,json.JSONDecodeError):
        return 'unavailable'
    pub=PUBLISHED/name
    if not pub.is_file():return 'none'
    try: published,_=load(pub,slug)
    except (OSError,ValueError,TypeError,json.JSONDecodeError):return 'published-file-unreadable'
    # Ignore expected workflow metadata only. Other differences require review.
    ignore={'status','publish_on','reviewed_by'}
    d={k:v for k,v in draft.items() if k not in ignore}
    p={k:v for k,v in published.items() if k not in ignore}
    return 'same-content' if d==p else 'different-content'

def archived():
    rows=[]
    if not ARCHIVE.exists():return rows
    for p in sorted(ARCHIVE.glob('*.json')):
        if p.is_symlink():continue
        try:
            d=json.loads(p.read_text(encoding='utf-8'))
            slug=d.get('slug')
            if not isinstance(slug,str) or not SLUG.fullmatch(slug):continue
            if not p.name.startswith(slug+'--'):continue
            rows.append({'id':p.stem,'slug':slug,'title':str(d.get('title') or slug)[:180]})
        except (OSError,ValueError,TypeError):continue
    return rows

def audit(action,slug,filename):
    record={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'action':action,'slug':slug,'archive_file':filename}
    with AUDIT.open('a',encoding='utf-8') as f:
        f.write(json.dumps(record,ensure_ascii=False)+'\n')

def archive(slug):
    name=checked(slug)
    source=DRAFTS/name
    data,raw=load(source,slug)
    if data.get('status')!='draft':raise ValueError('Only drafts can be archived')
    ARCHIVE.mkdir(parents=True,exist_ok=True)
    stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    target=ARCHIVE/(slug+'--'+stamp+'.json')
    # Write durable archive copy before removing the original.
    with target.open('xb') as f:
        f.write(raw);f.flush();os.fsync(f.fileno())
    # If draft changed during archiving, leave it untouched.
    if source.read_bytes()!=raw:
        raise ValueError('Draft changed while archiving; original left in place')
    source.unlink()
    audit('archive',slug,target.name)
    return target.name

def restore(archive_id):
    if not isinstance(archive_id,str) or len(archive_id)>200 or not __import__('re').fullmatch(r'[a-z0-9-]+--\d{8}T\d{12}Z',archive_id):
        raise ValueError('Invalid archive identifier')
    source=ARCHIVE/(archive_id+'.json')
    if source.is_symlink():raise ValueError('Invalid archive entry')
    data,raw=load(source,archive_id.split('--',1)[0])
    slug=data['slug']
    if data.get('status')!='draft':raise ValueError('Only draft archives can be restored')
    dest=DRAFTS/checked(slug)
    if dest.exists():raise FileExistsError('A draft with this slug already exists')
    DRAFTS.mkdir(parents=True,exist_ok=True)
    # Exclusive creation ensures a concurrent draft cannot be overwritten.
    with dest.open('xb') as f:
        f.write(raw);f.flush();os.fsync(f.fileno())
    source.unlink()
    audit('restore',slug,source.name)
    return slug
