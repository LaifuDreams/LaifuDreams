"""LaifuDreams Christmas video extension, independent of catalog/admin data."""
from datetime import datetime
from zoneinfo import ZoneInfo
from xml.etree import ElementTree as ET
from flask import render_template, request

COLLECTION = '/videos/christmas'
WATCH = '/videos/personalized-christmas-pet-wallpaper'
POSTER = '/static/video-index-thumbnails/rNZC1FmYNow-christmas-v1.jpg'
MEDIA = '/static/videos/rNZC1FmYNow-christmas-v1.mp4'
UPLOAD_DATE = '2026-12-07'
EXPIRES = '2027-01-01T00:00:00'
TITLE = 'Their Favorite Pet. Their Favorite Gift.'
DESCRIPTION = 'Watch the LaifuDreams Christmas commercial and discover how a favorite pet photo can inspire a personalized phone wallpaper for a dog or cat lover.'
NEW = dict(id='rNZC1FmYNow', slug=WATCH.rsplit('/',1)[1], watch_url=WATCH,
           thumbnail=POSTER, display_title=TITLE, category='Custom Pet Art',
           portrait=True, published_at=UPLOAD_DATE, article_ready=False)
OLD = [
    dict(id='LZZTavmhm3c', slug='what-if-your-dog-starred-in-a-christmas-card', display_title='What If Your Dog Starred in a Christmas Card?', summary='Imagine a favorite dog as the star of a festive illustration. Get ideas for a holiday scene that also works on a phone lock screen.'),
    dict(id='hTluUeDpOQw', slug='dear-santa-put-my-pup-on-my-phone-turn-your-pet-into-a-custom-wallpaper', display_title='Dear Santa, Put My Pup on My Phone!', summary='A Christmas wish with a personal twist: put a beloved pup on the phone screen and carry that familiar face into the new year.'),
    dict(id='eRNeujWIiIs', slug='for-the-pet-lover-who-has-everything-do-they-have-this-santapaws--wiiis', display_title='For the Pet Lover Who Has Everything…', summary='A different kind of gift idea for someone who already has the usual pet-themed presents: a digital keepsake featuring their own companion.'),
]
for item in OLD:
    item.update(watch_url='/videos/'+item['slug'], thumbnail='/static/video-index-thumbnails/'+item['id']+'.jpg', category='Custom Pet Art')


def cards():
    # Existing slugs remain authoritative. If the native catalog has changed,
    # use its current approved URL instead of introducing a duplicate.
    from video_hub import approved
    native = {v['id']: v for v in approved() if isinstance(v, dict) and 'id' in v}
    result = [dict(NEW, summary=DESCRIPTION)]
    for item in OLD:
        existing = native.get(item['id'], {})
        slug = existing.get('slug') or item['slug']
        path = existing.get('watch_url') or '/videos/'+slug
        if not isinstance(path, str) or not path.startswith('/videos/') or path.startswith('//'):
            path = item['watch_url']
        result.append(dict(item, watch_url=path))
    return result


def promo_active(now=None):
    tz = ZoneInfo('America/New_York')
    now = now or datetime.now(tz)
    return now < datetime.fromisoformat(EXPIRES).replace(tzinfo=tz)


def video_schema(public_url):
    return {'@context':'https://schema.org','@type':'VideoObject','name':TITLE,
            'description':DESCRIPTION,'thumbnailUrl':[public_url(POSTER)],
            'uploadDate':UPLOAD_DATE,'duration':'PT28S','contentUrl':public_url(MEDIA),
            'embedUrl':'https://www.youtube-nocookie.com/embed/rNZC1FmYNow',
            'url':public_url(WATCH),'inLanguage':'en',
            'publisher':{'@id':public_url('/#organization')}}


def add_video_sitemap(url_node, loc, public_url):
    if loc != public_url(WATCH):
        return
    ns = 'http://www.google.com/schemas/sitemap-video/1.1'
    ET.register_namespace('video', ns)
    element = ET.SubElement(url_node, '{'+ns+'}video')
    for name, value in [('thumbnail_loc',public_url(POSTER)),('title',TITLE),('description',DESCRIPTION),('content_loc',public_url(MEDIA)),('duration','28'),('publication_date',UPLOAD_DATE)]:
        ET.SubElement(element, '{'+ns+'}'+name).text = value


def install_christmas_collection(app, public_url):
    def crumbs(label, path, collection=False):
        entries=[('Home','/'),('Videos','/videos')]
        if collection:
            entries.append(('Christmas videos',COLLECTION))
        entries.append((label,path))
        return {'@context':'https://schema.org','@type':'BreadcrumbList','itemListElement':[
            {'@type':'ListItem','position':i,'name':n,'item':public_url(p)} for i,(n,p) in enumerate(entries,1)]}

    @app.context_processor
    def christmas_context():
        if not request.path.startswith('/videos'):
            return {}
        return {'ld_christmas_featured':NEW,'ld_christmas_ids':tuple(v['id'] for v in OLD)+ (NEW['id'],),
                'ld_christmas_active':promo_active(), 'ld_christmas_expiry':'January 1, 2027'}

    @app.get(COLLECTION)
    def ld_christmas_collection():
        videos=cards()
        schema={'@context':'https://schema.org','@type':'CollectionPage','name':'Christmas Pet Videos & Personalized Pet Gifts',
                'url':public_url(COLLECTION),'description':'Four festive LaifuDreams videos and personalized pet gift ideas.',
                'mainEntity':{'@type':'ItemList','itemListElement':[
                    {'@type':'ListItem','position':i,'name':v['display_title'],'url':public_url(v['watch_url'])} for i,v in enumerate(videos,1)]}}
        return render_template('christmas_collection/collection.html', videos=videos,
            meta_title='Christmas Pet Videos & Personalized Pet Gifts | LaifuDreams',
            meta_description='Watch four festive pet videos and find personalized Christmas gift ideas for dog and cat lovers, from custom phone wallpapers to digital wallpaper packs.',
            canonical_url=public_url(COLLECTION),meta_image=public_url(POSTER),
            page_schema=schema,breadcrumb_schema=crumbs('Christmas videos',COLLECTION))

    @app.get(WATCH)
    def ld_christmas_watch():
        return render_template('christmas_collection/watch.html',video=NEW,related=cards()[1:],
            meta_title='Personalized Christmas Pet Wallpaper Gift Video | LaifuDreams',
            meta_description=DESCRIPTION,canonical_url=public_url(WATCH),meta_image=public_url(POSTER),
            og_type='video.other',page_schema=video_schema(public_url),
            breadcrumb_schema=crumbs(TITLE,WATCH,True),media_url=MEDIA)
