"""Preview Studio pilot: admin-only intake, no public uploads or AI calls."""
import hashlib, io, os, re, secrets, sqlite3, stat, time, warnings
from contextlib import closing
from pathlib import Path
from PIL import Image, ImageOps
ROOT=Path.home()/'Library/Application Support/LaifuDreams Private Preview Studio'
STYLES=('Cute Cartoon','Dreamy Watercolor')
DEVICES=('Phone','Tablet','Desktop')
STAGES=('Submitted','Under review','Closed')
TTL=7*86400
MAX_IMAGE=3*1024*1024
MAX_STORED=1024*1024
MAX_PIXELS=12_000_000
CODE=re.compile(r'[A-Za-z0-9_-]{43}\Z')
REF=re.compile(r'[0-9a-f]{32}\Z')

def private(path,directory=False):
    st=path.lstat()
    if st.st_uid!=os.getuid() or st.st_mode & 0o077 or not (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)) or (not directory and st.st_nlink!=1):
        raise ValueError('Private Preview Studio storage permission check failed.')

def clean(raw):
    if not raw or len(raw)>MAX_IMAGE: raise ValueError('Choose a still image up to 3 MiB.')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error',Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as im:
                if im.format not in ('JPEG','PNG','WEBP') or getattr(im,'n_frames',1)!=1 or im.width*im.height>MAX_PIXELS or min(im.size)<32: raise ValueError('Choose a still JPG, PNG or WebP, 32 pixels minimum, at most 12 megapixels.')
                im.load(); im=ImageOps.exif_transpose(im).convert('RGB'); im.thumbnail((1280,1280),Image.Resampling.LANCZOS)
                out=io.BytesIO(); im.save(out,format='JPEG',quality=85)
        result=out.getvalue()
        if len(result)>MAX_STORED: raise ValueError('Image is too large after processing.')
        return result
    except (OSError,Image.DecompressionBombError,Image.DecompressionBombWarning,SyntaxError,OverflowError) as e:
        raise ValueError('Image could not be read safely.') from None

class Studio:
    def __init__(self,root=None): self.root=Path(root) if root is not None else ROOT
    @property
    def path(self): return self.root/'pilot.sqlite3'
    def connect(self,create=False):
        if not self.root.exists() and not self.root.is_symlink():
            if not create:return None
            self.root.mkdir(mode=0o700)
        private(self.root,True)
        if not self.path.exists() and not self.path.is_symlink():
            if not create:return None
            try: os.close(os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600))
            except FileExistsError:pass
        private(self.path)
        c=sqlite3.connect(self.path,timeout=5)
        c.row_factory=sqlite3.Row
        c.execute('PRAGMA secure_delete=ON')
        if create:
            c.execute('CREATE TABLE IF NOT EXISTS requests (ref TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, created INTEGER NOT NULL, expires INTEGER NOT NULL, stage TEXT NOT NULL, style TEXT NOT NULL, device TEXT NOT NULL, note TEXT NOT NULL, jpeg BLOB)')
            c.commit()
        return c
    def submit(self,raw,style,device,note,now=None):
        if style not in STYLES or device not in DEVICES or not isinstance(note,str) or len(note)>300: raise ValueError('Choose a listed style and device; notes must be at most 300 characters.')
        jpeg=clean(raw); now=int(time.time()) if now is None else now
        code=secrets.token_urlsafe(32); ref=secrets.token_hex(16)
        with closing(self.connect(True)) as c, c:
            c.execute('BEGIN IMMEDIATE')
            c.execute('DELETE FROM requests WHERE expires<=?',(now,))
            if c.execute('SELECT count(*) FROM requests WHERE created>?',(now-86400,)).fetchone()[0]>=5: raise ValueError('Pilot limit: five requests per rolling 24 hours.')
            if c.execute('SELECT count(*) FROM requests').fetchone()[0]>=20: raise ValueError('Pilot queue is full.')
            c.execute('INSERT INTO requests VALUES (?,?,?,?,?,?,?,?,?)',(ref,hashlib.sha256(code.encode()).hexdigest(),now,now+TTL,'Submitted',style,device,note.strip(),jpeg))
        return code
    def lookup(self,code,now=None):
        if not isinstance(code,str) or not CODE.fullmatch(code):return None
        c=self.connect()
        if c is None:return None
        with closing(c):
            r=c.execute('SELECT stage,style,device FROM requests WHERE digest=? AND expires>?',(hashlib.sha256(code.encode()).hexdigest(),int(time.time()) if now is None else now)).fetchone()
            return dict(r) if r else None
    def rows(self):
        c=self.connect()
        if c is None:return []
        with closing(c): return [dict(r) for r in c.execute('SELECT ref,created,expires,stage,style,device,note,jpeg IS NOT NULL AS has_photo FROM requests WHERE expires>? ORDER BY created DESC',(int(time.time()),))]
    def photo(self,ref):
        if not isinstance(ref,str) or not REF.fullmatch(ref):return None
        c=self.connect()
        if c is None:return None
        with closing(c):
            r=c.execute('SELECT jpeg FROM requests WHERE ref=? AND expires>? AND stage!=?',(ref,int(time.time()),'Closed')).fetchone();return r[0] if r else None
    def update(self,ref,stage):
        if not isinstance(ref,str) or not REF.fullmatch(ref) or stage not in ('Under review','Closed'):raise ValueError('Invalid pilot request or stage.')
        c=self.connect()
        if c is None:raise ValueError('Request not found.')
        with closing(c),c:
            n=c.execute("UPDATE requests SET stage=?, jpeg=CASE WHEN ?='Closed' THEN NULL ELSE jpeg END, note=CASE WHEN ?='Closed' THEN '' ELSE note END WHERE ref=? AND expires>? AND stage!='Closed'",(stage,stage,stage,ref,int(time.time()))).rowcount
            if n!=1:raise ValueError('Request unavailable or closed.')
    def purge(self,now=None):
        c=self.connect()
        if c is None:return 0
        with closing(c),c:return c.execute('DELETE FROM requests WHERE expires<=?',(int(time.time()) if now is None else now,)).rowcount

def limits():
    """Called before existing global CSRF reads multipart data."""
    from flask import request,session,abort,redirect,url_for
    if request.endpoint=='preview_studio_v37a.admin' and request.method=='POST':
        if not session.get('laifudreams_admin'):return redirect(url_for('admin_login'))
        if request.mimetype not in ('multipart/form-data','application/x-www-form-urlencoded'):abort(400)
        request.max_content_length=MAX_IMAGE+65536
        request.max_form_memory_size=256*1024
        request.max_form_parts=12
        if request.content_length is None or request.content_length>MAX_IMAGE+65536:abort(413)
    elif request.endpoint=='preview_studio_v37a.public' and request.method=='POST':
        if request.mimetype!='application/x-www-form-urlencoded':abort(400)
        request.max_content_length=8192
        request.max_form_memory_size=8192
        request.max_form_parts=4
        if request.content_length is None or request.content_length>8192:abort(413)


def register(app,admin_required,root=None):
    from flask import Blueprint,request,session,render_template,abort,Response
    import click
    store=Studio(root);bp=Blueprint('preview_studio_v37a',__name__)
    @bp.after_request
    def headers(r):
        r.headers['Cache-Control']='private, no-store, max-age=0';r.headers['Referrer-Policy']='no-referrer';r.headers['X-Robots-Tag']='noindex, nofollow';r.headers['X-Content-Type-Options']='nosniff';r.headers['X-Frame-Options']='DENY';r.headers['Content-Security-Policy']="default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; script-src 'none'; style-src 'self'; img-src 'self'";return r
    @bp.errorhandler(400)
    @bp.errorhandler(413)
    def bad(e):return Response('Request rejected. Return to Preview Studio and try again.',status=e.code,mimetype='text/plain')
    @bp.route('/preview-studio',methods=['GET','POST'])
    def public():
        result=None; message=None
        if request.method=='POST':
            try:result=store.lookup(request.form.get('preview_code',''))
            except (ValueError,sqlite3.Error,OSError):return Response('Pilot status is temporarily unavailable.',status=503,mimetype='text/plain')
            if result is None:message='That preview code is invalid or expired.'
        return render_template('preview_studio_v37a.html',result=result,message=message)
    @bp.route('/admin/preview-studio',methods=['GET','POST'])
    @admin_required
    def admin():
        message=None;code=None
        if request.method=='POST':
            action=request.form.get('action','')
            nonce=session.pop('preview_studio_nonce',None)
            if not nonce or not secrets.compare_digest(nonce,request.form.get('nonce','')):abort(400)
            try:
                if action=='submit':
                    if request.form.get('permission')!='yes':raise ValueError('Confirm you own or have permission to use the test photo.')
                    f=request.files.get('photo')
                    if f is None:raise ValueError('Choose a test photo.')
                    code=store.submit(f.stream.read(MAX_IMAGE+1),request.form.get('style',''),request.form.get('device',''),request.form.get('note',''));message='Pilot request created. Save the code privately; it is shown only once.'
                elif action=='update':store.update(request.form.get('ref',''),request.form.get('stage',''));message='Pilot request updated.'
                elif action=='purge':message=f'Expired pilot requests removed: {store.purge()}.'
                else:abort(400)
            except (ValueError,sqlite3.Error,OSError) as e:
                message=str(e) if isinstance(e,ValueError) else 'Private storage unavailable. Check local permissions and try again.'
        nonce=secrets.token_urlsafe(24);session['preview_studio_nonce']=nonce
        try:rows=store.rows()
        except (ValueError,sqlite3.Error,OSError):return Response('Private storage unavailable.',status=503,mimetype='text/plain')
        return render_template('admin_preview_studio_v37a.html',rows=rows,styles=STYLES,devices=DEVICES,nonce=nonce,message=message,code=code,now=int(time.time()))
    @bp.get('/admin/preview-studio/photo/<ref>')
    @admin_required
    def photo(ref):
        raw=store.photo(ref)
        if raw is None:abort(404)
        return Response(raw,mimetype='image/jpeg',headers={'Content-Disposition':'inline; filename="pilot-photo.jpg"'})
    @app.cli.command('preview-studio-purge')
    @click.option('--confirm',is_flag=True,help='Delete expired pilot records.')
    def purge_command(confirm):
        if not confirm:click.echo('No records removed. Use --confirm to purge expired pilot requests.');return
        click.echo(f'Expired pilot records removed: {store.purge()}.')
    app.register_blueprint(bp)
