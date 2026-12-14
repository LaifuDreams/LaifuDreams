"""Explicit batch dispatch of private portal milestone notices. No access codes or attachments."""
import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from urllib.request import Request, build_opener, HTTPRedirectHandler
import click
from my_pet_dream_v34b import Portal, eligible, check_private, read_db
from my_pet_dream_preview_v34c2 import current_preview, review_table, delivery_table

PORTAL='https://laifudreams.com/my-pet-dream'
ADMIN='https://laifudreams.com/admin/custom-orders/previews'
TABLE='portal_notices_v34e1'
EMAIL=re.compile(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+')
MESSAGES={
 'preview':('Your LaifuDreams artwork preview is ready','Your personalized artwork is ready for review. Visit '+PORTAL+' and enter your existing private tracking code to approve it or request changes.'),
 'delivery':('Your LaifuDreams wallpapers are ready','Your approved wallpapers are available to download. Visit '+PORTAL+' and enter your existing private tracking code. Save your files before your access expires.'),
 'approve':('LaifuDreams: artwork approved','A customer approved artwork. Sign in to '+ADMIN+' to see the current response.'),
 'revision':('LaifuDreams: revision requested','A customer requested an artwork revision. Sign in to '+ADMIN+' to read the current response.')}

def secret_text(root,name):
    check_private(root,True); p=root/name;check_private(p,False)
    if p.stat().st_size>4096:raise ValueError('Invalid notification configuration.')
    return p.read_text().strip()

def address(root,ref,kind):
    try:
        if kind in ('approve','revision'): value=secret_text(root,'custom_orders_owner_email')
        else:
            check_private(root,True); path=root/'custom_orders.sqlite3';check_private(path,False)
            with closing(read_db(path)) as con:
                row=con.execute('SELECT email FROM recipients WHERE ref=?',(ref,)).fetchone()
            value=row[0] if row else None
    except (OSError,sqlite3.Error,ValueError): return None
    return value if isinstance(value,str) and len(value)<=254 and EMAIL.fullmatch(value) else None

def exists(con):return bool(con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(TABLE,)).fetchone())

def events(portal,only_ref=None):
    if not portal.path.exists():return []
    now=int(time.time()); out=[]
    with closing(portal.connect()) as con:
        con.execute('BEGIN')
        if only_ref: rows=con.execute('SELECT ref,digest,stage FROM tracking WHERE ref=? AND expires>?',(only_ref,now)).fetchall()
        else: rows=con.execute('SELECT ref,digest,stage FROM tracking WHERE expires>? ORDER BY updated DESC LIMIT 100',(now,)).fetchall()
        def add(ref,kind,version):
            key=hashlib.sha256(json.dumps([ref,kind,version],separators=(',',':')).encode()).hexdigest()
            state=con.execute('SELECT state FROM '+TABLE+' WHERE event=?',(key,)).fetchone() if exists(con) else None
            out.append((ref,kind,key,state[0] if state else 'pending'))
        for ref,digest,stage in rows:
            if not eligible(portal.sales,ref):continue
            if stage=='preview_sent':
                p=current_preview(con,digest,now)
                if p and not p[2]:add(ref,'preview',p[1])
            if review_table(con):
                r=con.execute('SELECT revision,decision FROM artwork_reviews_v34c3 WHERE ref=? AND digest=? AND expires>?',(ref,digest,now)).fetchone()
                if r and ((r[1]=='approve' and stage=='approved') or (r[1]=='revision' and stage=='creating')):add(ref,r[1],r[0])
                if stage=='delivered' and r and r[1]=='approve' and delivery_table(con):
                    d=con.execute('SELECT uploaded FROM wallpaper_deliveries_v34d WHERE ref=? AND digest=? AND revision=? AND expires>? AND length(archive)>0',(ref,digest,r[0],now)).fetchone()
                    if d:add(ref,'delivery',str(r[0])+':'+str(d[0]))
    return out

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None

def brevo(key,to,kind):
    subject,body=MESSAGES[kind]
    if kind in ('preview','delivery'):body+='\n\nNeed help? Contact contact@laifudreams.com from your checkout email. Never share your tracking code.'
    data={'sender':{'name':'LaifuDreams','email':'contact@laifudreams.com'},'to':[{'email':to}],'subject':subject,'textContent':body,'headers':{'X-Mailin-Track-Click':'0','X-Mailin-Track-Open':'0'}}
    req=Request('https://api.brevo.com/v3/smtp/email',data=json.dumps(data).encode(),headers={'api-key':key,'Content-Type':'application/json','Accept':'application/json'},method='POST')
    with build_opener(NoRedirect()).open(req,timeout=8) as res:return res.status==201

def dispatch(portal,root,event,sender=brevo):
    ref,kind,event_id,state=event
    if state!='pending' or event not in events(portal,ref):return 'skipped'
    to=address(root,ref,kind)
    if not to:return 'missing recipient'
    key=secret_text(root,'brevo_api_key')
    if not key:raise ValueError('Brevo key not configured.')
    # Persist the attempt BEFORE any external call. No retries after uncertain responses.
    with closing(portal.connect(True)) as con,con:
        con.execute('CREATE TABLE IF NOT EXISTS '+TABLE+' (event TEXT PRIMARY KEY,state TEXT NOT NULL,attempted INTEGER NOT NULL)')
        if not con.execute('INSERT OR IGNORE INTO '+TABLE+' VALUES (?,?,?)',(event_id,'review',int(time.time()))).rowcount:return 'skipped'
    # Recheck that exact event and recipient before sending; fail closed.
    if (ref,kind,event_id,'review') not in events(portal,ref) or address(root,ref,kind)!=to:return 'review'
    try:accepted=sender(key,to,kind)
    except Exception: return 'review'
    if not accepted:return 'review'
    with closing(portal.connect(True)) as con,con:
        con.execute('UPDATE '+TABLE+" SET state='accepted' WHERE event=? AND state='review'",(event_id,))
    return 'accepted'

def register(app,sales_path):
    portal=Portal(sales_path,Path(app.root_path).parent/'LaifuDreams Private Portal')
    root=Path.home()/'Library/Application Support/LaifuDreams Secrets'
    @app.cli.command('pet-dream-notices')
    @click.option('--send',is_flag=True,help='Send up to ten current, previously unsent notices after confirmation.')
    @click.option('--scheduled',is_flag=True,help='Send current unsent notices without interactive confirmation; intended for the explicitly enabled LaunchAgent.')
    @click.option('--schedule-check',is_flag=True,help='Check configuration without sending.')
    def notices(send,scheduled,schedule_check):
        if sum((send,scheduled,schedule_check))>1:raise click.UsageError('Select only one notification mode.')
        try:
            if schedule_check:
                if not secret_text(root,'brevo_api_key'):raise ValueError('Brevo key missing.')
                if not address(root,'','approve'):raise ValueError('Owner email missing.')
                click.echo('PASS notification configuration present. No email sent; provider acceptance not tested.')
                return
            budget=10
            if scheduled:
                from my_pet_dream_invites_v34e3 import run_pending
                budget-=run_pending(portal,root,budget)
                if budget<=0:return
            rows=events(portal)
            ready=[e for e in rows if e[3]=='pending' and address(root,e[0],e[1])]
            missing=sum(e[3]=='pending' and not address(root,e[0],e[1]) for e in rows)
            if scheduled and not ready:return
            click.echo('Ready: '+str(len(ready))+'; missing verified recipient: '+str(missing)+'; accepted: '+str(sum(e[3]=='accepted' for e in rows))+'; manual review: '+str(sum(e[3]=='review' for e in rows)))
            for kind in MESSAGES:click.echo(kind+': '+str(sum(e[1]==kind for e in ready))+' ready')
            if not (send or scheduled):click.echo('Read-only check. No emails sent.');return
            if not ready:return
            if send:click.confirm('Send up to '+str(min(len(ready),10))+' current transactional notices to stored checkout recipients and configured owner?',abort=True)
            for e in ready[:budget]:click.echo(e[1]+': '+dispatch(portal,root,e))
            click.echo('Accepted means Brevo accepted the request, not confirmed delivery. Review uncertain sends in Brevo; no automatic retries.')
        except (OSError,sqlite3.Error,ValueError):raise click.ClickException('Notification storage or configuration unavailable. No automatic retry.') from None
