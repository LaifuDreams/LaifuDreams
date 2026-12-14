import json, os, sqlite3, logging, re, time
from pathlib import Path
from datetime import datetime, timezone
from contextlib import closing
from urllib.request import Request, urlopen
from flask import Blueprint, abort, render_template, Response, request
from pet_photo_intake import PetPhotos, _private, ORDER_FORMAT
ROOT = Path.home() / 'Library/Application Support/LaifuDreams Secrets'
LOG = logging.getLogger(__name__)
def ledger():
    _private(ROOT, True)
    p=ROOT/'custom_orders.sqlite3'
    try: os.close(os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600))
    except FileExistsError: pass
    _private(p)
    c=sqlite3.connect(p,timeout=5)
    c.execute('CREATE TABLE IF NOT EXISTS recipients (ref TEXT PRIMARY KEY,email TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS notices (ref TEXT,kind TEXT,status TEXT,PRIMARY KEY(ref,kind))')
    c.execute('CREATE TABLE IF NOT EXISTS packages (ref TEXT PRIMARY KEY, name TEXT NOT NULL)')
    c.commit()
    return c

def remember_recipient(ref,email,package=None):
    with closing(ledger()) as c, c:
        c.execute('INSERT OR IGNORE INTO recipients VALUES (?,?)',(ref,email))
        if package:
            c.execute('INSERT OR IGNORE INTO packages VALUES (?,?)',(ref,package))

def notify(ref):
    try:
        config=ROOT/'custom_orders_owner_email'; _private(config)
        owner=config.read_text().strip()
        if not re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+',owner): return
        key=ROOT/'brevo_api_key'; _private(key)
        with closing(ledger()) as c:
            row=c.execute('SELECT email FROM recipients WHERE ref=?',(ref,)).fetchone()
            targets=[('owner',owner,'New LaifuDreams photos received','Photos have arrived for order '+ref+'. Sign in at https://laifudreams.com/admin/custom-orders to view them.')]
            if row: targets.append(('customer',row[0],'Your pet photos were received','Thank you! Your photos have arrived. We will review them and begin your custom wallpaper. Questions? Contact contact@laifudreams.com.'))
            for kind,email,subject,body in targets:
                with c:
                    if not c.execute('INSERT OR IGNORE INTO notices VALUES (?,?,?)',(ref,kind,'review')).rowcount: continue
                try:
                    data={'sender':{'name':'LaifuDreams','email':'contact@laifudreams.com'},'to':[{'email':email}],'subject':subject,'textContent':body}
                    req=Request('https://api.brevo.com/v3/smtp/email',data=json.dumps(data).encode(),headers={'api-key':key.read_text().strip(),'Content-Type':'application/json'},method='POST')
                    with urlopen(req,timeout=5) as r:
                        if r.status!=201: continue
                    with c: c.execute('UPDATE notices SET status=? WHERE ref=? AND kind=?',('accepted',ref,kind))
                except Exception: LOG.warning('Custom order notice needs review')
    except Exception: LOG.warning('Custom order notification unavailable')

def register(app,admin_required):
    bp=Blueprint('custom_orders',__name__,url_prefix='/admin/custom-orders')
    inbox=PetPhotos(ROOT.parent/'LaifuDreams Private Intake')
    @bp.after_request
    def headers(r):
        r.headers['Cache-Control']='private, no-store, max-age=0'; r.headers['Referrer-Policy']='no-referrer'; r.headers['X-Robots-Tag']='noindex, nofollow'; return r
    @bp.get('')
    @admin_required
    def index():
        with inbox.connect() as c:
            rows=c.execute('SELECT order_ref,uploaded,phone_model,notes,expires FROM invitations ORDER BY uploaded DESC LIMIT 200').fetchall()
            photos=c.execute('SELECT order_ref,position FROM photos').fetchall()
        with closing(ledger()) as c:
            packages=dict(c.execute('SELECT ref,name FROM packages'))
            notices={(r,k):s for r,k,s in c.execute('SELECT ref,kind,status FROM notices')}
        attempts=[]
        path=ROOT/'pocket_star_v3.sqlite3'
        if path.exists():
            _private(path)
            with closing(sqlite3.connect(path)) as c:
                attempts=c.execute("SELECT order_ref,status FROM attempts ORDER BY updated DESC LIMIT 200").fetchall()
        reviews=[(r,k) for (r,k),s in notices.items() if s=='review']
        return render_template('admin_custom_orders.html',rows=rows,photos=photos,notices=notices,now=int(time.time()),attempts=attempts,reviews=reviews,packages=packages)
    @bp.get('/<ref>/photo/<int:position>')
    @admin_required
    def photo(ref,position):
        if not ORDER_FORMAT.fullmatch(ref): abort(404)
        with inbox.connect() as c:
            row=c.execute('SELECT jpeg FROM photos WHERE order_ref=? AND position=?',(ref,position)).fetchone()
        if not row: abort(404)
        r=Response(row[0],mimetype='image/jpeg'); r.headers['Content-Disposition']=('attachment' if request.args.get('download')=='1' else 'inline')+f'; filename="pet-{position}.jpg"'; return r
    app.register_blueprint(bp)
