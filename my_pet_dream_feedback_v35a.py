"""Verified custom-order reviews. No email delivery or public customer identifiers."""
import hmac, re, secrets, sqlite3, time
from contextlib import closing
from pathlib import Path
from flask import Blueprint, render_template, request, session, make_response
from my_pet_dream_v34b import Portal, CODE, REF, sha, eligible

TABLE='customer_feedback_v35a'

def exists(c):
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(TABLE,)).fetchone())

def create(c):
    c.execute('''CREATE TABLE IF NOT EXISTS customer_feedback_v35a(
      ref TEXT PRIMARY KEY, rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
      body TEXT NOT NULL, consent INTEGER NOT NULL CHECK(consent IN (0,1)),
      state TEXT NOT NULL CHECK(state IN ('pending','published','private','withdrawn')),
      created INTEGER NOT NULL)''')

def active_ref(c,code,now):
    if not isinstance(code,str) or not CODE.fullmatch(code):return None
    row=c.execute('SELECT ref FROM tracking WHERE digest=? AND expires>?',(sha(code),now)).fetchone()
    return row[0] if row else None

def completed(c,ref,now):
    names={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {'wallpaper_deliveries_v34d','artwork_reviews_v34c3'}<=names:return False
    return bool(c.execute('''SELECT 1 FROM wallpaper_deliveries_v34d d
      JOIN tracking t ON t.ref=d.ref AND t.digest=d.digest
      JOIN artwork_reviews_v34c3 r ON r.ref=d.ref AND r.digest=d.digest AND r.revision=d.revision
      WHERE d.ref=? AND t.stage='delivered' AND r.decision='approve'
      AND d.expires>? AND t.expires>? AND r.expires>? AND length(d.archive)>0''',(ref,now,now,now)).fetchone())

def view(portal,code):
    if not portal.path.exists():return None
    now=int(time.time())
    with closing(portal.connect()) as c:
        c.execute('BEGIN');ref=active_ref(c,code,now)
        if not ref or not eligible(portal.sales,ref):return None
        row=c.execute('SELECT state FROM customer_feedback_v35a WHERE ref=?',(ref,)).fetchone() if exists(c) else None
        if row:return {'state':row[0]}
        return {'state':'available'} if completed(c,ref,now) else None

def submit(portal,code,rating,body,consent):
    if rating not in ('1','2','3','4','5') or consent not in ('yes','no'):raise ValueError('Choose a rating and publication preference.')
    body=body.strip()
    if not 3<=len(body)<=600 or any(ord(ch)<32 and ch not in '\n\t' for ch in body):raise ValueError('Write 3–600 characters of feedback.')
    # Obvious identifiers are rejected; human moderation remains necessary.
    if re.search(r'https?://|www\.|\S+@\S+|\b(?:\d[ -]?){9,}\b',body,re.I):raise ValueError('Please remove links, email addresses and phone or payment numbers.')
    if not portal.path.exists():raise ValueError('No eligible completed order.')
    now=int(time.time())
    with closing(portal.connect(True)) as c,c:
        c.execute('BEGIN IMMEDIATE');ref=active_ref(c,code,now)
        if not ref or not completed(c,ref,now) or not eligible(portal.sales,ref):raise ValueError('No eligible completed order.')
        create(c)
        if c.execute('SELECT 1 FROM customer_feedback_v35a WHERE ref=?',(ref,)).fetchone():raise ValueError('Feedback was already submitted for this order.')
        c.execute('INSERT INTO customer_feedback_v35a VALUES (?,?,?,?,?,?)',(ref,int(rating),body,int(consent=='yes'),'pending' if consent=='yes' else 'private',now))

def withdraw(portal,code):
    if not portal.path.exists():raise ValueError('No review available.')
    with closing(portal.connect(True)) as c,c:
        c.execute('PRAGMA secure_delete=ON');c.execute('BEGIN IMMEDIATE');ref=active_ref(c,code,int(time.time()))
        if not ref or not exists(c):raise ValueError('No review available.')
        if not c.execute("UPDATE customer_feedback_v35a SET state='withdrawn',consent=0,body='' WHERE ref=?",(ref,)).rowcount:raise ValueError('No review available.')

def moderate(portal,ref,action):
    if not REF.fullmatch(ref) or action not in ('publish','hold','withdraw') or not portal.path.exists():raise ValueError('No matching review.')
    with closing(portal.connect(True)) as c,c:
        c.execute('PRAGMA secure_delete=ON');c.execute('BEGIN IMMEDIATE')
        if not exists(c):raise ValueError('No matching review.')
        row=c.execute('SELECT consent,state FROM customer_feedback_v35a WHERE ref=?',(ref,)).fetchone()
        if not row or row[1]=='withdrawn':raise ValueError('No matching review.')
        if action=='publish':
            if not row[0] or not eligible(portal.sales,ref):raise ValueError('Publication requires consent and an eligible paid order.')
            c.execute("UPDATE customer_feedback_v35a SET state='published' WHERE ref=?",(ref,))
        elif action=='hold':c.execute("UPDATE customer_feedback_v35a SET state=CASE WHEN consent=1 THEN 'pending' ELSE 'private' END WHERE ref=?",(ref,))
        else:c.execute("UPDATE customer_feedback_v35a SET state='withdrawn',consent=0,body='' WHERE ref=?",(ref,))

def records(portal,public=False):
    if not portal.path.exists():return []
    with closing(portal.connect()) as c:
        if not exists(c):return []
        if public:
            rows=c.execute("SELECT ref,rating,body FROM customer_feedback_v35a WHERE state='published' AND consent=1 ORDER BY created DESC,ref LIMIT 100").fetchall()
        else:
            rows=c.execute('SELECT ref,rating,body,consent,state FROM customer_feedback_v35a ORDER BY created DESC,ref LIMIT 200').fetchall()
    if public:return [dict(rating=rating,body=body) for ref,rating,body in rows if eligible(portal.sales,ref)]
    return [dict(ref=ref,rating=rating,body=body,consent=consent,state=state) for ref,rating,body,consent,state in rows]

def register(app,sales_path,admin_required):
    portal=Portal(sales_path,Path(app.root_path).parent/'LaifuDreams Private Portal')
    bp=Blueprint('my_pet_dream_feedback_v35a',__name__)
    @bp.after_request
    def headers(r):
        r.headers['Cache-Control']='private, no-store, max-age=0';r.headers['Referrer-Policy']='no-referrer';r.headers['X-Frame-Options']='DENY';r.headers['X-Content-Type-Options']='nosniff'
        if request.endpoint!='my_pet_dream_feedback_v35a.public':r.headers['X-Robots-Tag']='noindex, nofollow'
        return r
    @bp.get('/customer-reviews')
    def public():
        try: rows=records(portal,True)
        except (OSError,sqlite3.Error,ValueError):return make_response(render_template('customer_reviews_v35a.html',rows=[],unavailable=True),503)
        r=make_response(render_template('customer_reviews_v35a.html',rows=rows))
        if not rows:r.headers['X-Robots-Tag']='noindex, follow'
        return r
    def page(message='',status=200):
        nonce=secrets.token_urlsafe(24);session['ld_feedback_nonce']=nonce
        try:rows=records(portal)
        except (OSError,sqlite3.Error,ValueError):rows=None;status=503
        return render_template('admin_customer_feedback_v35a.html',rows=rows,nonce=nonce,message=message),status
    @bp.route('/admin/custom-orders/reviews',methods=['GET','POST'])
    @admin_required
    def manage():
        if request.method=='GET':return page()
        given=request.form.get('csrf_token','');expected=session.get('csrf_token','');nonce=session.pop('ld_feedback_nonce','')
        if not given or not expected or not hmac.compare_digest(given.encode(),expected.encode()) or not nonce or not hmac.compare_digest(request.form.get('nonce','').encode(),nonce.encode()) or request.form.get('confirm')!='yes':return page('Reload and confirm the requested action.',400)
        try:moderate(portal,request.form.get('ref',''),request.form.get('action',''))
        except ValueError as e:return page(str(e),400)
        except (OSError,sqlite3.Error):return page('Review storage unavailable.',503)
        return page('Review updated.')
    # LD-GROWTH-V3-5B: only public, consented, eligible feedback on storefront pages.
    @app.context_processor
    def ld_storefront_reviews():
        if request.endpoint not in ('home', 'your_pet_dreams'):
            return {}
        try:
            rows = records(portal, public=True)[:3]
        except (OSError, sqlite3.Error, ValueError):
            rows = []
        return {'ld_verified_reviews_v35b': rows}

    @app.after_request
    def ld_review_cache(r):
        if request.endpoint in ('home', 'your_pet_dreams') and r.mimetype == 'text/html':
            r.headers['Cache-Control'] = 'private, no-store, max-age=0'
        return r

    app.register_blueprint(bp)
