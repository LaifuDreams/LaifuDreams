"""Pure, read-only blog content loading and validation. No Flask needed."""
from __future__ import annotations
import datetime as dt
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit

BASE = Path(__file__).resolve().parent
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
TZ = ZoneInfo("America/New_York")
SITE = "https://laifudreams.com"


def parse_date(value):
    return dt.date.fromisoformat(value)


def published_now(post, at=None):
    """Only approved posts with a publication date at/before today are visible."""
    today = at or dt.datetime.now(TZ).date()
    return post.get("status") == "approved" and parse_date(post["publish_on"]) <= today


def clean_link(path):
    return isinstance(path,str) and path.startswith("/") and not path.startswith("//") and not any(c in path for c in ('\\', '\n', '\r', '\t', '<', '>', '"')) and not urlsplit(path).scheme


def validate(post, need_approval=False):
    if not isinstance(post,dict): raise ValueError("Post must be an object")
    slug = post.get('slug','')
    if not isinstance(slug,str) or not SLUG.fullmatch(slug): raise ValueError("Bad slug")
    for field in ('title','description','excerpt'):
        if not isinstance(post.get(field),str) or not post[field].strip(): raise ValueError("Missing "+field)
    if not 40 <= len(post['title']) <= 95: raise ValueError("Title length out of range")
    if not 100 <= len(post['description']) <= 180: raise ValueError("Description length out of range")
    if post.get('status') not in ('draft','approved'): raise ValueError("Invalid status")
    if need_approval and post.get('status') != 'approved': raise ValueError("Approval required")
    if not isinstance(post.get('blocks'),list) or len(post['blocks']) < 8: raise ValueError("Too little article content")
    total = []
    for item in post['blocks']:
        if not isinstance(item,dict) or item.get('type') not in ('h2','p','ul','ol','image','youtube'):
            raise ValueError("Unsupported content block")
        if item['type'] == 'h2' or item['type'] == 'p':
            if not isinstance(item.get('text'),str) or not item['text'].strip(): raise ValueError("Empty text")
            total.append(item['text'])
        elif item['type']=='image':
            alt=item.get('alt'); src=item.get('src'); caption=item.get('caption','')
            if not isinstance(alt,str) or not alt.strip() or len(alt)>250: raise ValueError('Image needs alt text')
            if not isinstance(src,str) or not re.fullmatch(r'/blog-assets/articles/[a-z0-9-]+/[a-zA-Z0-9_.-]+',src): raise ValueError('Invalid article image')
            if not isinstance(caption,str) or len(caption)>300: raise ValueError('Invalid image caption')
        elif item['type']=='youtube':
            if not isinstance(item.get('id'),str) or not re.fullmatch(r'[a-zA-Z0-9_-]{11}',item['id']): raise ValueError('Invalid YouTube ID')
        else:
            ls = item.get('items')
            if not isinstance(ls,list) or not ls or not all(isinstance(x,str) and x.strip() for x in ls):
                raise ValueError("Bad list block")
            total.extend(ls)
    if len(' '.join(total).split()) < 420: raise ValueError("Post needs more useful detail before publishing")
    for link in post.get('related_links',[]):
        if not isinstance(link,dict) or not isinstance(link.get('label'),str) or not clean_link(link.get('href')):
            raise ValueError("Unsafe/invalid related link")
    if post['status'] == 'approved':
        if not isinstance(post.get('publish_on'),str): raise ValueError("Missing publish_on")
        parse_date(post['publish_on'])
        if not isinstance(post.get('reviewed_by'),str) or not post['reviewed_by'].strip():
            raise ValueError("Reviewed-by confirmation required")
    return post


def read_post(path, need_approval=False):
    post = json.loads(Path(path).read_text(encoding='utf-8'))
    validate(post, need_approval=need_approval)
    if Path(path).stem != post['slug']: raise ValueError("Filename must match slug")
    return post


def all_posts(at=None):
    out=[]
    for p in (BASE/'published').glob('*.json'):
        try:
            post = read_post(p, need_approval=True)
            if published_now(post,at):out.append(post)
        except (ValueError,KeyError,TypeError,json.JSONDecodeError):
            # Refuse to show malformed content, fail closed.
            continue
    return sorted(out,key=lambda x:(x['publish_on'],x['title']),reverse=True)


def post_url(p): return SITE+'/blog/'+p['slug']
