"""Manually issued, expiring read-only order status. No email, upload or payment changes."""
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import stat
import time
from contextlib import closing
from pathlib import Path
from datetime import datetime, timezone
import click
from flask import Blueprint, request, render_template, session

PACKAGES = {'S2nEY':'Pocket Star','Gtzko':'Solo Star','s4Ccu':'Whole Mood'}
STAGES = {
    'awaiting_photos': ('Waiting for pet photos','Follow the instructions sent after your order, or contact us for private upload assistance.'),
    'photos_received': ('Photos received','We have received your photos and will review them for your artwork.'),
    'creating': ('Creating your artwork','Your personalized artwork is in progress.'),
    'preview_sent': ('Preview sent','Check your checkout email for the preview and approval instructions.'),
    'approved': ('Artwork approved','We are preparing your final wallpaper files.'),
    'delivered': ('Wallpaper delivered','Your final files may be available below. Contact support from your checkout email if you need a resend.'),
    'on_hold': ('Order needs attention','Please contact support from your checkout email for the next step.'),
}
CODE = re.compile(r'[A-Za-z0-9_-]{43}')
REF = re.compile(r'[A-Za-z0-9_.-]{1,160}')
TTL = 30 * 86400

def sha(code): return hashlib.sha256(code.encode('ascii')).hexdigest()

def read_db(path):
    if path.is_symlink() or not path.is_file(): raise OSError('Database unavailable')
    con=sqlite3.connect(path.absolute().as_uri()+'?mode=ro', uri=True,timeout=3)
    con.execute('PRAGMA query_only=ON')
    return con

def eligible(sales, ref):
    """Require one recognized custom package, positive USD payment, paid event, no refund."""
    with closing(read_db(sales)) as con:
        con.execute('BEGIN')
        order=con.execute('SELECT currency,price_cents,paid_seen FROM payhip_orders WHERE transaction_id=?',(ref,)).fetchone()
        items=con.execute('SELECT product_key,quantity FROM payhip_order_items WHERE transaction_id=?',(ref,)).fetchall()
        events=con.execute('SELECT kind,amount_cents FROM payhip_sales_events WHERE transaction_id=?',(ref,)).fetchall()
    if not order or order[0]!='USD' or order[1]<=0 or order[2]!=1 or len(items)!=1: return None
    key,qty=items[0]
    if key not in PACKAGES or qty!=1: return None
    if any(kind=='refunded' for kind,amount in events): return None
    if not any(kind=='paid' and amount==order[1] for kind,amount in events): return None
    return PACKAGES[key]

def check_private(path, directory):
    s=path.lstat()
    if (not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode))
            or s.st_uid!=os.getuid() or s.st_mode & 0o077):
        raise OSError('Portal storage must be private and owned by the service user')

class Portal:
    def __init__(self, sales, folder): self.sales=Path(sales); self.folder=Path(folder); self.path=self.folder/'order_status.sqlite3'
    def connect(self, write=False):
        if write:
            self.folder.mkdir(mode=0o700, exist_ok=True)
            check_private(self.folder, True)
            try: os.close(os.open(self.path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600))
            except FileExistsError: pass
        check_private(self.folder, True);check_private(self.path,False)
        if not write: return read_db(self.path)
        con=sqlite3.connect(self.path, timeout=5)
        con.execute('CREATE TABLE IF NOT EXISTS tracking (ref TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, stage TEXT NOT NULL, expires INTEGER NOT NULL, updated INTEGER NOT NULL)')
        con.commit();return con
    def issue(self,ref,stage):
        if not REF.fullmatch(ref) or stage not in STAGES or not eligible(self.sales,ref): raise ValueError('No eligible verified custom order. Check Payhip or use manual support.')
        code=secrets.token_urlsafe(32);now=int(time.time())
        with closing(self.connect(True)) as con,con:
            con.execute('DELETE FROM tracking WHERE expires<=?',(now,))
            con.execute('INSERT INTO tracking VALUES (?,?,?,?,?) ON CONFLICT(ref) DO UPDATE SET digest=excluded.digest,stage=excluded.stage,expires=excluded.expires,updated=excluded.updated',(ref,sha(code),stage,now+TTL,now))
        return code
    def update(self,ref,stage):
        if not REF.fullmatch(ref) or stage not in STAGES or not eligible(self.sales,ref): raise ValueError('Order is not eligible for status updates.')
        with closing(self.connect(True)) as con,con:
            if not con.execute('UPDATE tracking SET stage=?,updated=? WHERE ref=? AND expires>?',(stage,int(time.time()),ref,int(time.time()))).rowcount: raise ValueError('No active tracker. Issue a fresh code after verification.')
    def revoke(self,ref):
        if not REF.fullmatch(ref): raise ValueError('Invalid order reference.')
        with closing(self.connect(True)) as con,con: con.execute('DELETE FROM tracking WHERE ref=?',(ref,))
    def purge(self):
        if not self.path.exists():return 0
        with closing(self.connect(True)) as con,con: return con.execute('DELETE FROM tracking WHERE expires<=?',(int(time.time()),)).rowcount
    def lookup(self,code):
        if not CODE.fullmatch(code):return None
        if not self.path.exists():return None
        with closing(self.connect()) as con:
            row=con.execute('SELECT ref,stage,updated FROM tracking WHERE digest=? AND expires>?',(sha(code),int(time.time()))).fetchone()
        if not row or row[1] not in STAGES:return None
        package=eligible(self.sales,row[0])
        if not package:return None
        title,description=STAGES[row[1]]
        return dict(package=package,title=title,description=description,updated=datetime.fromtimestamp(row[2],timezone.utc).strftime('%d %b %Y, %H:%M UTC'))

def register(app, sales_path):
    portal=Portal(sales_path,Path(app.root_path).parent/'LaifuDreams Private Portal')
    bp=Blueprint('my_pet_dream_v34b',__name__)
    @bp.after_request
    def headers(response):
        response.headers['Cache-Control']='private, no-store, max-age=0'
        response.headers['Referrer-Policy']='no-referrer'
        response.headers['X-Robots-Tag']='noindex, nofollow'
        response.headers['X-Frame-Options']='DENY'
        return response
    @bp.route('/my-pet-dream',methods=['GET','POST'])
    def status():
        if request.method!='POST':return render_template('my_pet_dream_v34b.html')
        supplied=request.form.get('csrf_token',''); expected=session.get('csrf_token','')
        if not supplied or not expected or not hmac.compare_digest(supplied.encode(),expected.encode()):return render_template('my_pet_dream_v34b.html',message='Please reload and try again.'),400
        code=request.form.get('tracking_code','').strip()
        if request.form.get('feedback_action'):
            from my_pet_dream_feedback_v35a import submit, withdraw
            if request.form.get('feedback_confirm')!='yes':return render_template('my_pet_dream_v34b.html',message='Confirm your feedback action.'),400
            try:
                action=request.form.get('feedback_action')
                if action=='submit':
                    submit(portal,code,request.form.get('feedback_rating',''),request.form.get('feedback_body',''),request.form.get('feedback_consent',''))
                    saved='Thank you for your honest feedback. Your publication preference has been saved.'
                elif action=='withdraw':
                    withdraw(portal,code);saved='Your feedback has been withdrawn and its text erased from the active review record.'
                else:raise ValueError('Unknown feedback action.')
            except ValueError as e:return render_template('my_pet_dream_v34b.html',message=str(e)),409
            except (OSError,sqlite3.Error):return render_template('my_pet_dream_v34b.html',message='Feedback temporarily unavailable. Please try again.'),503
            return render_template('my_pet_dream_v34b.html',feedback_saved=saved)
        if request.form.get('delivery_action')=='download':
            from my_pet_dream_preview_v34c2 import delivery_lookup
            from flask import send_file
            import io
            try: archive=delivery_lookup(portal,code,True)
            except (OSError,sqlite3.Error,ValueError):return render_template('my_pet_dream_v34b.html',message='Download temporarily unavailable.'),503
            if archive is None:return render_template('my_pet_dream_v34b.html',message='No available delivery. Reopen your order or contact support.'),403
            response=send_file(io.BytesIO(archive),mimetype='application/zip',as_attachment=True,download_name='LaifuDreams-Wallpapers.zip',conditional=False,etag=False,max_age=0)
            response.headers['X-Content-Type-Options']='nosniff'
            return response
        if request.form.get('review_action'):
            from my_pet_dream_preview_v34c2 import submit_review
            if request.form.get('review_confirm')!='yes':
                return render_template('my_pet_dream_v34b.html',message='Confirm your review decision and reopen your order.'),400
            try:
                saved=submit_review(portal,code,request.form.get('review_revision',''),request.form.get('review_action',''),request.form.get('review_notes',''))
            except ValueError as exc:
                return render_template('my_pet_dream_v34b.html',message=str(exc)),409
            except (OSError,sqlite3.Error):
                return render_template('my_pet_dream_v34b.html',message='Review submission temporarily unavailable. Please try again.'),503
            return render_template('my_pet_dream_v34b.html',review_saved=saved)
        try: result=portal.lookup(code)
        except (OSError,sqlite3.Error,ValueError):return render_template('my_pet_dream_v34b.html',message='Order tracking is temporarily unavailable. Please contact support.'),503
        if not result:return render_template('my_pet_dream_v34b.html',message='This tracking code is invalid, expired or unavailable. Please contact support.'),403
        # LD-GROWTH-V3-4C2: the image is embedded only in the authorized POST response.
        try:
            from my_pet_dream_preview_v34c2 import review_view
            result.update(review_view(portal, code))
            from my_pet_dream_preview_v34c2 import delivery_lookup
            result['delivery']=delivery_lookup(portal,code)
            from my_pet_dream_feedback_v35a import view
            result['feedback']=view(portal,code)
        except (OSError,sqlite3.Error,ValueError):
            return render_template('my_pet_dream_v34b.html',message='Order tracking is temporarily unavailable. Please contact support.'),503
        return render_template('my_pet_dream_v34b.html',result=result)
    app.register_blueprint(bp)
    @app.cli.group('my-pet-dream')
    def cli(): """Manage manually verified custom order tracking codes."""
    def ref_prompt():return click.prompt('Verified Payhip order reference').strip()
    def stage_prompt():return click.prompt('Artwork stage',type=click.Choice(list(STAGES)))
    @cli.command('issue')
    def issue():
        ref=ref_prompt();stage=stage_prompt()
        click.confirm('Have you verified the real paid non-gift order and its original checkout email in Payhip, and will you send the code only to that address? This replaces any previous code.',abort=True)
        try: code=portal.issue(ref,stage)
        except (ValueError,OSError,sqlite3.Error) as e:raise click.ClickException(str(e) if isinstance(e,ValueError) else 'Portal storage or sales database unavailable.')
        click.echo('Send privately to the verified checkout email. Do not share in chat or logs.')
        click.echo('https://laifudreams.com/my-pet-dream')
        click.echo('Tracking code (expires in 30 days): '+code)
    @cli.command('update')
    def update():
        try:portal.update(ref_prompt(),stage_prompt())
        except (ValueError,OSError,sqlite3.Error) as e:raise click.ClickException(str(e) if isinstance(e,ValueError) else 'Portal storage or sales database unavailable.')
        click.echo('Status updated. No email sent.')
    @cli.command('revoke')
    def revoke():
        ref=ref_prompt();click.confirm('Revoke all tracking access for this order?',abort=True)
        portal.revoke(ref);click.echo('Tracking revoked.')
    @cli.command('purge')
    def purge():click.echo('Expired trackers removed: '+str(portal.purge()))
