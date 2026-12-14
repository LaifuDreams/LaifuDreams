"""Plug-in Flask Blueprint for LaifuDreams Journal.
Register explicitly in your existing app.py after checking current routes.
"""
import datetime as dt
import html
import json
import re
from pathlib import Path
from flask import Blueprint, abort, make_response, render_template, url_for
from .core import all_posts, post_url, SITE, TZ, SLUG

blog_bp=Blueprint('laifu_journal',__name__,template_folder='templates',static_folder='static',static_url_path='/blog-assets')

from journal_formatting_v32 import render_markdown, render_inline
from .journal_images import journal_cover

blog_bp.add_app_template_global(journal_cover)

@blog_bp.app_template_filter('laifu_md')
def laifu_md(value):
    return render_markdown(value)

@blog_bp.app_template_filter('laifu_inline')
def laifu_inline(value):
    return render_inline(value)



_IMAGE_PATH = re.compile(r"/blog-assets/((?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_.-]+\.(?:png|jpe?g|webp|gif))", re.IGNORECASE)


def _article_share_image(post):
    """Use the first available image in the same order as the article body."""
    section_images = post.get("section_images") or {}
    image_groups = post.get("image_groups") or {}
    for number, block in enumerate(post["blocks"], start=1):
        candidates = []
        if block["type"] == "h2":
            candidates.extend(
                (f"/blog-assets/articles/{post['slug']}/{image['file']}", image.get("alt"))
                for image in section_images.get(block["text"], [])
                if isinstance(image, dict) and image.get("file")
            )
        elif block["type"] == "image":
            candidates.append((block["src"], block.get("alt")))
        candidates.extend(
            (image.get("src"), image.get("alt"))
            for image in image_groups.get(str(number), [])
            if isinstance(image, dict)
        )
        for source, alt in candidates:
            match = _IMAGE_PATH.fullmatch(source) if isinstance(source, str) else None
            if match and (Path(blog_bp.static_folder) / match[1]).is_file():
                return SITE + source, alt or post["title"]
    return None, None


ARTICLE_META_TITLES = {
    'corgi-phone-wallpapers': 'Cute Corgi Wallpaper: 4 Ideas for Your Phone',
    'dog-wallpaper-lock-screen-clock': 'Dog Wallpaper That Fits Your Lock Screen Clock',
    'why-i-created-laifudreams': 'Why I Started LaifuDreams',
    'behind-laifudreams-custom-pet-wallpapers': 'How We Make Custom Pet Wallpapers',
    'bernie-photo-to-wallpaper': 'From Bow Tie to Wallpaper: Bernie’s Makeover',
    'turn-your-dogs-photo-into-a-phone-wallpaper': 'Turn Your Dog’s Photo Into a Phone Wallpaper',
}


def _markup(post):
    data={
        '@context':'https://schema.org','@type':'BlogPosting','headline':post['title'],
        'description':post['description'],'url':post_url(post),
        'mainEntityOfPage':{'@type':'WebPage','@id':post_url(post)},
        'datePublished':post['publish_on'], 'dateModified':post['publish_on'],
        'author':{'@type':'Organization','name':'LaifuDreams','url':SITE},
        'publisher':{'@type':'Organization','name':'LaifuDreams','url':SITE}
    }
    return json.dumps(data,ensure_ascii=False).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026')


@blog_bp.route('/blog/_ready')
def journal_ready():
    # Small, non-sensitive deployment smoke-test endpoint.
    r=make_response('LaifuDreams Journal ready',200)
    r.headers['X-Robots-Tag']='noindex, nofollow'
    r.headers['Cache-Control']='no-store'
    r.headers['Content-Type']='text/plain; charset=utf-8'
    return r


@blog_bp.route('/blog')
@blog_bp.route('/blog/')
def journal_index():
    posts=all_posts()
    # Live landing exists but cannot be indexed while article list is empty.
    return render_template('journal_index.html',posts=posts,site=SITE,blog_url=SITE+'/blog',robots='index,follow' if posts else 'noindex,follow',title='LaifuDreams Journal | Dog Wallpapers & Creative Tips',description='Practical guides for dog wallpapers, custom pet artwork, and choosing backgrounds for your favorite devices.')


@blog_bp.route('/blog/<slug>')
def journal_article(slug):
    if not SLUG.fullmatch(slug): abort(404)
    post=next((p for p in all_posts() if p['slug']==slug),None)
    if post is None: abort(404)
    share_image, share_image_alt = _article_share_image(post)
    return render_template(
        'journal_article.html',
        post=post,
        posts=[p for p in all_posts() if p['slug'] != slug][:3],
        site=SITE,
        blog_url=post_url(post),
        title=ARTICLE_META_TITLES.get(slug, post['title']) + ' | LaifuDreams',
        description=post['description'],
        jsonld=_markup(post),
        share_image=share_image,
        share_image_alt=share_image_alt,
    )


@blog_bp.route('/blog/sitemap.xml')
def journal_sitemap():
    posts=all_posts()
    if not posts: abort(404)
    entries=[(SITE+'/blog', max(p['publish_on'] for p in posts))]+[(post_url(p),p['publish_on']) for p in posts]
    body='<?xml version="1.0" encoding="utf-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'+''.join('<url><loc>'+html.escape(u,quote=True)+'</loc><lastmod>'+d+'</lastmod></url>' for u,d in entries)+'</urlset>'
    r=make_response(body);r.headers['Content-Type']='application/xml; charset=utf-8';return r


@blog_bp.route('/blog/feed.xml')
def journal_feed():
    posts=all_posts()
    if not posts: abort(404)
    def tag(name,value):return '<'+name+'>'+html.escape(str(value),quote=True)+'</'+name+'>'
    items=''.join('<item>'+tag('title',p['title'])+tag('link',post_url(p))+tag('guid',post_url(p))+tag('description',p['excerpt'])+'</item>' for p in posts)
    body='<?xml version="1.0" encoding="utf-8"?><rss version="2.0"><channel>'+tag('title','LaifuDreams Journal')+tag('link',SITE+'/blog')+tag('description','Pet wallpaper guides and LaifuDreams news')+items+'</channel></rss>'
    r=make_response(body);r.headers['Content-Type']='application/rss+xml; charset=utf-8';return r
