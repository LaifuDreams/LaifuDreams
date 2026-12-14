"""Opt-in custom wallpaper pilot; uncertain sends require manual review."""
import json, os, re, sqlite3, time, logging
from pathlib import Path
from urllib.request import Request, urlopen
from contextlib import closing
from pet_photo_intake import PetPhotos, _private
ROOT = Path.home() / 'Library/Application Support/LaifuDreams Secrets'
LOG = logging.getLogger(__name__)
PACKAGES = {'S2nEY': (1999, 'Pocket Star'), 'Gtzko': (2999, 'Solo Star'), 's4Ccu': (4499, 'Whole Mood')}

def process(event, payload, result, db):
    try:
        _private(ROOT, directory=True)
        transaction, currency, price, created, kind, epoch, amount, items, key = event
        if kind == 'refunded':
            inbox = PetPhotos(ROOT.parent / 'LaifuDreams Private Intake')
            if inbox.enabled():
                with inbox.connect() as intake:
                    intake.execute("UPDATE invitations SET digest=NULL, expires=0 WHERE order_ref=? AND uploaded IS NULL", (transaction,))
            return
        flag = ROOT / 'pocket_star_v3_enabled'
        _private(flag)
        activated = int(flag.read_text().strip())
        transaction, currency, price, created, kind, epoch, amount, items, key = event
        if result != 'recorded' or kind != 'paid' or created < activated:
            return
        if currency != 'USD' or len(items) != 1 or items[0][2] != 1 or payload.get('is_gift') not in (None, False):
            return
        package = PACKAGES.get(items[0][0])
        if not package or price != package[0]:
            return
        package_name = package[1]
        email = payload.get('email')
        if not isinstance(email, str) or len(email)>254 or not re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+', email):
            return
        with db() as con:
            if con.execute("SELECT 1 FROM payhip_sales_events WHERE transaction_id=? AND kind='refunded'", (transaction,)).fetchone():
                return
        inbox = PetPhotos(ROOT.parent / 'LaifuDreams Private Intake')
        if not inbox.enabled():
            return
        secret = ROOT / 'brevo_api_key'
        _private(secret)
        api_key = secret.read_text().strip()
        ledger = ROOT / 'pocket_star_v3.sqlite3'
        try:
            os.close(os.open(ledger, os.O_CREAT|os.O_EXCL|os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
        _private(ledger)
        with closing(sqlite3.connect(ledger, timeout=5)) as con:
            with con:
                con.execute('CREATE TABLE IF NOT EXISTS attempts (order_ref TEXT PRIMARY KEY, status TEXT NOT NULL, updated INTEGER NOT NULL)')
                if not con.execute('INSERT OR IGNORE INTO attempts VALUES (?, ?, ?)', (transaction,'review',int(time.time()))).rowcount:
                    return
            with inbox.connect() as intake:
                if intake.execute('SELECT 1 FROM invitations WHERE order_ref=?',(transaction,)).fetchone():
                    return
            from custom_orders import remember_recipient
            remember_recipient(transaction, email, package_name)
            code = inbox.invite(transaction)
            # Recheck after creating the invitation to cover concurrent refunds.
            with db() as sales:
                refunded = sales.execute("SELECT 1 FROM payhip_sales_events WHERE transaction_id=? AND kind='refunded'", (transaction,)).fetchone()
            if refunded:
                with inbox.connect() as intake:
                    intake.execute("UPDATE invitations SET digest=NULL, expires=0 WHERE order_ref=? AND uploaded IS NULL", (transaction,))
                return
            link = 'https://laifudreams.com/your-pet-dreams/photos#' + code
            data = {'sender':{'name':'LaifuDreams','email':'contact@laifudreams.com'},'to':[{'email':email}], 'subject':f'Your {package_name} order — upload your pet photos', 'htmlContent':f'<h2>Thank you for your {package_name} order!</h2><p>Ready to turn your pet into a personalized wallpaper?</p><p><a href="{link}">Upload your pet photos securely</a></p><p>Your private link expires in seven days. Please do not forward it. If you need help, contact contact@laifudreams.com.</p>', 'headers':{'X-Mailin-Track-Click':'0','X-Mailin-Track-Open':'0'}}
            req = Request('https://api.brevo.com/v3/smtp/email',data=json.dumps(data).encode(),headers={'api-key':api_key,'Content-Type':'application/json','accept':'application/json'},method='POST')
            with urlopen(req,timeout=10) as response:
                if response.status != 201:
                    return
            with con:
                con.execute('UPDATE attempts SET status=?,updated=? WHERE order_ref=?',('accepted',int(time.time()),transaction))
    except FileNotFoundError:
        return
    except Exception:
        LOG.warning('Custom wallpaper automation needs manual review; no automatic retry.')
