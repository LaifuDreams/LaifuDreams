#!/usr/bin/env python3
"""LaifuDreams V3.7B: local-only, administrator-operated ComfyUI pilot.
No public routes, cloud nodes, paid APIs, scheduling, or customer data processing.
"""
import argparse, contextlib, fcntl, hashlib, io, json, os, re, secrets, stat, sys, tempfile, time, uuid, warnings
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.parse import urlencode, quote
from urllib.error import HTTPError
from PIL import Image, ImageOps, ImageDraw, ImageFont

APP=Path.home()/'Library/Application Support/Laifudreams'
STORAGE=Path.home()/'Library/Application Support/LaifuDreams Private Preview Studio'
DEST='preview_studio_bridge_v37b.py'
A_HASH='2cb2cf54ffe5b502edeec67d384272cd1998a77c872152e0d058ac90030ce8f0'
BASE='http://127.0.0.1:18188'
MODELS={'animagine':'animagine-xl-4.0-opt.safetensors','juggernaut':'juggernautXL_ragnarokBy.safetensors'}
FLUX='flux-2-klein-4b-Q3_K_M.gguf'
CLIP='Qwen3-4B-Q4_K_M.gguf'
VAE='flux2-vae.safetensors'
STYLES={'Cute Cartoon':'adorable kawaii cartoon pet illustration, rounded shapes, soft pastel colors, expressive eyes, clean linework, polished illustration', 'Dreamy Watercolor':'delicate watercolor pet portrait, soft brushwork, warm pastel palette, watercolor paper texture, gentle lighting'}
IDENTITY='Preserve the same pet, coat color, distinctive markings, face, ear shape, expression and pose. One pet, natural anatomy, no text, no logo.'
NEG='deformed anatomy, extra legs, extra eyes, duplicate pet, distorted face, different coat markings, text, letters, logo, blurry, low quality'
MAX_BYTES=12*1024*1024
ENGINES=('animagine','juggernaut','flux')

class Stop(RuntimeError):pass

def check(ok,msg):
    if not ok:raise Stop(msg)

def secure(path,directory=False):
    s=path.lstat()
    check(s.st_uid==os.getuid() and not s.st_mode&0o077 and (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode) and s.st_nlink==1), 'Unsafe private path or permissions.')

def atomic_new(path,raw):
    fd,p=tempfile.mkstemp(prefix='.ld-bridge-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            os.fchmod(f.fileno(),0o600);f.write(raw);f.flush();os.fsync(f.fileno())
        os.link(p,path) # no overwrite
    finally:Path(p).unlink(missing_ok=True)

def plan(app,raw):
    app=app.resolve();check((app/'app.py').is_file() and 'LD-GROWTH-V3-7A' in (app/'app.py').read_text(),'V3.7A installation not found.')
    source=app/'preview_studio_v37a.py'
    check(source.is_file() and not source.is_symlink() and hashlib.sha256(source.read_bytes()).hexdigest()==A_HASH,'V3.7A source differs from verified release; stop for compatibility review.')
    dest=app/DEST
    compile(raw,DEST,'exec')
    if dest.exists() or dest.is_symlink():
        check(not dest.is_symlink() and dest.is_file() and dest.read_bytes()==raw,'Existing bridge differs; no overwrite.')
        return None
    return dest

def install(app,raw,dry=False):
    dest=plan(app,raw)
    if dest is None:print('Already installed; no changes.');return
    print('Planned:',dest.name)
    if dry:print('Dry run passed. No files, photos, network or database accessed beyond source validation.');return
    atomic_new(dest,raw);check(dest.read_bytes()==raw,'Install verification failed.')
    print('Installed and source-verified. No Flask restart needed. No job submitted.')

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

class Comfy:
    def __init__(self):self.opener=build_opener(ProxyHandler({}),NoRedirect());self.cache={}
    def request(self,path,body=None,ctype='application/json',binary=False):
        check(path.startswith('/') and not path.startswith('//'),'Invalid local route.')
        try:
            req=Request(BASE+path,data=body,headers={'Content-Type':ctype,'User-Agent':'LaifuDreams-local-pilot-v37b'},method='POST' if body is not None else 'GET')
            with self.opener.open(req,timeout=25) as r:raw=r.read(MAX_BYTES+1)
        except HTTPError as e:raise Stop(f'ComfyUI returned HTTP {e.code} for {path.split("?")[0].split("/history/")[0]}. Check the local workflow; no automatic retry.') from None
        except OSError:raise Stop('Local ComfyUI connection failed. Check the SSH tunnel. No automatic retry.') from None
        check(len(raw)<=MAX_BYTES,'Oversized ComfyUI response.')
        if binary:return raw
        try:return json.loads(raw)
        except (ValueError,UnicodeError):raise Stop('Unexpected local ComfyUI response.') from None
    def get(self,path):return self.request(path)
    def post(self,path,obj):return self.request(path,json.dumps(obj).encode())
    def node(self,cls):
        if cls not in self.cache:
            data=self.get('/object_info/'+quote(cls,safe=''));n=data.get(cls) if isinstance(data,dict) else None
            check(isinstance(n,dict) and not n.get('api_node'),'Required local node unavailable: '+cls)
            self.cache[cls]=n
        return self.cache[cls]
    def upload(self,raw,name):
        b='ld'+secrets.token_hex(16)
        body=(f'--{b}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\nContent-Type: image/jpeg\r\n\r\n'.encode()+raw+f'\r\n--{b}\r\nContent-Disposition: form-data; name="type"\r\n\r\ninput\r\n--{b}\r\nContent-Disposition: form-data; name="subfolder"\r\n\r\nlaifudreams-pilot\r\n--{b}--\r\n'.encode())
        r=self.request('/upload/image',body,'multipart/form-data; boundary='+b)
        check(isinstance(r,dict) and r.get('name')==name and r.get('subfolder')=='laifudreams-pilot' and r.get('type')=='input','Unexpected upload descriptor; job not submitted.')
        return 'laifudreams-pilot/'+name
    def image(self,desc):
        check(isinstance(desc,dict) and desc.get('type')=='temp','Unexpected output type; refusing to retrieve.')
        filename=desc.get('filename','');folder=desc.get('subfolder','')
        check(isinstance(filename,str) and re.fullmatch(r'[A-Za-z0-9_.-]+\.png',filename,re.I) and not filename.startswith('.') and isinstance(folder,str) and (not folder or all(re.fullmatch(r'[A-Za-z0-9_-]+',p) for p in folder.split('/'))),'Unexpected output filename.')
        return self.request('/view?'+urlencode({'filename':filename,'subfolder':folder,'type':'temp'}),binary=True)

def node(cls,**inputs):return {'class_type':cls,'inputs':inputs}
def L(n,i=0):return [str(n),i]

def graph(engine,style,source,w,h,seed):
    check(engine in ENGINES and style in STYLES,'Unknown engine or style.')
    check(64<=w<=640 and 64<=h<=640 and not w%32 and not h%32,'Invalid pilot dimensions.')
    check(re.fullmatch(r'laifudreams-pilot/[0-9a-f]{32}\.jpg',source),'Invalid pilot source name.')
    positive=STYLES[style]+'. '+IDENTITY
    if engine!='flux':
        if engine=='animagine':positive='masterpiece, best quality, very aesthetic, '+positive
        return {'1':node('CheckpointLoaderSimple',ckpt_name=MODELS[engine]),'2':node('LoadImage',image=source),'3':node('CLIPTextEncode',text=positive,clip=L(1,1)),'4':node('CLIPTextEncode',text=NEG,clip=L(1,1)),'5':node('VAEEncode',pixels=L(2),vae=L(1,2)),'6':node('KSampler',model=L(1),positive=L(3),negative=L(4),latent_image=L(5),seed=seed,steps=20,cfg=5.5 if engine=='animagine' else 5.0,sampler_name='euler',scheduler='normal',denoise=0.60),'7':node('VAEDecode',samples=L(6),vae=L(1,2)),'8':node('PreviewImage',images=L(7))},'8'
    # ReferenceLatent workflow adapted from prior JordanAI workflow and current M2 settings.
    # Source already sized on M1; no need for the original scale/restore nodes.
    return {'1':node('UnetLoaderGGUF',unet_name=FLUX),'2':node('CLIPLoaderGGUF',clip_name=CLIP,type='flux2'),'3':node('VAELoader',vae_name=VAE),'4':node('LoadImage',image=source),'7':node('CLIPTextEncode',text='Transform the entire image into '+positive,clip=L(2)),'8':node('CLIPTextEncode',text='',clip=L(2)),'9':node('VAEEncode',pixels=L(4),vae=L(3)),'10':node('ReferenceLatent',conditioning=L(7),latent=L(9)),'11':node('ReferenceLatent',conditioning=L(8),latent=L(9)),'12':node('CFGGuider',model=L(1),positive=L(10),negative=L(11),cfg=1.0),'13':node('RandomNoise',noise_seed=seed),'14':node('KSamplerSelect',sampler_name='euler'),'15':node('Flux2Scheduler',steps=5,width=w,height=h),'16':node('EmptyFlux2LatentImage',width=w,height=h,batch_size=1),'17':node('SamplerCustomAdvanced',noise=L(13),guider=L(12),sampler=L(14),sigmas=L(15),latent_image=L(16)),'18':node('VAEDecode',samples=L(17),vae=L(3)),'19':node('PreviewImage',images=L(18))},'19'

def validate(api,g):
    for n in g.values():
        cls=n['class_type'];meta=api.node(cls);spec=meta.get('input',{});required=spec.get('required',{});optional=spec.get('optional',{})
        check(isinstance(required,dict) and isinstance(optional,dict),'Unexpected schema for '+cls)
        check(set(required)<=set(n['inputs'])<=set(required)|set(optional),'Node input contract changed: '+cls)
        for k,v in n['inputs'].items():
            field=(required|optional)[k]
            if k=='image' and cls=='LoadImage':continue # uploaded later
            if isinstance(field,(tuple,list)) and field and isinstance(field[0],list) and not isinstance(v,list):check(v in field[0],f'Unavailable {cls}.{k}: {v}')
            if isinstance(field,(tuple,list)) and field and field[0]=='COMBO' and len(field)>1 and isinstance(field[1],dict) and isinstance(field[1].get('options'),list):
                if not isinstance(v,list):check(v in field[1]['options'],f'Unavailable {cls}.{k}: {v}')

def queue_idle(api):
    q=api.get('/queue');check(isinstance(q,dict) and isinstance(q.get('queue_running'),list) and isinstance(q.get('queue_pending'),list),'Unexpected ComfyUI queue schema.')
    return not(q['queue_running'] or q['queue_pending'])

def probe(api,engines=ENGINES):
    s=api.get('/system_stats');check(isinstance(s,dict) and isinstance(s.get('system'),dict),'ComfyUI system response invalid.')
    system=s['system'];print('PASS private ComfyUI connection; version:',system.get('comfyui_version','unknown'))
    free=system.get('ram_free');print('Available memory (GiB):',round(free/2**30,2) if isinstance(free,int) else 'unknown')
    for eng in engines:
        g,_=graph(eng,'Cute Cartoon','laifudreams-pilot/'+'a'*32+'.jpg',640,512,1);validate(api,g);print('PASS',eng,'local node and model preflight')
    print('Shared ComfyUI queue:', 'idle' if queue_idle(api) else 'busy')
    return free

def prep(raw):
    check(0<len(raw)<=3*1024*1024,'Test source too large.')
    with warnings.catch_warnings():
        warnings.simplefilter('error',Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(raw)) as im:
            check(im.format in ('JPEG','PNG','WEBP') and getattr(im,'n_frames',1)==1 and im.width*im.height<=12_000_000,'Invalid test photo.')
            im.load();im=ImageOps.exif_transpose(im).convert('RGB');im.thumbnail((640,640),Image.Resampling.LANCZOS)
            w,h=(max(64,round(v/32)*32) for v in im.size);w=min(640,w);h=min(640,h)
            im=ImageOps.pad(im,(w,h),method=Image.Resampling.LANCZOS,color=(235,229,230));out=io.BytesIO();im.save(out,'JPEG',quality=92)
    return out.getvalue(),w,h

def watermark(raw):
    check(0<len(raw)<=MAX_BYTES,'Invalid generated image size.')
    with warnings.catch_warnings():
        warnings.simplefilter('error',Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(raw)) as im:
            check(im.format in ('PNG','JPEG','WEBP') and getattr(im,'n_frames',1)==1 and im.width*im.height<=2_000_000,'Unexpected output image.')
            im.load();im=im.convert('RGB');im.thumbnail((640,640),Image.Resampling.LANCZOS)
            # Fresh RGB canvas intentionally discards source metadata.
            canvas=Image.new('RGB',im.size);canvas.paste(im);d=ImageDraw.Draw(canvas)
            try:font=ImageFont.load_default(size=max(13,min(canvas.size)//25))
            except TypeError:font=ImageFont.load_default()
            text='LaifuDreams | PREVIEW';bb=d.textbbox((0,0),text,font=font);tw=bb[2]-bb[0];th=bb[3]-bb[1];x=max(3,(canvas.width-tw)//2);y=max(3,canvas.height-th-14)
            d.rectangle((0,max(0,y-6),canvas.width,canvas.height),fill=(75,45,69));d.text((x,y),text,fill='white',font=font)
            out=io.BytesIO();canvas.save(out,'PNG');return out.getvalue()

def working_dir(root):
    secure(root,True);p=root/'bridge-tests'
    if not p.exists() and not p.is_symlink():p.mkdir(mode=0o700)
    secure(p,True);return p

@contextlib.contextmanager
def lock(p):
    f=os.open(p/'bridge.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        secure(p/'bridge.lock')
        try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise Stop('Another pilot process is running.') from None
        yield
    finally:os.close(f)

def run_one(api,g,output,work,engine,raw,upload_name,timeout=900,sleep=time.sleep):
    check(queue_idle(api),'ComfyUI is busy. Wait for WaifuDreams/JordanAI to finish before testing.')
    hold=work/'pending.json';check(not hold.exists() and not hold.is_symlink(),'Previous pilot requires manual review. Check --status; do not retry blindly.')
    # Durable marker before POSTs. It is intentionally retained if submission/completion is uncertain.
    atomic_new(hold,json.dumps({'engine':engine,'input':upload_name,'created':int(time.time())}).encode())
    expected=api.upload(raw,upload_name);check(expected==g[('4' if engine=='flux' else '2')]['inputs']['image'],'Upload binding failed.')
    check(queue_idle(api),'Shared queue became busy after upload. No generation submitted; review hold.')
    r=api.post('/prompt',{'prompt':g,'client_id':str(uuid.uuid4())});pid=r.get('prompt_id') if isinstance(r,dict) else None
    check(isinstance(pid,str) and re.fullmatch(r'[a-fA-F0-9-]{36}',pid) and not r.get('node_errors'),'ComfyUI did not accept the workflow; manual review required.')
    print('Submitted',engine,'(one local job). Waiting for output...',flush=True)
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        hist=api.get('/history/'+pid);entry=hist.get(pid) if isinstance(hist,dict) else None
        if entry is not None:
            status=entry.get('status',{});state=status.get('status_str')
            if state in ('error','failed') or status.get('completed') is False:raise Stop('ComfyUI reported failure; review the M2 console. No automatic retry.')
            if status.get('completed') is True and state=='success':
                imgs=entry.get('outputs',{}).get(output,{}).get('images',[]);check(isinstance(imgs,list) and len(imgs)==1,'Unexpected output count. Manual review required.')
                image=watermark(api.image(imgs[0]));target=work/(engine+'-'+upload_name[:-4]+'.png');atomic_new(target,image);hold.unlink();print('PASS',engine,'watermarked preview saved:',target,flush=True);return target
        sleep(3)
    raise Stop('Pilot timed out. Job may still be running. No automatic retry; inspect the M2 queue.')

def load_studio():
    app=APP.resolve();source=app/'preview_studio_v37a.py';check(source.is_file() and not source.is_symlink() and hashlib.sha256(source.read_bytes()).hexdigest()==A_HASH,'Verified V3.7A module not found.')
    sys.path.insert(0,str(app));from preview_studio_v37a import Studio
    return Studio()

def generate(engine):
    store=load_studio();rows=[r for r in store.rows() if r['has_photo'] and r['stage']!='Closed']
    check(rows,'No active pilot photo. Create a test request in /admin/preview-studio first.')
    print('Select an owner-authorized test request (no customer photos):')
    for i,row in enumerate(rows,1):print(f'{i}. {row["style"]} | {row["device"]} | {row["stage"]}')
    choice=input('Request number: ').strip();check(choice.isdigit() and 1<=int(choice)<=len(rows),'Invalid selection.')
    row=rows[int(choice)-1];style=row['style'];raw=store.photo(row['ref']);check(raw is not None,'Selected request expired or closed.')
    check(input('Confirm this is your own/authorized non-customer test photo. Type TEST: ')=='TEST','Cancelled.')
    src,w,h=prep(raw);work=working_dir(STORAGE);engines=ENGINES if engine=='compare' else ((('animagine' if style=='Cute Cartoon' else 'juggernaut'),) if engine=='auto' else (engine,))
    api=Comfy()
    with lock(work):
        check(not (work/'pending.json').exists() and not (work/'pending.json').is_symlink(),'Previous pilot requires manual review. Run --status.')
        free=probe(api,engines);check(isinstance(free,int) and free>=3*2**30,'Less than 3 GiB reported free memory, or memory unavailable. Close other work before testing.')
        seed=secrets.randbelow(2**63)
        for eng in engines:
            # Re-read the request before each generation; do not process closed/expired data.
            check(store.photo(row['ref'])==raw,'Pilot request changed or closed; stopped.')
            name=secrets.token_hex(16)+'.jpg';g,out=graph(eng,style,'laifudreams-pilot/'+name,w,h,seed);validate(api,g)
            run_one(api,g,out,work,eng,src,name)
    print('Pilot complete. No public preview published, email sent or request stage changed.')
    print('M2 retains test input and temporary output files. Only use authorized non-customer photos; cleanup is not yet automated.')

def status(clear=False):
    p=STORAGE/'bridge-tests';api=Comfy();print('Shared ComfyUI queue:', 'idle' if queue_idle(api) else 'busy')
    if not p.exists() and not p.is_symlink():print('No local pilot runs yet.');return
    secure(STORAGE,True);secure(p,True);hold=p/'pending.json'
    with lock(p):
        if hold.exists() or hold.is_symlink():
            secure(hold);print('Manual review hold present. No automatic retry.')
            if clear:
                check(queue_idle(api),'Cannot clear while ComfyUI is busy.')
                check(input('Inspect M2 queue/logs and clean pilot files first. Type CLEAR: ')=='CLEAR','Cancelled.');hold.unlink();print('Local hold cleared. No ComfyUI jobs modified.')
        else:print('No manual review hold.')
        print('Private result count:',len(list(p.glob('*.png'))))

def self_test():
    from types import SimpleNamespace
    buf=io.BytesIO();Image.new('RGB',(800,600),'pink').save(buf,'JPEG');raw,w,h=prep(buf.getvalue());check((w,h)==(640,480),'Resize test failed.')
    for e in ENGINES:
        g,o=graph(e,'Cute Cartoon','laifudreams-pilot/'+'a'*32+'.jpg',w,h,1)
        check(g[o]['class_type']=='PreviewImage' and all(n['class_type'] not in ('SaveImage','EmptyLatentImage') for n in g.values()),'Graph test failed.')
        check(('ReferenceLatent' in [n['class_type'] for n in g.values()])==(e=='flux'),'Reference conditioning test failed.')
        for n in g.values():
            for v in n['inputs'].values():
                if isinstance(v,list):check(v[0] in g,'Broken graph link.')
    print('PASS three fixed local reference workflows, model mapping, input dimensions and links')
    out=io.BytesIO();Image.new('RGB',(640,480),'purple').save(out,'PNG')
    class Fake:
        def __init__(self):self.posts=0;self.busy=False;self.pid=str(uuid.uuid4())
        def get(self,path):
            if path=='/queue':return {'queue_running':[1] if self.busy else [],'queue_pending':[]}
            if path.startswith('/history/'):return {self.pid:{'status':{'completed':True,'status_str':'success'},'outputs':{'8':{'images':[{'type':'temp','filename':'pilot.png','subfolder':''}]}}}}
            raise Stop('Unexpected fake route')
        def upload(self,raw,name):return 'laifudreams-pilot/'+name
        def post(self,path,obj):self.posts+=1;return {'prompt_id':self.pid,'node_errors':{}}
        def image(self,desc):return out.getvalue()
    with tempfile.TemporaryDirectory(prefix='ld-v37b-test-') as d:
        work=Path(d).resolve();os.chmod(work,0o700);fake=Fake();name='a'*32+'.jpg';g,o=graph('animagine','Cute Cartoon','laifudreams-pilot/'+name,w,h,1)
        with lock(work):target=run_one(fake,g,o,work,'animagine',raw,name,timeout=10,sleep=lambda x:None)
        check(target.is_file() and not (work/'pending.json').exists() and fake.posts==1,'Fake completion failed.')
        secure(target)
        with Image.open(target) as im:check(im.format=='PNG' and im.size==(640,480) and not im.info,'Watermark output metadata failed.')
        fake.busy=True
        try:run_one(fake,g,o,work,'animagine',raw,name,timeout=1);raise AssertionError('Busy queue accepted')
        except Stop:pass
        check(fake.posts==1,'Busy job submitted.')
        fake.busy=False;fake.post=lambda *a: (_ for _ in ()).throw(Stop('Simulated uncertain submission'))
        try:run_one(fake,g,o,work,'animagine',raw,name,timeout=1);raise AssertionError('Uncertain send accepted')
        except Stop:pass
        check((work/'pending.json').exists(),'Uncertain submit hold missing.')
        try:run_one(fake,g,o,work,'animagine',raw,name,timeout=1);raise AssertionError('Hold bypassed')
        except Stop:pass
        p=work/'install-test';p.mkdir();(p/'app.py').write_text('# LD-GROWTH-V3-7A\n');(p/'preview_studio_v37a.py').write_bytes(b'fixture')
        # Inject fixture hash only within test, restore immediately.
        old=globals()['A_HASH'];globals()['A_HASH']=hashlib.sha256(b'fixture').hexdigest()
        try:
            script=b'print("fixture")\n';install(p,script,True);check(not (p/DEST).exists(),'Dry run wrote file.');install(p,script);install(p,script);check((p/DEST).read_bytes()==script,'Install failed.')
            try:plan(p,b'print("other")\n');raise AssertionError('Conflict accepted')
            except Stop:pass
        finally:globals()['A_HASH']=old
    print('PASS fake upload/submit/retrieve, watermark, queue-busy guard, uncertain submission hold, private files, dry run, repeat and conflict guard. No real AI jobs or network calls.')

def main():
    p=argparse.ArgumentParser(description=__doc__);g=p.add_mutually_exclusive_group(required=True)
    for x in ('self-test','dry-run','apply','check-connection','status','clear-hold','rollback'):g.add_argument('--'+x,action='store_true')
    g.add_argument('--generate',choices=('auto','animagine','juggernaut','flux','compare'),metavar='ENGINE')
    a=p.parse_args();raw=Path(__file__).read_bytes()
    if a.self_test:self_test()
    elif a.dry_run or a.apply:install(APP,raw,a.dry_run)
    elif a.check_connection:probe(Comfy());print('Read-only preflight. No image uploaded or job submitted.')
    elif a.generate:generate(a.generate)
    elif a.status or a.clear_hold:status(a.clear_hold)
    elif a.rollback:
        dest=APP.resolve()/DEST;check(not dest.is_symlink() and dest.is_file() and dest.read_bytes()==raw,'Bridge missing or changed; rollback refused.')
        check(input('Remove only installed pilot CLI, retain test files? Type REMOVE: ')=='REMOVE','Cancelled.');dest.unlink();print('CLI removed. Existing website and test files unchanged.')
if __name__=='__main__':
    try:main()
    except (Stop,OSError,ValueError,KeyError,TypeError,AttributeError,ImportError,Image.DecompressionBombWarning,Image.DecompressionBombError) as e:sys.exit('V3.7B stopped: '+(str(e) if isinstance(e,Stop) else type(e).__name__+'; inspect local configuration. No automatic retry.'))
    except KeyboardInterrupt:sys.exit('\nPilot interrupted. Check --status and M2 queue before retrying.')
