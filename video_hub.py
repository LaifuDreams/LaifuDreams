"""LaifuDreams Video Hub 2.0. Watch pages and editorial approval are separate."""
from datetime import datetime
import json
import re
from pathlib import Path
from flask import Blueprint, render_template, abort

bp = Blueprint('video_hub', __name__)
DATA = Path(__file__).resolve().parent / 'data' / 'video_hub.json'
META_DESCRIPTIONS = json.loads(
    Path(__file__).with_name('video-meta-descriptions.json').read_text(encoding='utf-8')
)
META_TITLES = {
    'cute-dog-wallpapers-for-every-screen-laifudreams-wallpaper-dogs-zxwxi': 'Cute Dog Wallpapers for PC, Laptop & Phone',
    'bernie-called-shotgun-and-ended-up-as-my-lock-screen-want-one-of-your-pet': 'Bernie Calls Shotgun and Becomes a Phone Wallpaper',
    'bernie-saw-himself-on-my-phone-and-had-to-tell-the-whole-neighborhood': 'Bernie Meets His Custom Dog Wallpaper',
    'dear-santa-put-my-pup-on-my-phone-turn-your-pet-into-a-custom-wallpaper': 'Dear Santa, Put My Pup on My Phone',
    'for-the-pet-lover-who-has-everything-do-they-have-this-santapaws--wiiis': 'A Custom Christmas Wallpaper for Pet Lovers',
    'video-ir0a1KUVNi8': 'A Little Kitten, a Lot of Love: Wallpaper Story',
    'a-little-tour-of-the-laifudreams-dog-wallpaper-collection-dogwall-puh6c': 'A Tour of LaifuDreams Dog Wallpapers',
    'video-X6UAX1kdWQ4': 'Can Cute Dog Wallpapers Save the World?',
}

GROUPS = {
    'Quiz': 'MKONtPESE2E HQ0E1fkN3Ao PtbnjGBwBD4',
 'Custom Pet Art': 'fYf8JmnW30s mtHdkE9Zt3A eRNeujWIiIs SUJqkZYMx8g JsxHvfAN_PY qBiVEtXc-oc yAVyBrSLVMc',
 'Behind the Scenes': 'rg2NBEfTo2I',
 'Wallpaper Reveals': 'AJ4O9amDR90 abV9vGKtyuY UYgpXy1JBQ0 f6YrSLjgORQ 35Dsp55S5Vo U8UmOqY0bpc N24URyWdE1M D8Ou9XbFkpk 1XDE68arcD8 bLVEQNcMgQc KU9bqCY7V84 U8JxpQZQlCc mLstG_znhwg bShiUYeYBoA uadpfG0kidY aiKBgc-iwZI REgbnaD8Aew LLnyHzsPLEg eo4IU5gXpTQ',
 'Dog Adventures': 't3kN3Te2pTQ zPxo7EUO03c 6zoHEUDLxDA',
 'Wallpaper Collections': 'NvADyzvlo3A Vxtdin1DZp0 5Jrwc4ilCAc qZiNHuwIhY8 GXHg6UC3rBY EDtuZdaGeh0 lOVjH2puH6c 8QpOrCZXwXI',
 'More videos': 'VclUpyauIY4 44cSkhUTMpY',
}
CURATED = {key: group for group, ids in GROUPS.items() for key in ids.split()}

def items():
    try:
        data = json.loads(DATA.read_text(encoding='utf-8'))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []

def article_ready(v):
    return bool(v.get('approved')) and len(str(v.get('article') or '').split()) >= 200

def approved():
    # Existing sitemap/editorial integrations retain their original contract.
    return [v for v in items() if article_ready(v)]

def category(v):
    if v.get('id') in ('VclUpyauIY4', '44cSkhUTMpY'):
        return 'Wallpaper Collections'
    return CURATED.get(v.get('id'), 'More videos')

def catalog():
    output = []
    # LAIFUDREAMS-VIDEO-EDITOR-V1
    from video_admin import editor_items, apply_public_edits
    for raw in editor_items(items()):
        if not isinstance(raw, dict) or not re.fullmatch(r'[A-Za-z0-9_-]{11}', str(raw.get('id', ''))):
            continue
        v = dict(raw)
        if not re.fullmatch(r'[A-Za-z0-9_-]+', str(v.get('slug', ''))):
            continue
        title = re.sub(r'#\w+', '', str(v.get('title') or ''), flags=re.UNICODE)
        title = re.sub(r'\s*\|\s*LaifuDreams\s*$', '', title, flags=re.I)
        title = re.sub(r'\s+', ' ', title).strip(' |—-')
        v['display_title'] = title or 'LaifuDreams video'
        # LAIFUDREAMS-COLLECTION-TITLES-V1
        v['display_title'] = {'VclUpyauIY4': 'Shiba Inu Dreams — Wallpaper Collection', '44cSkhUTMpY': 'Dachshund Dreams — Wallpaper Collection'}.get(v['id'], v['display_title'])
        if v['id'] == 'NvADyzvlo3A':
            v['display_title'] = 'Ragdoll Dreams — Fluffy Edition Wallpaper Pack'
        v['category'] = category(v)
        v['thumbnail'] = 'https://i.ytimg.com/vi/' + v['id'] + '/hqdefault.jpg'
        v['portrait'] = True
        v['article_ready'] = article_ready(v)
        v['published_at'] = str(v.get('published_at') or '')
        v['watch_url'] = '/videos/' + v['slug']
        v = apply_public_edits(v)
        output.append(v)
    return sorted(output, key=lambda v: v['published_at'], reverse=True)

def public_paths():
    return ['/videos'] + [v['watch_url'] for v in catalog()]

@bp.route('/videos')
def index():
    videos = catalog()
    # Prefer verified local artwork on the video index.
    for video in videos:
        video_id = video['id']
        if not re.fullmatch(r'[A-Za-z0-9_-]{11}', video_id):
            continue
        thumbnail = video.get('thumbnail')
        default_url = f'https://i.ytimg.com/vi/{video_id}/hqdefault.jpg'
        local_path = f'/static/video-index-thumbnails/{video_id}.jpg'
        if thumbnail == default_url and (Path(__file__).resolve().parent / local_path[1:]).is_file():
            video['thumbnail'] = local_path
    return render_template('video_hub/index.html', videos=videos,
        categories=[c for c in GROUPS if any(v['category'] == c for v in videos)],
        meta_title='Pet Videos | LaifuDreams',
        meta_description=META_DESCRIPTIONS['/videos'],
        canonical_url='https://laifudreams.com/videos')


# LAIFUDREAMS-VIDEO-DESCRIPTIONS-V1
def watch_description(video_id):
    from video_admin import edited_description
    edited = edited_description(video_id)
    if edited is not None: return edited
    try:
        descriptions = json.loads(DATA.with_name('video_descriptions.json').read_text(encoding='utf-8'))
        value = descriptions.get(video_id, '') if isinstance(descriptions, dict) else ''
        return value if isinstance(value, str) else ''
    except (OSError, ValueError):
        return ''

def related_videos(videos, current):
    # Reserve the neighboring watch pages so older videos get incoming links too.
    ordered = sorted(videos, key=lambda video: video['category'])
    index = next(i for i, video in enumerate(ordered) if video['id'] == current['id'])
    following = ordered[index + 1:] + ordered[:index]
    if len(following) <= 6:
        return following
    neighbors = [following[0], following[-1]]
    others = sorted(following[1:-1], key=lambda video: video['category'] != current['category'])
    return neighbors + others[:4]


def video_schema(video, description, canonical):
    upload_date = video['published_at']
    if video['id'] == 'hpml_OBcL-Q':
        # Verified on this video's YouTube watch page.
        upload_date = '2026-11-10T17:29:33-08:00'
    try:
        datetime.fromisoformat(upload_date.replace('Z', '+00:00'))
    except ValueError:
        return None
    return {
        '@context': 'https://schema.org',
        '@type': 'VideoObject',
        'name': video['display_title'],
        'description': description,
        'thumbnailUrl': [video['thumbnail']],
        'uploadDate': upload_date,
        'embedUrl': 'https://www.youtube-nocookie.com/embed/' + video['id'],
        'url': canonical,
        **({'duration': video['duration']} if re.fullmatch(r'PT(?:[0-9]+H)?(?:[0-9]+M)?(?:[0-9]+S)?', str(video.get('duration') or '')) and video.get('duration') != 'PT' else {}),
    }


seo_watch_titles = {'siberian-husky-dreams-wallpaper-pack-ageh0': 'Siberian Husky Wallpaper Preview', 'labrador-dreams-wallpaper-pack-c3rby': 'Labrador Wallpaper Preview'}

@bp.route('/videos/<slug>')
def detail(slug):
    videos = catalog()
    v = next((x for x in videos if x['slug'] == slug), None)
    if v is None:
        abort(404)
    description = META_DESCRIPTIONS.get(v['watch_url'], 'Watch ' + v['display_title'] + ' on LaifuDreams.')
    canonical = 'https://laifudreams.com' + v['watch_url']
    return render_template('video_hub/detail.html', v=v, related=related_videos(videos, v),
        watch_description=watch_description(v['id']),
        watch_page_heading=seo_watch_titles.get(slug),
        meta_title=(seo_watch_titles[slug] + " | LaifuDreams" if slug in seo_watch_titles else (META_TITLES.get(slug, v['display_title']) + ' | LaifuDreams')),
        meta_description=description, video_jsonld=video_schema(v, description, canonical),
        meta_image=v['thumbnail'], canonical_url=canonical)

# LAIFUDREAMS-DESKTOP-VIDEO-SEO-V1
