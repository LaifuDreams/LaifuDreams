"""Journal Studio 3.0 phase 1: safe draft editing helpers."""
import datetime as dt
import json
import os
import re
import tempfile
from pathlib import Path
from laifudreams_blog.core import BASE, SLUG, TZ, validate

DRAFTS = BASE / 'drafts'
PUBLISHED = BASE / 'published'
MAX_BODY = 120000

def slugify(value):
    value = re.sub(r'[^a-z0-9]+', '-', value.lower()).strip('-')[:90].strip('-')
    if not SLUG.fullmatch(value):
        raise ValueError('Enter a title or slug using letters and numbers.')
    return value

def to_blocks(body):
    blocks=[]; para=[]; items=[]; kind=None
    def flush():
        nonlocal para,items,kind
        if para:
            blocks.append({'type':'p','text':('\n'.join(para) if para[0].startswith('|') and para[0].endswith('|') else ' '.join(para))});para=[]
        if items:
            blocks.append({'type':kind,'items':items});items=[];kind=None
    for raw in body.splitlines()+['']:
        line=raw.strip()
        if not line: flush();continue
        image=re.fullmatch(r'!\[([^\]\n]{1,250})\]\((/blog-assets/articles/[a-z0-9-]+/[a-zA-Z0-9_.-]+)(?: \"([^\"\n]{0,300})\")?\)',line)
        if image:
            flush();blocks.append({'type':'image','alt':image.group(1),'src':image.group(2),'caption':image.group(3) or ''});continue
        video=re.fullmatch(r'@\[youtube\]\(([a-zA-Z0-9_-]{11})\)',line)
        if video:
            flush();blocks.append({'type':'youtube','id':video.group(1)});continue
        if line == '---' or line == '***':
            flush();blocks.append({'type':'p','text':line});continue
        if line.startswith('### ') or line.startswith('#### '):
            flush();blocks.append({'type':'p','text':line});continue
        if line.startswith('## '):
            flush();blocks.append({'type':'h2','text':line[3:].strip()});continue
        # Keep consecutive Markdown table rows together, including newlines.
        if line.startswith('|') and line.endswith('|'):
            if items:flush()
            if para and not (para[0].startswith('|') and para[0].endswith('|')):flush()
            para.append(line);continue
        if para and para[0].startswith('|') and para[0].endswith('|'):flush()
        match=re.match(r'^([0-9]+[.)] |[-*] )(.*)$',line)
        if match:
            if para:flush()
            nextkind='ol' if match.group(1)[0].isdigit() else 'ul'
            if items and nextkind!=kind:flush()
            kind=nextkind;items.append(match.group(2).strip());continue
        if items:flush()
        para.append(line)
    return [b for b in blocks if (b.get('text') or b.get('items') or b.get('type') in ('image','youtube'))]

def to_markdown(blocks):
    result=[]
    for b in blocks:
        t=b.get('type')
        if t=='h2':result.append('## '+str(b.get('text','')))
        elif t=='p':result.append(str(b.get('text','')))
        elif t=='image':
            alt=str(b.get('alt','')).replace(']','')
            caption=str(b.get('caption','')).replace('"','')
            result.append(f'![{alt}]({b.get("src","")} "{caption}")')
        elif t=='youtube':result.append('@[youtube]('+str(b.get('id',''))+')')
        elif t in ('ul','ol'):
            result.append('\n'.join((f'{i}. ' if t=='ol' else '- ')+str(x) for i,x in enumerate(b.get('items',[]),1)))
    return '\n\n'.join(result)

def read_draft(slug):
    if not SLUG.fullmatch(slug):raise ValueError('Invalid slug')
    p=DRAFTS/(slug+'.json')
    post=json.loads(p.read_text(encoding='utf-8'))
    if not isinstance(post,dict) or post.get('slug')!=slug or post.get('status')!='draft':
        raise ValueError('Not an editable draft')
    return post

def listing():
    rows=[]
    for folder in (DRAFTS,PUBLISHED):
        for p in folder.glob('*.json'):
            try:
                d=json.loads(p.read_text(encoding='utf-8'))
                if isinstance(d,dict) and d.get('slug')==p.stem:
                    rows.append({'slug':p.stem,'title':str(d.get('title') or p.stem),
                                 'excerpt':str(d.get('excerpt') or ''),
                                 'status':('published' if folder==PUBLISHED and d.get('publish_on','')<=dt.datetime.now(TZ).date().isoformat() else 'scheduled' if folder==PUBLISHED else 'draft'),
                                 'date':d.get('publish_on','')})
            except (OSError,ValueError,TypeError):continue
    return sorted(rows,key=lambda x:(x['status']!='draft',x['title'].lower()))

def save(form,original=None):
    title=str(form.get('title','')).strip()
    if not title or len(title)>150:raise ValueError('Title must be 1–150 characters')
    slug=slugify(str(form.get('slug','')).strip() or title)
    if original and slug!=original:raise ValueError('Slug cannot be changed after draft creation')
    description=str(form.get('description','')).strip()
    excerpt=str(form.get('excerpt','')).strip()
    category=str(form.get('category','Pet Wallpaper Guides')).strip()
    body=str(form.get('body',''))
    if len(description)>300 or len(excerpt)>600 or len(category)>100 or len(body)>MAX_BODY:
        raise ValueError('One or more fields exceed the size limit')
    if any(ord(ch)<32 and ch not in '\n\r\t' for ch in body):raise ValueError('Invalid control character')
    dest=DRAFTS/(slug+'.json')
    if (PUBLISHED/dest.name).exists():raise ValueError('This slug is already published; published articles are protected')
    if original:
        old=read_draft(original)
    else:
        if dest.exists():raise ValueError('Draft slug already exists')
        old={}
    post=dict(old)
    post.update(slug=slug,title=title,description=description,excerpt=excerpt,category=category,
                status='draft',blocks=to_blocks(body),
                reading_minutes=max(1,round(len(body.split())/210)),
                related_links=old.get('related_links',[]))
    # Incomplete drafts are allowed. Publishing still uses the strict existing validator.
    DRAFTS.mkdir(parents=True,exist_ok=True)
    if original:
        revisions=BASE/'journal_studio_revisions'/slug
        revisions.mkdir(parents=True,exist_ok=True)
        stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        (revisions/(stamp+'.json')).write_bytes(dest.read_bytes())
    payload=(json.dumps(post,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
    fd,tmp=tempfile.mkstemp(prefix='.journal-',suffix='.tmp',dir=str(DRAFTS))
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(payload);f.flush();os.fsync(f.fileno())
        os.replace(tmp,dest)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    return slug

def publication_check(slug):
    post=read_draft(slug)
    validate(post)
    return post
