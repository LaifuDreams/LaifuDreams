"""Private owner-test beta, automatic local generation; no customer intake yet."""
import os, time, sqlite3, secrets, hashlib, hmac, re, io, sys, fcntl, json, warnings
from PIL import Image, ImageOps
from pathlib import Path
from contextlib import closing
import preview_studio_v37a as a
import preview_studio_bridge_v37b as b
ROOT=a.ROOT/'automatic-beta'
TTL=7*86400
# LD-V37C-SMART-UPLOAD-V2: beta-only limits. Stored JPEG still <= 1 MiB.
MAX_UPLOAD=25*1024*1024
MAX_BODY=MAX_UPLOAD+128*1024
MAX_PIXELS=50_000_000

def clean_photo(raw):
    if not raw or len(raw)>MAX_UPLOAD:raise ValueError('Choose a photo no larger than 25 MiB.')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error',Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as im:
                if im.format not in ('JPEG','PNG','WEBP') or getattr(im,'n_frames',1)!=1:
                    raise ValueError('Choose a still JPEG, PNG or WebP photo. HEIC is not supported yet.')
                if im.width*im.height>MAX_PIXELS or min(im.size)<32:
                    raise ValueError('Photo must be at least 32 pixels on each side and no more than 50 megapixels.')
                # Downsample JPEG at decode where supported, before full RGB conversion.
                im.draft('RGB',(1600,1600))
                im.load()
                im=ImageOps.exif_transpose(im).convert('RGB')
                im.thumbnail((1280,1280),Image.Resampling.LANCZOS)
                for quality in (85,75,65,55,45):
                    out=io.BytesIO();im.save(out,format='JPEG',quality=quality)
                    if out.tell()<=a.MAX_STORED:return out.getvalue()
        raise ValueError('Photo could not be optimized. Try a different photo.')
    except (OSError,Image.DecompressionBombError,Image.DecompressionBombWarning,SyntaxError,OverflowError) as e:
        raise ValueError('Photo could not be read safely. Choose a valid JPEG, PNG or WebP.') from None
STYLES={'Cute Cartoon':'animagine','Dreamy Watercolor':'juggernaut','Creative Watercolor':'flux'}
STAGES={'queued':'Waiting in queue','running':'Creating your artwork','ready':'Your Pet Dream is ready!','failed':'Generation stopped. Please try later.'}
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def folder(root):
    if not root.parent.exists():root.parent.mkdir(mode=0o700)
    a.private(root.parent,True)
    root.mkdir(mode=0o700,exist_ok=True);a.private(root,True)
def db(root):
    folder(root);p=root/'beta.sqlite3'
    if not p.exists():
        try:os.close(os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600))
        except FileExistsError:pass
    a.private(p);c=sqlite3.connect(p,timeout=10);c.row_factory=sqlite3.Row
    c.execute('PRAGMA secure_delete=ON');c.execute('CREATE TABLE IF NOT EXISTS jobs(ref TEXT PRIMARY KEY, digest TEXT UNIQUE, created INTEGER, expires INTEGER, style TEXT, engine TEXT, state TEXT, photo BLOB, result BLOB, duration INTEGER)');c.commit();return c

def config(root):
    p=root/'access.sha256'
    if not p.exists():return None
    a.private(root.parent,True);a.private(root,True);a.private(p);s=p.read_text().strip();return s if re.fullmatch('[a-f0-9]{64}',s) else None

def submit(root,raw,style):
    if style not in STYLES:raise ValueError('Choose an available style.')
    jpeg=clean_photo(raw);now=int(time.time());code=secrets.token_urlsafe(32)
    with closing(db(root)) as c,c:
        c.execute('BEGIN IMMEDIATE');c.execute('DELETE FROM jobs WHERE expires<=? AND state!=\'running\'',(now,))
        if c.execute('SELECT count(*) FROM jobs WHERE created>?',(now-86400,)).fetchone()[0]>=100:raise ValueError('Daily beta limit reached.')
        if c.execute("SELECT count(*) FROM jobs WHERE state IN ('queued','running')").fetchone()[0]>=3:raise ValueError('The beta queue is full. Try later.')
        if c.execute('SELECT count(*) FROM jobs').fetchone()[0]>=700:raise ValueError('Beta storage limit reached.')
        c.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?)',(secrets.token_hex(16),digest(code),now,now+TTL,style,STYLES[style],'queued',jpeg,None,None))
    return code

def lookup(root,code):
    if not isinstance(code,str) or not a.CODE.fullmatch(code):return None
    with closing(db(root)) as c:
        r=c.execute('SELECT * FROM jobs WHERE digest=? AND expires>?',(digest(code),int(time.time()))).fetchone()
        if not r:return None
        d=dict(r);d['position']=c.execute("SELECT count(*) FROM jobs WHERE state='queued' AND expires>? AND (created<? OR (created=? AND rowid<=(SELECT rowid FROM jobs WHERE ref=?)))",(int(time.time()),r['created'],r['created'],r['ref'])).fetchone()[0] if r['state']=='queued' else 0;return d

# LD-V37D-PUBLIC: public mode deliberately separate from invite mode.
import struct
PUBLIC_FOLDER='laifudreams-local-v2'
HEART='ld-cleanup-heartbeat.png'
# LD-V37F-CARTOON: fixed public prompts; extra engines opt-in after local proof.
PUBLIC_STYLES={'Cute Cartoon':'animagine','Watercolor Cartoon':'juggernaut','Storybook Cartoon':'flux'}
# LD-V37H-ANIME-PROMPTS: full-image transformation wording for every public engine.
CARTOON_PROMPTS = {'animagine': 'bold anime cartoon style, kawaii pet illustration, clean confident line art, rounded expressive features, crisp color shapes, vibrant balanced pastel palette, playful illustrated background, simplified heart and paw-print accents', 'juggernaut': 'watercolor style, traditional watercolor painting, cute anime pet illustration, transparent pigment washes, softly bleeding edges, visible cold-pressed paper grain, subtle wet-on-wet blooms, layered pale color, painted pet and fully painted background, gentle expressive eyes', 'flux': "storybook illustration style, whimsical children's picture-book illustration of the pet and the whole scene, soft painted shapes, warm hand-painted shading, delicate pencil-like edges, gentle pastel lighting, rounded expressive features, small stars and hearts"}
CARTOON_IDENTITY = 'Keep the same recognizable pet, distinctive coat colors and markings, face and ear shape. One pet, natural anatomy, charming stylized expression, fully illustrated. No text or logo.'

def enabled_styles(root):
    result={'Cute Cartoon':'animagine'}
    for style,engine in PUBLIC_STYLES.items():
        if engine=='animagine':continue
        try:
            flag=root/('style-'+engine+'.enabled');a.private(flag)
            if flag.read_text().strip()=='v37f':result[style]=engine
        except (OSError,ValueError):pass
    return result

def public_input_node(g):
    nodes=[n for n in g.values() if n['class_type']=='LoadImage']
    b.check(len(nodes)==1,'Unexpected source image graph');return nodes[0]

def public_mode(root):return (root/'public-mode').is_file()
def public_enabled(root):return public_mode(root) and (root/'public-open').is_file()
def health(root):
    p=root/'m2-health'
    try:
        a.private(p);t=int(p.read_text());return 0<=time.time()-t<=180
    except (OSError,ValueError,RuntimeError):return False

def remote_health(api):
    from urllib.parse import urlencode
    for typ in ('input','temp'):
        raw=api.request('/view?'+urlencode({'filename':HEART,'subfolder':PUBLIC_FOLDER,'type':typ}),binary=True)
        if not raw.startswith(b'\x89PNG\r\n\x1a\n') or len(raw)>4096:return False
        pos=8;stamp=None
        while pos+12<=len(raw):
            n=struct.unpack('>I',raw[pos:pos+4])[0];kind=raw[pos+4:pos+8];d=raw[pos+8:pos+8+n];pos+=12+n
            if kind==b'tEXt' and d.startswith(b'ld_cleanup\0'):
                try:stamp=int(d.split(b'\0',1)[1])
                except ValueError:return False
        if stamp is None or not -15<=time.time()-stamp<=150:return False
    return True

def refresh_health(root,api):
    p=root/'m2-health'
    try:ok=remote_health(api)
    except Exception:ok=False
    if not ok:p.unlink(missing_ok=True);return False
    import tempfile
    fd,tmp=tempfile.mkstemp(dir=root,prefix='.health-')
    try:
        with os.fdopen(fd,'w') as f:f.write(str(int(time.time())))
        os.replace(tmp,p)
    finally:Path(tmp).unlink(missing_ok=True)
    return True

class PublicComfy(b.Comfy):
    def upload(self,raw,name):
        boundary='ld'+secrets.token_hex(16)
        body=(f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\nContent-Type: image/jpeg\r\n\r\n'.encode()+raw+f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="type"\r\n\r\ninput\r\n--{boundary}\r\nContent-Disposition: form-data; name="subfolder"\r\n\r\n{PUBLIC_FOLDER}\r\n--{boundary}--\r\n'.encode())
        r=self.request('/upload/image',body,'multipart/form-data; boundary='+boundary)
        b.check(r.get('name')==name and r.get('subfolder')==PUBLIC_FOLDER and r.get('type')=='input','Unexpected public upload descriptor')
        return PUBLIC_FOLDER+'/'+name

def public_graph(w,h,name,engine='animagine'):
    b.check(engine in CARTOON_PROMPTS,'Unsupported public engine')
    g,out=b.graph(engine,'Cute Cartoon','laifudreams-pilot/'+name,w,h,secrets.randbelow(2**63))
    public_input_node(g)['inputs']['image']=PUBLIC_FOLDER+'/'+name
    g[out]={'class_type':'LDLocalPreviewV1','inputs':{'images':g[out]['inputs']['images'],'job_id':name[:-4]}}
    positive=CARTOON_PROMPTS[engine]+' '+CARTOON_IDENTITY
    if engine=='flux':
        # FLUX klein uses reference conditioning and CFG 1; positive instruction, no unsupported denoise control.
        g['7']['inputs']['text']=positive
    else:
        g['3']['inputs']['text']=positive+(' masterpiece, best quality, very aesthetic' if engine=='animagine' else '')
        g['4']['inputs']['text']+=', photorealistic, photography, realistic render, human, person, nudity, sexual content, gore, violence'
    return g,out

# LD-V37I-PHONE-PREVIEW: fixed portrait composition for new public previews only.
PHONE_SIZE=(448,960)
PHONE_PROMPT = ' Portrait phone wallpaper, edge-to-edge illustrated background, leave attractive uncluttered space near the top for a lock-screen clock, center the pet below the top area, keep the pet fully inside the frame. Paint one continuous full-bleed portrait scene from edge to edge. Continue the illustrated setting naturally behind and around the pet.'

def phone_prep(raw):
    from PIL import ImageDraw, ImageFilter

    b.check(0 < len(raw) <= a.MAX_STORED, 'Invalid stored photo.')
    with Image.open(io.BytesIO(raw)) as im:
        b.check(im.format == 'JPEG' and im.width * im.height <= 1280 * 1280,
                'Invalid optimized photo.')
        photo = im.convert('RGB')

    width, height = PHONE_SIZE
    # Keep the subject inside the final centered 9:16 crop.
    crop_height = round(width * 16 / 9)
    crop_top = (height - crop_height) // 2
    scale = min(width * .94 / photo.width, crop_height * .88 / photo.height)
    subject = photo.resize((max(1, round(photo.width * scale)),
                            max(1, round(photo.height * scale))), Image.Resampling.LANCZOS)
    x = (width - subject.width) // 2
    y = crop_top + round((crop_height - subject.height) * .60)

    # Extend the scene with colors from the source and soften the transition.
    canvas = ImageOps.fit(photo, PHONE_SIZE, method=Image.Resampling.LANCZOS)
    canvas = canvas.filter(ImageFilter.GaussianBlur(radius=32))
    mask = Image.new('L', subject.size)
    inset = min(16, min(subject.size) // 8)
    ImageDraw.Draw(mask).rectangle((inset, inset, subject.width - 1 - inset,
                                   subject.height - 1 - inset), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(radius=inset / 2))
    canvas.paste(subject, (x, y), mask)

    out = io.BytesIO()
    canvas.save(out, 'JPEG', quality=92)
    return out.getvalue()

def phone_graph(name,engine):
    # Reuse verified graph and sampling settings. SDXL VAEEncode follows source size.
    # The older bridge's 640px guard is retained for its own pilot use.
    g,out=public_graph(PHONE_SIZE[0],640,name,engine)
    if engine=='flux':
        for key in ('15','16'):
            g[key]['inputs'].update(width=PHONE_SIZE[0],height=PHONE_SIZE[1])
    pos='7' if engine=='flux' else '3'
    g[pos]['inputs']['text']+=PHONE_PROMPT
    return g,out

def phone_watermark(raw):
    from PIL import ImageDraw, ImageFont

    b.check(0 < len(raw) <= b.MAX_BYTES, 'Invalid generated image size.')
    with warnings.catch_warnings():
        warnings.simplefilter('error', Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(raw)) as im:
            b.check(im.format in ('PNG', 'JPEG', 'WEBP') and
                    getattr(im, 'n_frames', 1) == 1 and im.size == PHONE_SIZE,
                    'Unexpected phone output dimensions.')
            # Keep the existing generation contract and export a full-bleed 9:16 image.
            canvas = ImageOps.fit(im.convert('RGB'), (432, 768), method=Image.Resampling.LANCZOS)

    overlay = Image.new('RGBA', canvas.size)
    draw = ImageDraw.Draw(overlay)
    try:
        font = ImageFont.load_default(size=17)
    except TypeError:
        font = ImageFont.load_default()
    text = 'LaifuDreams | PREVIEW'
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    width, height = right - left, bottom - top
    x = (canvas.width - width) // 2
    y = canvas.height - height - 22
    draw.rounded_rectangle((x - 11, y - 6, x + width + 11, y + height + 6),
                           radius=11, fill=(75, 45, 69, 224))
    draw.text((x - left, y - top), text, fill='white', font=font)
    out = io.BytesIO()
    Image.alpha_composite(canvas.convert('RGBA'), overlay).convert('RGB').save(out, 'PNG')
    return out.getvalue()

def run_public(api,g,out,root,raw,name,engine="animagine",phone=False):
    from urllib.parse import urlencode
    import uuid
    b.check(remote_health(api) and b.queue_idle(api),'Cleanup offline or shared queue busy')
    hold=root/'pending.json';b.check(not hold.exists() and not hold.is_symlink(),'Uncertain job hold')
    b.check(api.upload(raw,name)==public_input_node(g)['inputs']['image'],'Upload binding failed')
    b.check(b.queue_idle(api),'Shared queue became busy')
    # Create the durable hold before the first potentially accepted submission.
    b.atomic_new(hold,json.dumps({'engine':engine,'input':name,'created':int(time.time())}).encode())
    r=api.post('/prompt',{'prompt':g,'client_id':str(uuid.uuid4())});pid=r.get('prompt_id')
    b.check(isinstance(pid,str) and re.fullmatch(r'[a-fA-F0-9-]{36}',pid) and not r.get('node_errors'),'Uncertain submission')
    end=time.monotonic()+900
    while time.monotonic()<end:
        e=api.get('/history/'+pid).get(pid)
        if e is not None:
            s=e.get('status',{});b.check(s.get('status_str') not in ('error','failed') and s.get('completed') is not False,'Generation failed')
            if s.get('completed') is True and s.get('status_str')=='success':
                imgs=e.get('outputs',{}).get(out,{}).get('images',[]);b.check(len(imgs)==1,'Unexpected output count');d=imgs[0];fn=d.get('filename','')
                b.check(d.get('type')=='temp' and d.get('subfolder')==PUBLIC_FOLDER and re.fullmatch(re.escape(name[:-4])+r'_[0-9]{5,}_\.png',fn),'Unexpected public output')
                image=(phone_watermark if phone else b.watermark)(api.request('/view?'+urlencode({'filename':fn,'subfolder':PUBLIC_FOLDER,'type':'temp'}),binary=True));hold.unlink();return image
        time.sleep(3)
    raise b.Stop('Uncertain completion; no retry')

# LD-V37G-SMART-QUEUE: a live worker may hold a submission marker; an orphan may not.
import threading, stat, statistics
QUEUE_LIMIT=10
DAILY_LIMIT=100
ACTIVE='active-queue-job-v37g.json'
OBSERVATION='queue-observation-v37g.json'
DEFAULT_SECONDS={'animagine':180,'juggernaut':240,'flux':300}

def private_json(p):
    try:
        a.private(p)
        if p.stat().st_size>4096:return None
        x=json.loads(p.read_text());return x if isinstance(x,dict) else None
    except (OSError,ValueError,RuntimeError):return None

def atomic_json(p,obj):
    import tempfile
    fd,tmp=tempfile.mkstemp(dir=p.parent,prefix='.queue-')
    try:
        with os.fdopen(fd,'w') as f:json.dump(obj,f)
        os.replace(tmp,p)
    finally:Path(tmp).unlink(missing_ok=True)

def lock_busy(root):
    p=root/'bridge.lock'
    try:
        a.private(p);fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
        try:
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:return True
            return False
        finally:os.close(fd)
    except (OSError,ValueError):return False

def active_job(root):
    x=private_json(root/ACTIVE)
    if not x or not isinstance(x.get('pid'),int) or x['pid']<=1 or not isinstance(x.get('started'),int) or not 0<=time.time()-x['started']<=1000:return None
    if not isinstance(x.get('ref'),str) or not a.REF.fullmatch(x['ref']) or not isinstance(x.get('input'),str) or not re.fullmatch('[a-f0-9]{32}\\.jpg',x['input']) or x.get('engine') not in CARTOON_PROMPTS:return None
    try:os.kill(x['pid'],0)
    except OSError:return None
    if not lock_busy(root):return None
    with closing(db(root)) as c:
        r=c.execute("SELECT engine FROM jobs WHERE ref=? AND state='running'",(x['ref'],)).fetchone()
    return x if r and r['engine']==x['engine'] else None

def uncertain(root):
    # A matching live job is not an uncertainty. Never clear a retained marker here.
    p=root/'pending.json'
    if not (p.exists() or p.is_symlink()):return False
    hold=private_json(p);live=active_job(root)
    return not (hold and live and hold.get('engine')==live['engine'] and hold.get('input')==live['input'] and isinstance(hold.get('created'),int) and live['started']-2<=hold['created']<=live['started']+120)

def intake_healthy(root):
    return public_enabled(root) and health(root) and not uncertain(root)

def observe(root,api):
    ok=refresh_health(root,api)
    if not ok:
        (root/OBSERVATION).unlink(missing_ok=True);return False
    try:
        q=api.get('/queue');running=q['queue_running'];pending=q['queue_pending']
        if not isinstance(running,list) or not isinstance(pending,list):raise ValueError('Invalid queue')
        atomic_json(root/OBSERVATION,{'at':int(time.time()),'busy':bool(running or pending)})
    except Exception:
        (root/OBSERVATION).unlink(missing_ok=True)
    return True

def monitor_while_generating(root,stop,api=None,interval=15):
    # Separate API connection in production. Never submits, cancels or clears any job.
    monitor_api=api if api is not None else PublicComfy()
    while not stop.wait(interval):
        try:observe(root,monitor_api)
        except Exception:
            try:(root/'m2-health').unlink(missing_ok=True)
            except OSError:pass

def estimates(c,now):
    result={}
    for engine,default in DEFAULT_SECONDS.items():
        rows=c.execute("SELECT duration FROM jobs WHERE engine=? AND state='ready' AND duration BETWEEN 1 AND 950 AND expires>? ORDER BY created DESC,rowid DESC LIMIT 12",(engine,now)).fetchall()
        values=[r[0] for r in rows]
        if len(values)>=3:
            mid=statistics.median(values);result[engine]=(max(30,int(mid*.70)),max(60,int(mid*1.5)+20),True)
        else:result[engine]=(max(45,int(default*.60)),int(default*1.6)+20,False)
    return result

def range_text(low,high):
    import math
    lo=max(0,int(low//60));hi=max(lo+1,math.ceil(high/60))
    return f'{lo}–{hi} min' if lo else f'under {hi} min'

def queue_snapshot(root,job=None):
    now=int(time.time());live=active_job(root)
    available=intake_healthy(root) if public_mode(root) else bool(config(root))
    with closing(db(root)) as c:
        queued=[dict(r) for r in c.execute("SELECT ref,engine FROM jobs WHERE state='queued' AND expires>? ORDER BY created,rowid",(now,))]
        running=[dict(r) for r in c.execute("SELECT ref,engine FROM jobs WHERE state='running'")]
        try:used=c.execute('SELECT count(*) FROM public_quota WHERE created>?',(now-86400,)).fetchone()[0]
        except sqlite3.OperationalError:used=0
        est=estimates(c,now)
    active=len(running);waiting=len(queued);full=active+waiting>=QUEUE_LIMIT;quota=public_mode(root) and used>=DAILY_LIMIT
    reason='offline' if not available else 'quota' if quota else 'full' if full else 'open'
    obs=private_json(root/OBSERVATION);observed=bool(obs and isinstance(obs.get('at'),int) and 0<=now-obs['at']<=90 and isinstance(obs.get('busy'),bool))
    external=bool(observed and obs['busy'] and not active)
    elapsed=max(0,now-live['started']) if live else None
    status={'open':'Accepting new previews','full':'Queue full — check back soon','quota':'Free preview limit reached — try again later','offline':'New previews temporarily unavailable'}[reason]
    current_finish=''
    if live and health(root) and not uncertain(root):
        low,high,_=est.get(live['engine'],est['animagine'])
        if elapsed<high:current_finish=range_text(max(0,low-elapsed),max(20,high-elapsed))
    out={'current_finish_label':current_finish,'accepting':reason=='open','availability':reason,'availability_label':status,'waiting':waiting,'running':active,'queue_limit':QUEUE_LIMIT,'daily_remaining':max(0,DAILY_LIMIT-used),'elapsed_seconds':elapsed,'shared_busy':external}
    if not job:return out
    state=job['state'];out.update(state=state,label=STAGES[state],position=0,ahead=0,wait_label='',finish_label='',estimate_note='',progress_percent=0 if state=='queued' else 100 if state=='ready' else None)
    if state not in ('queued','running'):return out
    if state=='queued':
        index=next((i for i,r in enumerate(queued) if r['ref']==job['ref']),None)
        if index is None:return out
        out.update(position=index+1,ahead=index+active)
        preceding=queued[:index]
    else:preceding=[]
    if not health(root) or uncertain(root) or external or (active and live is None) or (not active and not observed):
        out['estimate_note']='Timing is temporarily uncertain; your request remains private. Do not submit it again.';return out
    lo,hi=0,20
    if active and live:
        rlo,rhi,_=est.get(live['engine'],est['animagine'])
        if elapsed>=rhi:
            out['estimate_note']='The current preview is taking longer than expected. Timing will update when it finishes.';return out
        lo=max(0,rlo-elapsed);hi=max(20,rhi-elapsed)
    if state=='queued':
        for q in preceding:
            x,y,_=est.get(q['engine'],est['animagine']);lo+=x;hi+=y
        out['wait_label']=range_text(lo,hi)
        x,y,learned=est.get(job['engine'],est['animagine']);out['finish_label']=range_text(lo+x,hi+y)
    else:
        if not live or live['ref']!=job['ref']:return out
        rlo,rhi,learned=est.get(job['engine'],est['animagine']);out['finish_label']=range_text(lo,hi)
        # Time-based estimate only, not sampler telemetry. Never show 100 until saved.
        out['progress_percent']=min(95,max(1,int(100*elapsed/max(1,(rlo+rhi)/2))))
    out['estimate_note']='Approximate range based on recent completed previews when available; shared engine workload and startup time can change it.'
    return out

def public_submit(root,raw,style,sid):
    if style not in enabled_styles(root):raise ValueError('Choose an available style.')
    if not intake_healthy(root):raise ValueError('Preview generation is temporarily unavailable. Please try later.')
    p=root/'upload-lock';p.mkdir(mode=0o700,exist_ok=True);a.private(p,True)
    try:
        with b.lock(p):
            if not intake_healthy(root):raise ValueError('Preview generation is temporarily unavailable. Please try later.')
            now=int(time.time());code=secrets.token_urlsafe(32);visitor=digest(sid)
            with closing(db(root)) as c,c:
                c.execute('BEGIN IMMEDIATE')
                c.execute('CREATE TABLE IF NOT EXISTS public_quota (visitor TEXT, created INTEGER)')
                c.execute('DELETE FROM public_quota WHERE created<=?',(now-86400,))
                if c.execute('SELECT count(*) FROM public_quota').fetchone()[0]>=DAILY_LIMIT:raise ValueError('All free previews for today have been claimed. Try again later.')
                if c.execute('SELECT count(*) FROM public_quota WHERE visitor=?',(visitor,)).fetchone()[0]>=2:raise ValueError('Two free previews per browser per 24 hours. Try again later.')
                if c.execute("SELECT count(*) FROM jobs WHERE state='running' OR (state='queued' AND expires>?)",(now,)).fetchone()[0]>=QUEUE_LIMIT:raise ValueError('The queue is full. Try later.')
                c.execute('DELETE FROM jobs WHERE expires<=? AND state!=\'running\'',(now,))
                if c.execute('SELECT count(*) FROM jobs').fetchone()[0]>=700:raise ValueError('Preview storage is full. Try later.')
                jpeg=clean_photo(raw)
                c.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?)',(secrets.token_hex(16),digest(code),now,now+TTL,style,PUBLIC_STYLES[style],'queued',jpeg,None,None))
                c.execute('INSERT INTO public_quota VALUES(?,?)',(visitor,now))
            return code
    except b.Stop:raise ValueError('Another photo is being prepared. Please try again shortly.') from None

def limits(root=ROOT):
    from flask import request,abort,session
    if request.endpoint=='preview_beta.page' and request.method=='POST':
        if request.mimetype not in ('multipart/form-data','application/x-www-form-urlencoded'):abort(400)
        multipart=request.mimetype=='multipart/form-data'
        # A signed beta session is required before parsing a large body.
        if multipart:
            if public_mode(root):
                if not session.get('ld_public_sid') or not intake_healthy(root):abort(403)
            elif not session.get('ld_beta_access'):abort(403)
        cap=MAX_BODY if multipart else 8192
        request.max_content_length=cap
        request.max_form_memory_size=1024*1024 if multipart else 8192
        request.max_form_parts=8
        if request.content_length is None or request.content_length>cap:abort(413)

def register(app,admin_required,root=ROOT):
    from flask import Blueprint,request,session,render_template,Response,abort,redirect,url_for,jsonify
    bp=Blueprint('preview_beta',__name__)
    def unlocked():
        if public_mode(root):return True
        k=config(root);return bool(k and hmac.compare_digest(session.get('ld_beta_access',''),k))
    def current():return lookup(root,session.get('ld_beta_code','')) if unlocked() else None
    def render(message=None,job=None):
        pub=public_mode(root)
        q=queue_snapshot(root,job) if unlocked() else {}
        return render_template('preview_beta_v37c.html',enabled=pub or bool(config(root)),unlocked=unlocked(),job=job,code=session.get('ld_beta_code') if job else None,states=STAGES,styles=enabled_styles(root) if pub else STYLES,message=message,public=pub,queue=q,accepting=q.get('accepting',False) if pub else unlocked())
    @bp.after_request
    def headers(r):
        r.headers.update({'Cache-Control':'private, no-store, max-age=0','Referrer-Policy':'no-referrer','X-Robots-Tag':'noindex, nofollow','X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY','Content-Security-Policy':"default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'"});return r
    @bp.errorhandler(413)
    def upload_too_large(error):
        # No request body, filename, access code, or recovery code in logs.
        app.logger.warning('Preview beta rejected request: HTTP 413; body_bytes=%s',request.content_length)
        return render('Upload request rejected (HTTP 413). Maximum photo size is 25 MiB. If a smaller photo fails, contact LaifuDreams.'),413
    @bp.route('/preview-studio/beta',methods=['GET','POST'])
    def page():
        message=None
        if public_mode(root) and not session.get('ld_public_sid'):session['ld_public_sid']=secrets.token_urlsafe(24)
        if request.method=='POST':
            action=request.form.get('action')
            if action=='unlock':
                k=config(root);given=request.form.get('access','')
                if k and len(given)<=128 and hmac.compare_digest(digest(given),k):session['ld_beta_access']=k;return redirect(url_for('preview_beta.page'),303)
                message='Invalid beta access code.'
            elif not unlocked():abort(403)
            elif action=='submit':
                try:
                    if request.form.get('permission')!='yes':raise ValueError('Confirm permission and private processing terms.')
                    f=request.files.get('photo')
                    if not f:raise ValueError('Choose a photo.')
                    if public_mode(root):
                        session['ld_beta_code']=public_submit(root,f.stream.read(MAX_UPLOAD+1),request.form.get('style',''),session['ld_public_sid'])
                    else:session['ld_beta_code']=submit(root,f.stream.read(MAX_UPLOAD+1),request.form.get('style',''))
                    return redirect(url_for('preview_beta.page'),303)
                except ValueError as e:message=str(e)
            elif action=='restore':
                code=request.form.get('code','')
                if lookup(root,code):session['ld_beta_code']=code;return redirect(url_for('preview_beta.page'),303)
                message='Invalid or expired preview code.'
            elif action=='delete' and public_mode(root):
                j=current()
                if j:
                    with closing(db(root)) as c,c:
                        deleted=c.execute("DELETE FROM jobs WHERE ref=? AND state!='running'",(j['ref'],)).rowcount
                    if not deleted:message='Your preview is currently processing. Delete it when processing finishes.'
                    else:
                        session.pop('ld_beta_code',None);return redirect(url_for('preview_beta.page'),303)
            elif action=='reset':session.pop('ld_beta_code',None);return redirect(url_for('preview_beta.page'),303)
            else:abort(400)
        job=current();return render(message,job)
    @bp.get('/preview-studio/beta/status')
    def status():
        j=current()
        if not j:abort(404)
        return jsonify(queue_snapshot(root,j))
    @bp.get('/preview-studio/beta/queue')
    def queue_status():
        if not unlocked():abort(403)
        return jsonify(queue_snapshot(root))
    @bp.get('/preview-studio/beta/result')
    def result():
        j=current()
        if not j or j['state']!='ready' or not j['result']:abort(404)
        return Response(j['result'],mimetype='image/png')
    @bp.get('/admin/preview-studio/beta')
    @admin_required
    def admin():
        with closing(db(root)) as c:rows=[dict(r) for r in c.execute('SELECT ref,created,style,engine,state,duration,result IS NOT NULL AS has_result FROM jobs WHERE expires>? ORDER BY created DESC',(int(time.time()),))]
        return render_template('admin_preview_beta_v37c.html',rows=rows,states=STAGES,queue=queue_snapshot(root))
    @bp.get('/admin/preview-studio/beta/<ref>/<kind>')
    @admin_required
    def media(ref,kind):
        if not a.REF.fullmatch(ref) or kind not in ('photo','result'):abort(404)
        with closing(db(root)) as c:r=c.execute('SELECT photo,result FROM jobs WHERE ref=? AND expires>?',(ref,int(time.time()))).fetchone()
        if not r or not r[kind]:abort(404)
        return Response(r[kind],mimetype='image/jpeg' if kind=='photo' else 'image/png')
    app.register_blueprint(bp)

def invited_tick(root=ROOT,api=None):
    folder(root)
    with b.lock(root):
        with closing(db(root)) as c,c:
            c.execute("UPDATE jobs SET state='failed' WHERE state='running'") # prior interrupted worker, no automatic retry
            c.execute('DELETE FROM jobs WHERE expires<=?',(int(time.time()),))
            if not config(root):return
            j=c.execute("SELECT * FROM jobs WHERE state='queued' ORDER BY created,ref LIMIT 1").fetchone()
        if not j or (root/'pending.json').exists():return
        work=b.working_dir(root.parent)
        with b.lock(work):
            if (work/'pending.json').exists():return
            api=api or b.Comfy()
            try:
                if not b.queue_idle(api):return
                free=api.get('/system_stats')['system']['ram_free']
                if free<3*2**30:return
                raw,w,h=b.prep(j['photo']);name=secrets.token_hex(16)+'.jpg';style='Dreamy Watercolor' if j['style']=='Creative Watercolor' else j['style'];g,out=b.graph(j['engine'],style,'laifudreams-pilot/'+name,w,h,secrets.randbelow(2**63));b.validate(api,g)
            except (b.Stop,OSError,ValueError,KeyError):return
            with closing(db(root)) as c,c:
                if c.execute("UPDATE jobs SET state='running' WHERE ref=? AND state='queued' AND expires>?",(j['ref'],int(time.time()))).rowcount!=1:return
            start=time.monotonic();target=None
            try:
                target=b.run_one(api,g,out,root,j['engine'],raw,name);result=target.read_bytes()
                with closing(db(root)) as c,c:c.execute("UPDATE jobs SET state='ready',result=?,duration=? WHERE ref=? AND expires>?",(result,int(time.monotonic()-start),j['ref'],int(time.time())))
            except Exception:
                with closing(db(root)) as c,c:c.execute("UPDATE jobs SET state='failed' WHERE ref=?",(j['ref'],))
                print('Beta job stopped; uncertain submission hold retained if present.',flush=True)
            finally:
                if target:target.unlink(missing_ok=True)
def tick(root=ROOT,api=None):
    if not public_mode(root):return invited_tick(root,api)
    folder(root)
    with b.lock(root):
        with closing(db(root)) as c,c:
            c.execute("UPDATE jobs SET state='failed' WHERE state='running'")
            c.execute('DELETE FROM jobs WHERE expires<=?',(int(time.time()),))
            c.execute('CREATE TABLE IF NOT EXISTS public_quota (visitor TEXT, created INTEGER)')
            c.execute('DELETE FROM public_quota WHERE created<=?',(int(time.time())-86400,))
            j=c.execute("SELECT * FROM jobs WHERE state='queued' ORDER BY created,rowid LIMIT 1").fetchone()
        injected=api
        api=api or PublicComfy()
        # Stale marker from an interrupted worker is never treated as active.
        (root/ACTIVE).unlink(missing_ok=True)
        if not observe(root,api) or not j or (root/'pending.json').exists():return
        # A pause stops new intake, not accepted jobs. Never use an unverified public model.
        if PUBLIC_STYLES.get(j['style'])!=j['engine']:
            with closing(db(root)) as c,c:c.execute("UPDATE jobs SET state='failed' WHERE ref=?",(j['ref'],))
            return
        work=b.working_dir(root.parent)
        with b.lock(work):
            if (work/'pending.json').exists():return
            try:
                if not b.queue_idle(api) or api.get('/system_stats')['system']['ram_free']<3*2**30:return
                raw=phone_prep(j['photo']);name=secrets.token_hex(16)+'.jpg';g,out=phone_graph(name,j['engine']);b.validate(api,g)
            except (b.Stop,OSError,ValueError,KeyError):return
            with closing(db(root)) as c,c:
                if c.execute("UPDATE jobs SET state='running' WHERE ref=? AND state='queued' AND expires>?",(j['ref'],int(time.time()))).rowcount!=1:return
            start=time.monotonic();stop=threading.Event();monitor=None
            try:
                atomic_json(root/ACTIVE,{'pid':os.getpid(),'ref':j['ref'],'input':name,'engine':j['engine'],'started':int(time.time())})
                monitor=threading.Thread(target=monitor_while_generating,args=(root,stop,injected),daemon=True,name='ld-cleanup-health')
                monitor.start()
                result=run_public(api,g,out,root,raw,name,j['engine'],phone=True)
                with closing(db(root)) as c,c:c.execute("UPDATE jobs SET state='ready',result=?,duration=? WHERE ref=? AND expires>?",(result,int(time.monotonic()-start),j['ref'],int(time.time())))
            except Exception:
                with closing(db(root)) as c,c:c.execute("UPDATE jobs SET state='failed' WHERE ref=?",(j['ref'],))
                print('Public job stopped; uncertainty hold retained if present.',flush=True)
            finally:
                stop.set()
                if monitor is not None:monitor.join(timeout=80)
                (root/ACTIVE).unlink(missing_ok=True)
if __name__=='__main__':
    try:tick()
    except (b.Stop,OSError,sqlite3.Error,ValueError):print('Beta worker deferred; check private storage or connection.',flush=True)
