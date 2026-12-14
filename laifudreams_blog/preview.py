"""Generate clickable static previews with Jinja2; no Flask app modification."""
import datetime as dt
import html
import json
import re
import shutil
from pathlib import Path
from jinja2 import Environment, FileSystemLoader, select_autoescape
from .core import BASE, read_post, SITE, TZ

HERE=BASE.parent
OUT=HERE/'Preview'


def preview():
    OUT.mkdir(exist_ok=True)
    shutil.copy2(BASE/'static'/'journal.css',OUT/'journal.css')
    env=Environment(loader=FileSystemLoader(str(BASE/'templates')),autoescape=select_autoescape(['html']))
    # Previews use local files, and never write to the store or published directory.
    env.globals['url_for']=lambda endpoint, filename: 'journal.css'
    posts=[read_post(x) for x in sorted((BASE/'drafts').glob('*.json'))]
    today=dt.datetime.now(TZ).date().isoformat()
    posts=sorted(posts,key=lambda x:x['title'])
    for post in posts: post['publish_on']=today
    index=env.get_template('journal_index.html').render(posts=posts,site=SITE,blog_url=SITE+'/blog',title='LaifuDreams Journal | Dog Wallpapers & Creative Tips',description='Practical guides for dog wallpapers, custom pet artwork, and choosing backgrounds for your favorite devices.')
    (OUT/'index.html').write_text(_localize(index),'utf-8')
    for p in posts:
        schema={'@context':'https://schema.org','@type':'BlogPosting','headline':p['title'],'datePublished':today,'author':{'@type':'Organization','name':'LaifuDreams'}}
        raw=json.dumps(schema).replace('<','\\u003c').replace('>','\\u003e')
        page=env.get_template('journal_article.html').render(post=p,posts=[r for r in posts if r['slug']!=p['slug']][:3],site=SITE,blog_url=SITE+'/blog/'+p['slug'],title=p['title']+' | LaifuDreams',description=p['description'],jsonld=raw)
        (OUT/(p['slug']+'.html')).write_text(_localize(page),'utf-8')
    print('PREVIEW ONLY:',OUT/'index.html',f'({len(posts)} draft articles)')


def _localize(src):
    src=src.replace('<body>','<body><div class="preview-flag">DRAFT PREVIEW ONLY · NOT LIVE OR INDEXED</div>')
    for p in sorted((BASE/'drafts').glob('*.json')):
        slug=p.stem
        src=src.replace('href="/blog/'+slug+'"',f'href="{slug}.html"')
    src=src.replace('href="/blog"','href="index.html"')
    src=src.replace('href="/blog/feed.xml"','href="index.html"')
    for path in ('/shop','/your-pet-dreams','/'):
        src=src.replace('href="'+path+'"','href="'+SITE+path+'"')
    css='<style>.preview-flag{position:relative;text-align:center;background:#fff0af;color:#403300;padding:8px;font:bold 12px/1.5 system-ui,sans-serif;letter-spacing:.05em}</style>'
    return src.replace('</head>',css+'</head>')

if __name__=='__main__':preview()
