"""Private, manually uploaded artwork previews; no public file paths or automatic email."""
import base64
import hmac
import io
import secrets
import sqlite3
import time
import warnings
from contextlib import closing
from pathlib import Path
from flask import Blueprint, abort, render_template, request, session
from PIL import Image, ImageOps, UnidentifiedImageError
from my_pet_dream_v34b import Portal, REF, CODE, sha, eligible

MAX_UPLOAD = 6 * 1024 * 1024
MAX_PIXELS = 26_000_000
MAX_SIDE = 1600
MAX_JPEG = 1_500_000
TTL = 14 * 86400
NONCE = 'ld_preview_admin_nonce'
PAGE = 'admin_pet_dream_preview_v34c2.html'
TABLE = 'artwork_previews_v34c2'


def clean_image(stream):
    raw = stream.read(MAX_UPLOAD + 1)
    if not raw or len(raw) > MAX_UPLOAD:
        raise ValueError('Choose an image of up to 6 MB.')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as im:
                if im.format not in ('JPEG', 'PNG', 'WEBP') or getattr(im, 'n_frames', 1) != 1:
                    raise ValueError('Choose a still JPG, PNG or WebP image.')
                if im.width < 1 or im.height < 1 or im.width * im.height > MAX_PIXELS:
                    raise ValueError('Image must be no larger than 26 megapixels.')
                im.load()
                im = ImageOps.exif_transpose(im)
                im.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
                rgba = im.convert('RGBA')
                rgb = Image.new('RGB', rgba.size, 'white')
                rgb.paste(rgba, mask=rgba.getchannel('A'))
                for quality in (85, 75, 65):
                    out = io.BytesIO()
                    rgb.save(out, format='JPEG', quality=quality, optimize=True)
                    if out.tell() <= MAX_JPEG:
                        return out.getvalue()
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning, OverflowError):
        raise ValueError('Image could not be read safely. Export a still JPG, PNG or WebP and try again.') from None
    raise ValueError('Could not prepare a small preview. Try a smaller image.')


def has_table(con):
    return con.execute('SELECT 1 FROM sqlite_master WHERE type=\'table\' AND name=?', (TABLE,)).fetchone() is not None


def create_table(con):
    con.execute('CREATE TABLE IF NOT EXISTS artwork_previews_v34c2 (ref TEXT PRIMARY KEY, digest TEXT NOT NULL, jpeg BLOB NOT NULL, uploaded INTEGER NOT NULL, expires INTEGER NOT NULL)')


def prune(con, now):
    # Remove expired and superseded images; caller controls the transaction.
    return con.execute('''DELETE FROM artwork_previews_v34c2 WHERE expires<=? OR NOT EXISTS
        (SELECT 1 FROM tracking t WHERE t.ref=artwork_previews_v34c2.ref AND t.digest=artwork_previews_v34c2.digest AND t.expires>?)''', (now, now)).rowcount


def store_preview(portal, ref, jpeg):
    if not REF.fullmatch(ref) or not eligible(portal.sales, ref):
        raise ValueError('No eligible verified custom order. Check Payhip.')
    if not portal.path.exists():
        raise ValueError('Issue a tracking code first.')
    if not isinstance(jpeg, bytes) or not jpeg.startswith(b'\xff\xd8\xff') or len(jpeg)>MAX_JPEG:
        raise ValueError('Invalid prepared preview.')
    now = int(time.time())
    with closing(portal.connect(True)) as con, con:
        con.execute('PRAGMA secure_delete=ON')
        con.execute('BEGIN IMMEDIATE')
        row = con.execute('SELECT digest, expires, stage FROM tracking WHERE ref=? AND expires>?', (ref,now)).fetchone()
        if not row:
            raise ValueError('No active tracking code. Issue one first.')
        if row[2] not in ('photos_received','creating','preview_sent','on_hold'):
            raise ValueError('Update the order to an appropriate artwork stage first.')
        if not eligible(portal.sales, ref):
            raise ValueError('Order is no longer eligible.')
        create_table(con)
        prune(con,now)
        con.execute('''INSERT INTO artwork_previews_v34c2 VALUES (?,?,?,?,?) ON CONFLICT(ref) DO UPDATE SET
        digest=excluded.digest,jpeg=excluded.jpeg,uploaded=excluded.uploaded,expires=excluded.expires''', (ref,row[0],jpeg,now,min(now+TTL,row[1])))
        create_reviews(con);prune_reviews(con,now)
        con.execute("INSERT INTO artwork_reviews_v34c3(ref,digest,revision,expires,fingerprint) VALUES(?,?,?,?,?) ON CONFLICT(ref) DO UPDATE SET digest=excluded.digest,revision=excluded.revision,expires=excluded.expires,fingerprint=excluded.fingerprint,decision=NULL,notes='',decided=NULL",(ref,row[0],secrets.token_hex(32),row[1],preview_fingerprint(row[0],now,jpeg)))
        con.execute("UPDATE tracking SET stage='preview_sent',updated=? WHERE ref=?", (now,ref))


def read_preview(portal, code):
    # No URL, cookie grant, or identifier is created. Revalidate the code for every response.
    if not CODE.fullmatch(code) or not portal.path.exists():
        return None
    with closing(portal.connect()) as con:
        con.execute('BEGIN')
        if not has_table(con):
            return None
        now = int(time.time())
        row = con.execute('''SELECT t.ref,p.jpeg FROM tracking t JOIN artwork_previews_v34c2 p ON p.ref=t.ref AND p.digest=t.digest
        WHERE t.digest=? AND t.stage='preview_sent' AND t.expires>? AND p.expires>? AND length(p.jpeg)<=?''', (sha(code),now,now,MAX_JPEG)).fetchone()
    if not row or not eligible(portal.sales,row[0]):
        return None
    return base64.b64encode(row[1]).decode('ascii')


def remove_preview(portal, ref):
    if not REF.fullmatch(ref):
        raise ValueError('Invalid order reference.')
    if not portal.path.exists():
        return False
    with closing(portal.connect(True)) as con, con:
        con.execute('PRAGMA secure_delete=ON')
        if not has_table(con): return False
        return bool(con.execute('DELETE FROM artwork_previews_v34c2 WHERE ref=?',(ref,)).rowcount)


def purge_previews(portal):
    if not portal.path.exists(): return 0
    with closing(portal.connect(True)) as con, con:
        con.execute('PRAGMA secure_delete=ON')
        con.execute('BEGIN IMMEDIATE')
        count = prune_reviews(con,int(time.time()))
        if review_table(con):
            for (ref,) in con.execute('SELECT ref FROM artwork_reviews_v34c3').fetchall():
                if not eligible(portal.sales,ref):
                    count += con.execute('DELETE FROM artwork_reviews_v34c3 WHERE ref=?',(ref,)).rowcount
        if not has_table(con): return count
        count += prune(con,int(time.time()))
        for (ref,) in con.execute('SELECT ref FROM artwork_previews_v34c2').fetchall():
            if not eligible(portal.sales,ref):
                count += con.execute('DELETE FROM artwork_previews_v34c2 WHERE ref=?',(ref,)).rowcount
        return count


def records(portal):
    if not portal.path.exists(): return []
    with closing(portal.connect()) as con:
        if not has_table(con): return []
        now=int(time.time())
        rows=con.execute('''SELECT p.ref,p.uploaded,p.expires,CASE WHEN t.digest=p.digest AND t.expires>? AND t.stage='preview_sent' AND p.expires>? THEN 1 ELSE 0 END
            FROM artwork_previews_v34c2 p LEFT JOIN tracking t ON t.ref=p.ref ORDER BY p.uploaded DESC LIMIT 100''',(now,now)).fetchall()
    return [dict(ref=r[0],expiry=time.strftime('%Y-%m-%d %H:%M UTC',time.gmtime(r[2])),active=bool(r[3]) and bool(eligible(portal.sales,r[0]))) for r in rows]


def register(app, sales_path, admin_required):
    portal=Portal(sales_path,Path(app.root_path).parent/'LaifuDreams Private Portal')
    bp=Blueprint('my_pet_dream_preview_v34c2',__name__)
    @bp.after_request
    def headers(response):
        response.headers['Cache-Control']='private, no-store, max-age=0'
        response.headers['Referrer-Policy']='no-referrer'
        response.headers['X-Robots-Tag']='noindex, nofollow'
        response.headers['X-Frame-Options']='DENY'
        return response
    def page(message='',status=200):
        nonce=secrets.token_urlsafe(32)
        session[NONCE]=nonce
        try: rows=records(portal); reviews=review_records(portal); deliveries=delivery_records(portal)
        except (OSError,sqlite3.Error,ValueError,OverflowError):
            rows=None; reviews=None; deliveries=None; message=message or 'Preview storage unavailable.'; status=503
        return render_template(PAGE,rows=rows,reviews=reviews,deliveries=deliveries,nonce=nonce,message=message),status
    @bp.route('/admin/custom-orders/previews',methods=['GET','POST'])
    @admin_required
    def manage():
        if not session.get('laifudreams_admin'): abort(403)
        if request.method=='GET': return page()
        expected=session.get('csrf_token',''); supplied=request.form.get('csrf_token','')
        if not isinstance(expected,str) or not expected or not supplied or not hmac.compare_digest(expected.encode(),supplied.encode()):
            return page('Reload this page and try again.',400)
        expected_nonce=session.pop(NONCE,''); supplied_nonce=request.form.get('action_nonce','')
        if not isinstance(expected_nonce,str) or not expected_nonce or not supplied_nonce or not hmac.compare_digest(expected_nonce.encode(),supplied_nonce.encode()):
            return page('This form is no longer current. Try again.',409)
        if request.form.get('confirm')!='yes': return page('Confirm the intended action.',400)
        action=request.form.get('action',''); ref=request.form.get('ref','').strip()
        try:
            if action=='delivery_purge':
                if not portal.path.exists():return page('No deliveries stored.')
                with closing(portal.connect(True)) as con,con:
                    con.execute('PRAGMA secure_delete=ON');con.execute('BEGIN IMMEDIATE')
                    count=prune_deliveries(con,portal,int(time.time()))
                return page(f'Removed {count} expired or invalid deliveries.')
            if action=='delivery_remove':return page('Delivery removed.' if remove_delivery(portal,ref) else 'No delivery stored.')
            if action=='delivery_upload':
                if not eligible(portal.sales,ref):return page('No eligible verified custom order.',400)
                files=request.files.getlist('delivery')
                if len(files)!=1 or len(request.files)!=1:return page('Choose one ZIP archive.',400)
                store_delivery(portal,ref,clean_delivery(files[0].stream))
                return page('Private delivery saved. Order marked delivered (available for download). Notify the customer manually; no email was sent.')
            if action=='purge':
                return page(f'Removed {purge_previews(portal)} expired, superseded or ineligible preview/review records.')
            if not REF.fullmatch(ref): return page('Check the order reference.',400)
            if action=='remove':
                return page('Preview removed. Tracking stage unchanged.' if remove_preview(portal,ref) else 'No preview stored for that order.')
            if action!='upload': return page('Unknown action.',400)
            if not eligible(portal.sales,ref): return page('No eligible verified custom order.',400)
            files=request.files.getlist('artwork')
            if len(files)!=1 or len(request.files)!=1: return page('Choose one preview image.',400)
            jpeg=clean_image(files[0].stream)
            store_preview(portal,ref,jpeg)
            return page('Private preview saved. Tracking stage updated to Preview sent. No email was sent.')
        except ValueError as exc: return page(str(exc),400)
        except (OSError,sqlite3.Error): return page('Preview storage unavailable. Try again or contact technical support.',503)
    app.register_blueprint(bp)
    import click
    @app.cli.command('purge-pet-dream-previews')
    def cleanup():
        click.echo('Removed previews: '+str(purge_previews(portal)))


# V3.4C3: version-bound customer decisions, stored in the existing private database.
REVIEW_TABLE = 'artwork_reviews_v34c3'

def review_table(con):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(REVIEW_TABLE,)).fetchone() is not None

def create_reviews(con):
    con.execute('''CREATE TABLE IF NOT EXISTS artwork_reviews_v34c3 (
        ref TEXT PRIMARY KEY,digest TEXT NOT NULL,revision TEXT NOT NULL,
        expires INTEGER NOT NULL,fingerprint TEXT NOT NULL,decision TEXT,notes TEXT NOT NULL DEFAULT '',decided INTEGER)''')

def prune_reviews(con, now):
    if not review_table(con): return 0
    return con.execute('''DELETE FROM artwork_reviews_v34c3 WHERE expires<=? OR NOT EXISTS
        (SELECT 1 FROM tracking t WHERE t.ref=artwork_reviews_v34c3.ref AND t.digest=artwork_reviews_v34c3.digest AND t.expires>?)''',(now,now)).rowcount

def preview_fingerprint(digest,uploaded,jpeg):
    import hashlib
    return hashlib.sha256(digest.encode()+str(uploaded).encode()+jpeg).hexdigest()

def current_preview(con,digest,now):
    if not has_table(con): return None
    row=con.execute('''SELECT t.ref,p.jpeg,p.uploaded,p.expires,t.expires FROM tracking t
        JOIN artwork_previews_v34c2 p ON p.ref=t.ref AND p.digest=t.digest
        WHERE t.digest=? AND t.stage='preview_sent' AND t.expires>? AND p.expires>? AND length(p.jpeg)<=?''',(digest,now,now,MAX_JPEG)).fetchone()
    if not row: return None
    # Legacy C2 previews have no revision row. Bind them to their exact stored bytes.
    fingerprint=preview_fingerprint(digest,row[2],row[1])
    revision=fingerprint
    decision=None
    if review_table(con):
        prior=con.execute('SELECT revision,decision FROM artwork_reviews_v34c3 WHERE ref=? AND digest=? AND expires>? AND fingerprint=?',(row[0],digest,now,fingerprint)).fetchone()
        if prior: revision,decision=prior
    return row,revision,decision

def review_view(portal,code):
    if not CODE.fullmatch(code) or not portal.path.exists(): return {}
    digest=sha(code);now=int(time.time())
    with closing(portal.connect()) as con:
        con.execute('BEGIN')
        preview=current_preview(con,digest,now)
        prior=con.execute('''SELECT r.ref,r.decision FROM artwork_reviews_v34c3 r JOIN tracking t ON t.ref=r.ref AND t.digest=r.digest WHERE r.digest=? AND r.expires>? AND t.expires>?''',(digest,now,now)).fetchone() if review_table(con) else None
    if preview and eligible(portal.sales,preview[0][0]):
        row,revision,decision=preview
        return dict(preview=base64.b64encode(row[1]).decode('ascii'),review_revision=revision if not decision else None,review_decision=decision)
    if prior and eligible(portal.sales,prior[0]): return dict(review_decision=prior[1])
    return {}

def submit_review(portal,code,revision,decision,notes):
    import re
    if not CODE.fullmatch(code) or not re.fullmatch(r'[a-f0-9]{64}',revision) or decision not in ('approve','revision'):
        raise ValueError('This review is no longer available. Reopen your order with your tracking code.')
    notes=notes.strip()
    if decision=='approve': notes=''
    elif not notes or len(notes)>600 or any(ord(c)<32 and c not in '\n\t\r' for c in notes):
        raise ValueError('Describe your requested changes in 1–600 characters.')
    if not portal.path.exists(): raise ValueError('This review is no longer available.')
    now=int(time.time());digest=sha(code)
    with closing(portal.connect(True)) as con,con:
        con.execute('PRAGMA secure_delete=ON');con.execute('BEGIN IMMEDIATE')
        current=current_preview(con,digest,now)
        if not current or current[2] or not hmac.compare_digest(current[1],revision) or not eligible(portal.sales,current[0][0]):
            raise ValueError('This review is no longer available. Reopen your order with your tracking code.')
        row=current[0];ref=row[0]
        create_reviews(con);prune_reviews(con,now)
        con.execute('''INSERT INTO artwork_reviews_v34c3(ref,digest,revision,expires,fingerprint,decision,notes,decided)
          VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(ref) DO UPDATE SET digest=excluded.digest,revision=excluded.revision,expires=excluded.expires,fingerprint=excluded.fingerprint,decision=excluded.decision,notes=excluded.notes,decided=excluded.decided''',(ref,digest,revision,row[4],preview_fingerprint(digest,row[2],row[1]),decision,notes,now))
        con.execute('UPDATE tracking SET stage=?,updated=? WHERE ref=? AND digest=?',('approved' if decision=='approve' else 'creating',now,ref,digest))
    return 'Artwork approved. Thank you!' if decision=='approve' else 'Your revision request was received. We will review your requested changes.'

def review_records(portal):
    if not portal.path.exists():return []
    now=int(time.time())
    with closing(portal.connect()) as con:
        if not review_table(con):return []
        rows=con.execute('''SELECT r.ref,r.decision,r.notes,r.decided FROM artwork_reviews_v34c3 r JOIN tracking t ON t.ref=r.ref AND t.digest=r.digest WHERE r.expires>? AND t.expires>? AND r.decision IS NOT NULL ORDER BY r.decided DESC LIMIT 100''',(now,now)).fetchall()
    return [dict(ref=r[0],decision='Approved' if r[1]=='approve' else 'Revision requested',notes=r[2],date=time.strftime('%Y-%m-%d %H:%M UTC',time.gmtime(r[3]))) for r in rows if eligible(portal.sales,r[0])]


# V3.4D: private delivery bound to an approved review and active tracking digest.
DELIVERY_MAX=32*1024*1024
DELIVERY_TOTAL=512*1024*1024
DELIVERY_TABLE='wallpaper_deliveries_v34d'

def delivery_table(con):
    return bool(con.execute('SELECT 1 FROM sqlite_master WHERE type=\'table\' AND name=?',(DELIVERY_TABLE,)).fetchone())

def clean_delivery(stream):
    import zipfile, re, stat
    raw=stream.read(DELIVERY_MAX+1)
    if len(raw)>DELIVERY_MAX or not raw.startswith(b'PK\x03\x04'):
        raise ValueError('Choose a wallpaper ZIP no larger than 32 MiB.')
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            infos=z.infolist();seen=set();total=0
            if not 1<=len(infos)<=20:raise ValueError('ZIP must contain 1–20 wallpaper images, without folders.')
            for item in infos:
                name=item.filename
                if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _.-]{0,119}\.(jpg|jpeg|png|webp)',name,re.I) or '..' in name or name.casefold() in seen or item.is_dir() or item.flag_bits&1 or stat.S_IFMT(item.external_attr>>16) not in (0,stat.S_IFREG)):
                    raise ValueError('Use unique, simple image filenames only; no folders, links or encrypted files.')
                seen.add(name.casefold());total+=item.file_size
                if item.file_size<=0 or item.file_size>32*1024*1024 or total>64*1024*1024:raise ValueError('ZIP expands beyond the allowed size (64 MiB total).')
                with z.open(item) as src: data=src.read(item.file_size+1)
                if len(data)!=item.file_size:raise ValueError('Invalid ZIP entry.')
                with warnings.catch_warnings():
                    warnings.simplefilter('error',Image.DecompressionBombWarning)
                    with Image.open(io.BytesIO(data)) as im:
                        expected={'.jpg':'JPEG','.jpeg':'JPEG','.png':'PNG','.webp':'WEBP'}[Path(name).suffix.lower()]
                        if im.format!=expected or im.width*im.height>MAX_PIXELS or getattr(im,'n_frames',1)!=1:raise ValueError('Each file must be a still JPG, PNG or WebP within 26 megapixels.')
                        im.verify()
    except (zipfile.BadZipFile,NotImplementedError,RuntimeError,OSError,EOFError,SyntaxError,Image.DecompressionBombError,Image.DecompressionBombWarning,OverflowError):
        raise ValueError('ZIP or image validation failed. Export a new archive.') from None
    return raw

def approval(con,ref,now):
    if not review_table(con):return None
    return con.execute('''SELECT t.digest,t.expires,r.revision FROM tracking t JOIN artwork_reviews_v34c3 r ON t.ref=r.ref AND t.digest=r.digest WHERE t.ref=? AND t.stage IN ('approved','delivered') AND t.expires>? AND r.expires>? AND r.decision='approve' ''',(ref,now,now)).fetchone()

def store_delivery(portal,ref,raw):
    if not REF.fullmatch(ref) or not eligible(portal.sales,ref) or not portal.path.exists():raise ValueError('No eligible order with active tracking.')
    now=int(time.time())
    with closing(portal.connect(True)) as con,con:
        con.execute('PRAGMA secure_delete=ON');con.execute('BEGIN IMMEDIATE')
        row=approval(con,ref,now)
        if not row or not eligible(portal.sales,ref):raise ValueError('The customer must approve the current preview through My Pet Dream first.')
        con.execute('CREATE TABLE IF NOT EXISTS wallpaper_deliveries_v34d (ref TEXT PRIMARY KEY,digest TEXT NOT NULL,revision TEXT NOT NULL,archive BLOB NOT NULL,uploaded INTEGER NOT NULL,expires INTEGER NOT NULL)')
        prune_deliveries(con,portal,now)
        used=con.execute('SELECT COALESCE(SUM(length(archive)),0) FROM wallpaper_deliveries_v34d WHERE ref<>?',(ref,)).fetchone()[0]
        if used+len(raw)>DELIVERY_TOTAL:raise ValueError('Private delivery storage is full. Remove completed deliveries before uploading.')
        con.execute('INSERT INTO wallpaper_deliveries_v34d VALUES (?,?,?,?,?,?) ON CONFLICT(ref) DO UPDATE SET digest=excluded.digest,revision=excluded.revision,archive=excluded.archive,uploaded=excluded.uploaded,expires=excluded.expires',(ref,row[0],row[2],raw,now,row[1]))
        con.execute("UPDATE tracking SET stage='delivered',updated=? WHERE ref=? AND digest=?",(now,ref,row[0]))

def delivery_lookup(portal,code,download=False):
    if not CODE.fullmatch(code) or not portal.path.exists():return None
    now=int(time.time())
    with closing(portal.connect()) as con:
        con.execute('BEGIN')
        if not delivery_table(con) or not review_table(con):return None
        select='d.archive' if download else 'length(d.archive)'
        row=con.execute('''SELECT d.ref,'''+select+''',d.expires FROM wallpaper_deliveries_v34d d JOIN tracking t ON t.ref=d.ref AND t.digest=d.digest JOIN artwork_reviews_v34c3 r ON r.ref=d.ref AND r.digest=d.digest AND r.revision=d.revision WHERE d.digest=? AND t.stage='delivered' AND r.decision='approve' AND d.expires>? AND t.expires>? AND r.expires>? AND length(d.archive)<=?''',(sha(code),now,now,now,DELIVERY_MAX)).fetchone()
    if not row or not eligible(portal.sales,row[0]):return None
    return row[1] if download else dict(size=round(row[1]/1048576,2),expiry=time.strftime('%d %b %Y %H:%M UTC',time.gmtime(row[2])))

def prune_deliveries(con,portal,now):
    if not delivery_table(con):return 0
    count=0
    for ref,digest,revision,expiry in con.execute('SELECT ref,digest,revision,expires FROM wallpaper_deliveries_v34d').fetchall():
        a=approval(con,ref,now)
        if expiry<=now or not a or a[0]!=digest or a[2]!=revision or not eligible(portal.sales,ref):
            count+=con.execute('DELETE FROM wallpaper_deliveries_v34d WHERE ref=?',(ref,)).rowcount
    return count

def delivery_records(portal):
    if not portal.path.exists():return []
    now=int(time.time())
    with closing(portal.connect()) as con:
        if not delivery_table(con):return []
        rows=con.execute('SELECT ref,digest,revision,length(archive),expires FROM wallpaper_deliveries_v34d ORDER BY uploaded DESC LIMIT 100').fetchall()
        result=[]
        for ref,digest,revision,size,expiry in rows:
            a=approval(con,ref,now);stage=con.execute('SELECT stage FROM tracking WHERE ref=?',(ref,)).fetchone()
            result.append(dict(ref=ref,size=round(size/1048576,2),expiry=time.strftime('%d %b %Y %H:%M UTC',time.gmtime(expiry)),active=bool(a and a[0]==digest and a[2]==revision and expiry>now and stage and stage[0]=='delivered' and eligible(portal.sales,ref))))
        return result

def remove_delivery(portal,ref):
    if not REF.fullmatch(ref):raise ValueError('Invalid reference.')
    if not portal.path.exists():return False
    with closing(portal.connect(True)) as con,con:
        con.execute('PRAGMA secure_delete=ON');con.execute('BEGIN IMMEDIATE')
        if not delivery_table(con):return False
        removed=con.execute('DELETE FROM wallpaper_deliveries_v34d WHERE ref=?',(ref,)).rowcount
        if removed:con.execute("UPDATE tracking SET stage='approved',updated=? WHERE ref=? AND stage='delivered'",(int(time.time()),ref))
        return bool(removed)
