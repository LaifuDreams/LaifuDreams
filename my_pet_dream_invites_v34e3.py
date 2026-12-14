"""New verified orders only. Private queue, one attempt, never rotate an existing code."""
import hashlib, json, logging, os, re, secrets, sqlite3, time
from pathlib import Path
from contextlib import closing
from urllib.request import Request, build_opener, HTTPRedirectHandler
import click
from my_pet_dream_v34b import Portal, eligible, check_private, read_db, REF, TTL, sha

TABLE='tracking_invites_v34e3'
FLAG='portal_tracking_invites_enabled_v34e3'
PRICES={'S2nEY':1999,'Gtzko':2999,'s4Ccu':4499}
EMAIL=re.compile(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+')
LOG=logging.getLogger(__name__)
MAX_AGE=86400

def secret_root():return Path.home()/'Library/Application Support/LaifuDreams Secrets'
def portal_for(app,sales):return Portal(sales,Path(app.root_path).parent/'LaifuDreams Private Portal')
def read_secret(root,name):
    check_private(root,True);p=root/name;check_private(p,False)
    if p.stat().st_size>4096:raise ValueError('Invalid private configuration')
    return p.read_text().strip()
def activation(root):
    p=root/FLAG
    if not p.exists():return None
    value=int(read_secret(root,FLAG))
    if value<=0 or value>int(time.time())+1:raise ValueError('Invalid activation date')
    return value

def email_hash(s):return hashlib.sha256(s.encode()).hexdigest()
def valid_email(s):return isinstance(s,str) and len(s)<=254 and EMAIL.fullmatch(s) is not None

def ledger_recipient(root,ref,email=None,package=None):
    check_private(root,True);p=root/'custom_orders.sqlite3'
    if email is not None:
        try:os.close(os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600))
        except FileExistsError:pass
    if not p.exists():return None
    check_private(p,False)
    with closing(sqlite3.connect(p,timeout=5) if email is not None else read_db(p)) as c,c:
        if email is not None:
            c.execute('BEGIN IMMEDIATE')
            c.execute('CREATE TABLE IF NOT EXISTS recipients (ref TEXT PRIMARY KEY,email TEXT NOT NULL)')
            c.execute('CREATE TABLE IF NOT EXISTS packages (ref TEXT PRIMARY KEY,name TEXT NOT NULL)')
            c.execute('INSERT OR IGNORE INTO recipients VALUES (?,?)',(ref,email))
            c.execute('INSERT OR IGNORE INTO packages VALUES (?,?)',(ref,package))
        row=c.execute('SELECT email FROM recipients WHERE ref=?',(ref,)).fetchone()
        return row[0] if row else None

def table(c):c.execute('CREATE TABLE IF NOT EXISTS '+TABLE+' (ref TEXT PRIMARY KEY,recipient_hash TEXT NOT NULL,created INTEGER NOT NULL,queued INTEGER NOT NULL,state TEXT NOT NULL)')
def exists(c):return c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(TABLE,)).fetchone() is not None

def capture(portal,root,event,payload,result):
    """Called only after authenticated webhook and successful sale storage."""
    enabled=activation(root)
    if enabled is None or result!='recorded':return 'skipped'
    ref,currency,price,created,kind,epoch,amount,items,key=event
    now=int(time.time())
    if (kind!='paid' or currency!='USD' or not REF.fullmatch(ref) or not enabled<=created<=now+60 or created<now-MAX_AGE or len(items)!=1 or items[0][2]!=1 or payload.get('is_gift') not in (None,False)):return 'skipped'
    product=items[0][0]
    if product not in PRICES or not 0<price<=PRICES[product] or amount!=price:return 'skipped'
    email=payload.get('email');package=eligible(portal.sales,ref)
    if not package or not valid_email(email):return 'skipped'
    # Never replace an existing recipient; an exact mismatch requires manual support.
    if ledger_recipient(root,ref,email,package)!=email:return 'conflict'
    with closing(portal.connect(True)) as c,c:
        c.execute('BEGIN IMMEDIATE');table(c)
        if c.execute('SELECT 1 FROM tracking WHERE ref=?',(ref,)).fetchone():return 'skipped'
        return 'queued' if c.execute('INSERT OR IGNORE INTO '+TABLE+' VALUES (?,?,?,?,?)',(ref,email_hash(email),created,now,'pending')).rowcount else 'skipped'

def webhook(app,sales,event,payload,result):
    try:capture(portal_for(app,sales),secret_root(),event,payload,result)
    except Exception:LOG.warning('Portal invitation capture needs manual review. Payment record unchanged.')

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None

def brevo(key,email,code):
    body=('Thank you for choosing LaifuDreams! Your private My Pet Dream order space is ready.\n\n'
          'Visit https://laifudreams.com/my-pet-dream and enter this private tracking code:\n'+code+'\n\n'
          'Your code expires in 30 days. Keep it private. You can follow your artwork, review previews, request changes and download your finished wallpapers when ready.\n\n'
          'This is NOT your photo upload code. Follow your separate photo upload invitation if you received one. If you need photo upload instructions (including discounted orders), contact contact@laifudreams.com from your checkout email. Never forward your tracking code.')
    data={'sender':{'name':'LaifuDreams','email':'contact@laifudreams.com'},'to':[{'email':email}],'subject':'Your private My Pet Dream tracking code','textContent':body,'headers':{'X-Mailin-Track-Click':'0','X-Mailin-Track-Open':'0'}}
    req=Request('https://api.brevo.com/v3/smtp/email',data=json.dumps(data).encode(),headers={'api-key':key,'Content-Type':'application/json','Accept':'application/json'},method='POST')
    with build_opener(NoRedirect()).open(req,timeout=8) as res:return res.status==201

def pending(portal,limit=10):
    if not portal.path.exists():return []
    with closing(portal.connect()) as c:
        return c.execute('SELECT ref FROM '+TABLE+" WHERE state='pending' ORDER BY queued,ref LIMIT ?",(limit,)).fetchall() if exists(c) else []

def dispatch(portal,root,ref,sender=brevo):
    enabled=activation(root)
    if enabled is None:return 'disabled'
    key=read_secret(root,'brevo_api_key')
    if not key:raise ValueError('Missing Brevo configuration')
    now=int(time.time());code=secrets.token_urlsafe(32);digest=sha(code)
    with closing(portal.connect(True)) as c,c:
        c.execute('BEGIN IMMEDIATE');table(c)
        row=c.execute('SELECT recipient_hash,created,queued,state FROM '+TABLE+' WHERE ref=?',(ref,)).fetchone()
        if not row or row[3]!='pending':return 'skipped'
        email=ledger_recipient(root,ref)
        if (not enabled<=row[1]<=now+60 or row[2]<now-MAX_AGE or not eligible(portal.sales,ref) or not valid_email(email) or email_hash(email)!=row[0] or c.execute('SELECT 1 FROM tracking WHERE ref=?',(ref,)).fetchone()):
            c.execute('UPDATE '+TABLE+" SET state='skipped' WHERE ref=?",(ref,));return 'skipped'
        # One transaction: reserve the one permitted send AND create the hash-only tracker.
        c.execute('INSERT INTO tracking VALUES (?,?,?,?,?)',(ref,digest,'awaiting_photos',now+TTL,now))
        c.execute('UPDATE '+TABLE+" SET state='review' WHERE ref=?",(ref,))
    # If anything changes, hold for manual review. No automatic resend, no persisted plaintext.
    if activation(root)!=enabled or not eligible(portal.sales,ref) or ledger_recipient(root,ref)!=email:return 'review'
    with closing(portal.connect()) as c:
        if not c.execute('SELECT 1 FROM tracking WHERE ref=? AND digest=? AND expires>?',(ref,digest,int(time.time()))).fetchone():return 'review'
    try:accepted=sender(key,email,code)
    except Exception:return 'review'
    if not accepted:return 'review'
    with closing(portal.connect(True)) as c,c:c.execute('UPDATE '+TABLE+" SET state='accepted' WHERE ref=? AND state='review'",(ref,))
    return 'accepted'

def run_pending(portal,root,limit=10,sender=brevo):
    if activation(root) is None:return 0
    count=0
    for (ref,) in pending(portal,limit):
        state=dispatch(portal,root,ref,sender);count+=1
        if state=='disabled':break
        click.echo('Tracking invitation: '+state)
    return count

def counts(portal):
    if not portal.path.exists():return {}
    with closing(portal.connect()) as c:
        return dict(c.execute('SELECT state,count(*) FROM '+TABLE+' GROUP BY state')) if exists(c) else {}

def enable(root):
    if not read_secret(root,'brevo_api_key'):raise ValueError('Missing Brevo key')
    if activation(root) is not None:return False
    fd=os.open(root/FLAG,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as f:f.write(str(int(time.time())));f.flush();os.fsync(f.fileno())
    return True

def disable(root):
    if activation(root) is not None:(root/FLAG).unlink()

def register(app,sales):
    portal=portal_for(app,sales);root=secret_root()
    @app.cli.command('pet-dream-invites')
    @click.option('--enable', 'activate',is_flag=True)
    @click.option('--disable','deactivate',is_flag=True)
    @click.option('--cancel',is_flag=True,help='Cancel a pending invitation by verified order reference.')
    def cli(activate,deactivate,cancel):
        if sum((activate,deactivate,cancel))>1:raise click.UsageError('Choose one mode')
        try:
            if activate:
                click.confirm('Enable real tracking-code emails for eligible newly recorded Payhip orders only?',abort=True)
                enable(root);click.echo('Enabled; new verified purchases only. Existing notification scheduler dispatches queued invitations.')
            if deactivate:disable(root);click.echo('Disabled; in-flight or accepted mail cannot be recalled.')
            if cancel:
                ref=click.prompt('Verified Payhip order reference',hide_input=True).strip()
                if not REF.fullmatch(ref):raise ValueError('Invalid order reference')
                if portal.path.exists():
                    with closing(portal.connect(True)) as c,c:
                        if exists(c):c.execute('UPDATE '+TABLE+" SET state='skipped' WHERE ref=? AND state='pending'",(ref,))
                click.echo('Pending invitation cancelled if present. Revoke existing tracking access separately.')
            click.echo('Automatic tracking invitations: '+('enabled' if activation(root) is not None else 'disabled'))
            values=counts(portal)
            for s in ('pending','accepted','review','skipped'):click.echo(s+': '+str(values.get(s,0)))
            click.echo('Accepted means provider acceptance, not confirmed delivery. No emails sent by this command.')
        except (OSError,sqlite3.Error,ValueError):raise click.ClickException('Invitation storage or configuration unavailable; review manually.') from None
