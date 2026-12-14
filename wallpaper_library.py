"""Private LaifuDreams downloads backed by the existing Payhip sales records."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import smtplib
import ssl
import time
import zipfile
from email.message import EmailMessage
from pathlib import Path

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_file, session, url_for
from PIL import Image
from werkzeug.utils import secure_filename

KEY = re.compile(r"[A-Za-z0-9_-]{1,80}")
EMAIL = re.compile(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,63}", re.ASCII)
UPLOAD_LIMIT = 90 * 1024 * 1024
SCHEMA = """
CREATE TABLE IF NOT EXISTS wl_buyers (
    transaction_id TEXT PRIMARY KEY REFERENCES payhip_orders(transaction_id),
    buyer TEXT NOT NULL, custom_notice_email TEXT
);
CREATE INDEX IF NOT EXISTS wl_buyers_lookup ON wl_buyers(buyer);
CREATE TABLE IF NOT EXISTS wl_codes (
    buyer TEXT PRIMARY KEY, digest TEXT NOT NULL, created INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS wl_accounts (
    buyer TEXT PRIMARY KEY, email TEXT NOT NULL, display_name TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS wl_offers (
    product_key TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('pack','pass','custom')),
    title TEXT NOT NULL, product_id INTEGER UNIQUE, in_pass INTEGER NOT NULL DEFAULT 0,
    pass_released INTEGER NOT NULL DEFAULT 0
);
CREATE TRIGGER IF NOT EXISTS wl_publish_pack AFTER UPDATE OF published ON products
WHEN NEW.published=1
BEGIN
    UPDATE wl_offers SET pass_released=1 WHERE product_id=NEW.id AND in_pass=1;
END;
CREATE TABLE IF NOT EXISTS wl_files (
    id TEXT PRIMARY KEY, product_key TEXT NOT NULL REFERENCES wl_offers(product_key),
    transaction_id TEXT NOT NULL DEFAULT '', filename TEXT NOT NULL, bytes INTEGER NOT NULL,
    UNIQUE(product_key, transaction_id, filename)
);
CREATE VIEW IF NOT EXISTS wl_active_purchases AS
SELECT b.buyer, o.transaction_id, i.product_key, i.product_name, o.created_epoch
FROM wl_buyers b
JOIN payhip_orders o USING(transaction_id)
JOIN payhip_order_items i USING(transaction_id)
WHERE o.paid_seen=1 AND NOT EXISTS (
    SELECT 1 FROM payhip_sales_events e WHERE e.transaction_id=o.transaction_id
    AND e.kind='refunded' AND e.amount_cents>=o.price_cents
);
"""


def normalize_email(value):
    value = str(value or "").strip().lower()
    if len(value) <= 254 and EMAIL.fullmatch(value):
        return value
    return ""


class WallpaperLibrary:
    def __init__(self, app, db, data, admin_required, purpose_secret, payhip_product_key, public_url):
        self.db = db
        self.root = data / "wallpaper-library-private"
        self.mail_file = data / "wallpaper-library-mail.json"
        self.secret = purpose_secret("wallpaper-library-v1").encode()
        self.public_url = public_url
        self.mail = self._mail_settings()
        self.enabled = self.mail is not None
        self.payhip_product_key = payhip_product_key
        app.jinja_env.globals["wallpaper_library_enabled"] = self.enabled
        app.jinja_env.globals["wallpaper_library_signed_in"] = self.buyer
        self.bp = Blueprint("wallpaper_library", __name__)
        self.bp.add_url_rule("/my-wallpapers", view_func=self.library)
        self.bp.add_url_rule("/my-wallpapers/sign-in", view_func=self.sign_in, methods=["GET", "POST"])
        self.bp.add_url_rule("/my-wallpapers/verify", view_func=self.verify, methods=["POST"])
        self.bp.add_url_rule("/my-wallpapers/profile", view_func=self.profile, methods=["POST"])
        self.bp.add_url_rule("/my-wallpapers/sign-out", view_func=self.sign_out, methods=["POST"])
        self.bp.add_url_rule("/my-wallpapers/download/<file_id>", view_func=self.download)
        self.bp.add_url_rule("/admin/wallpaper-library", view_func=admin_required(self.admin),
                             methods=["GET", "POST"])
        self.bp.before_request(self.require_enabled)
        self.bp.after_request(self.private_headers)
        app.register_blueprint(self.bp)
        if self.enabled:
            if self.root.is_symlink() or not self.root.resolve().is_relative_to(data.resolve()):
                raise RuntimeError("Wallpaper library storage must be a private directory.")
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.root.chmod(0o700)
            with self.db() as con:
                con.executescript(SCHEMA)

    def _mail_settings(self):
        if not self.mail_file.exists():
            return None
        if self.mail_file.is_symlink() or not self.mail_file.is_file() or self.mail_file.stat().st_mode & 0o077:
            raise RuntimeError("Wallpaper library mail configuration must be a private file (mode 600).")
        config = json.loads(self.mail_file.read_text())
        if not config.get("enabled"):
            return None
        for field in ("host", "username", "password", "sender"):
            if not isinstance(config.get(field), str) or not config[field].strip():
                raise RuntimeError(f"Missing wallpaper library mail field: {field}.")
        if not normalize_email(config["sender"]) or config.get("port") not in (465, 587):
            raise RuntimeError("Use a verified sender email and SMTP port 465 or 587.")
        return config

    def require_enabled(self):
        if not self.enabled:
            abort(404)

    @staticmethod
    def private_headers(response):
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    def digest(self, label, value):
        return hmac.new(self.secret, f"{label}\n{value}".encode(), hashlib.sha256).hexdigest()

    def link_order(self, con, transaction_id, payload):
        """Called inside the original authenticated sales transaction."""
        if not self.enabled or payload.get("type") != "paid" or payload.get("is_gift") is True:
            return
        email = normalize_email(payload.get("email"))
        if email:
            self.record_buyer(con, transaction_id, email)

    def record_buyer(self, con, transaction_id, email):
        buyer = self.digest("buyer", email)
        custom = con.execute("""
            SELECT 1 FROM payhip_order_items i JOIN wl_offers o USING(product_key)
            WHERE i.transaction_id=? AND o.kind='custom' LIMIT 1
        """, (transaction_id,)).fetchone()
        con.execute("""
            INSERT INTO wl_buyers VALUES (?, ?, ?)
            ON CONFLICT(transaction_id) DO UPDATE SET custom_notice_email=excluded.custom_notice_email
            WHERE wl_buyers.buyer=excluded.buyer AND excluded.custom_notice_email IS NOT NULL
        """, (transaction_id, buyer, email if custom else None))

    def email(self, recipient, subject, body):
        msg = EmailMessage()
        msg["From"] = self.mail["sender"]
        msg["To"] = recipient
        msg["Subject"] = subject
        msg.set_content(body)
        context = ssl.create_default_context()
        host, port = self.mail["host"], self.mail["port"]
        try:
            client = (smtplib.SMTP_SSL(host, port, timeout=7, context=context) if port == 465
                      else smtplib.SMTP(host, port, timeout=7))
            with client:
                if port == 587:
                    client.starttls(context=context)
                client.login(self.mail["username"], self.mail["password"])
                client.send_message(msg)
        except (OSError, smtplib.SMTPException):
            current_app.logger.warning("Wallpaper library transactional email could not be sent.")
            return False
        return True

    def sign_in(self):
        if request.method in ("GET", "HEAD"):
            buyer = self.buyer()
            if buyer:
                with self.db() as con:
                    account = con.execute(
                        "SELECT 1 FROM wl_accounts WHERE buyer=?",
                        (buyer,)
                    ).fetchone()
                if account:
                    return redirect(url_for(".library"))
            return self.render("sign_in", verify=False)
        address = normalize_email(request.form.get("email"))
        if not address:
            return self.render("sign_in", verify=False, error="Enter the email address used at checkout."), 400
        buyer = self.digest("buyer", address)
        # Only a real purchaser can trigger mail. Queue at most one message per minute per email.
        code = f"{secrets.randbelow(100_000_000):08}"
        proof = self.digest("code", f"{buyer}:{code}")
        now = int(time.time())
        with self.db() as con:
            con.execute("DELETE FROM wl_codes WHERE created < ?", (now - 600,))
            sent = con.execute("""
                INSERT INTO wl_codes (buyer,digest,created)
                SELECT ?,?,? WHERE EXISTS (SELECT 1 FROM wl_buyers WHERE buyer=?)
                   OR EXISTS (SELECT 1 FROM wl_accounts WHERE buyer=?)
                ON CONFLICT(buyer) DO UPDATE SET digest=excluded.digest,created=excluded.created,attempts=0
                WHERE wl_codes.created<=?
            """, (buyer, proof, now, buyer, buyer, now - 60)).rowcount
        if sent:
            if request.args.get("lang") == "es":
                subject = "Tu código de acceso a LaifuDreams"
                body = (f"Introduce este código en {self.public_url('/my-wallpapers/sign-in')}?lang=es: {code}\n"
                        "Caduca en 10 minutos. Si no lo solicitaste, puedes ignorar este correo.")
            else:
                subject = "Your LaifuDreams sign-in code"
                body = (f"Enter this code at {self.public_url('/my-wallpapers/sign-in')}: {code}\n"
                        "It expires in 10 minutes. You can ignore this email if you did not request it.")
            if not self.email(address, subject, body):
                with self.db() as con:
                    con.execute("DELETE FROM wl_codes WHERE buyer=? AND digest=?", (buyer, proof))
        return self.render("sign_in", verify=True, email=address)

    def verify(self):
        address = normalize_email(request.form.get("email"))
        code = request.form.get("code", "").strip()
        buyer = self.digest("buyer", address)
        verified = False
        if address and re.fullmatch(r"[0-9]{8}", code):
            now = int(time.time())
            proof = self.digest("code", f"{buyer}:{code}")
            with self.db() as con:
                con.execute("BEGIN IMMEDIATE")
                row = con.execute("""
                    SELECT digest FROM wl_codes WHERE buyer=? AND created>? AND attempts<5
                """, (buyer, now - 600)).fetchone()
                if row and hmac.compare_digest(row["digest"], proof):
                    con.execute("DELETE FROM wl_codes WHERE buyer=?", (buyer,))
                    con.execute("INSERT OR IGNORE INTO wl_accounts (buyer,email) VALUES (?,?)", (buyer, address))
                    verified = True
                elif row:
                    con.execute("UPDATE wl_codes SET attempts=attempts+1 WHERE buyer=?", (buyer,))
        if not verified:
            return self.render("sign_in", verify=True, email=address,
                               error="Check the code or request a new one."), 400
        session["wl_buyer"] = buyer
        session["wl_expires"] = int(time.time()) + 14 * 86400
        session.pop("csrf_token", None)
        return redirect(url_for(".library"))

    def buyer(self):
        if session.get("wl_expires", 0) > time.time():
            return session.get("wl_buyer", "")
        return ""

    def library(self):
        buyer = self.buyer()
        if not buyer:
            return redirect(url_for(".sign_in"))
        with self.db() as con:
            account = con.execute("SELECT * FROM wl_accounts WHERE buyer=?", (buyer,)).fetchone()
            if not account:
                return redirect(url_for(".sign_in"))
            has_pass = self.has_pass(con, buyer)
            packs = con.execute("""
                SELECT o.title, f.id, p.preview_filename FROM wl_offers o
                LEFT JOIN wl_files f ON f.product_key=o.product_key AND f.transaction_id=''
                LEFT JOIN products p ON p.id=o.product_id
                WHERE o.kind='pack' AND (
                    EXISTS (SELECT 1 FROM wl_active_purchases a WHERE a.buyer=? AND a.product_key=o.product_key)
                    OR (? AND o.pass_released=1 AND f.id IS NOT NULL)
                ) ORDER BY o.title
            """, (buyer, has_pass)).fetchall()
            custom = {}
            for row in con.execute("""
                SELECT a.transaction_id, o.title, f.id, f.filename
                FROM wl_active_purchases a JOIN wl_offers o USING(product_key)
                LEFT JOIN wl_files f ON f.product_key=a.product_key AND f.transaction_id=a.transaction_id
                WHERE a.buyer=? AND o.kind='custom' ORDER BY a.created_epoch DESC, a.transaction_id, f.filename
            """, (buyer,)):
                item = custom.setdefault((row["transaction_id"], row["title"]), [])
                if row["id"]:
                    item.append(row)
            pending = con.execute("""
                SELECT DISTINCT a.product_name FROM wl_active_purchases a LEFT JOIN wl_offers o USING(product_key)
                WHERE a.buyer=? AND o.product_key IS NULL ORDER BY a.product_name
            """, (buyer,)).fetchall()
        return self.render("index", account=account, has_pass=has_pass, packs=packs, custom=custom, pending=pending)

    def profile(self):
        buyer = self.buyer()
        if not buyer:
            return redirect(url_for(".sign_in"))
        name = request.form.get("display_name", "").strip()
        if len(name) > 40 or any(not char.isprintable() for char in name):
            flash("Choose a display name with up to 40 printable characters.")
        else:
            with self.db() as con:
                con.execute("UPDATE wl_accounts SET display_name=? WHERE buyer=?", (name, buyer))
            flash("Display name saved.")
        return redirect(url_for(".library"))

    def sign_out(self):
        session.pop("wl_buyer", None)
        session.pop("wl_expires", None)
        session.pop("csrf_token", None)
        return redirect(url_for(".sign_in"))

    @staticmethod
    def has_pass(con, buyer):
        return con.execute("""
            SELECT 1 FROM wl_active_purchases a JOIN wl_offers o USING(product_key)
            WHERE buyer=? AND o.kind='pass' LIMIT 1
        """, (buyer,)).fetchone() is not None

    def download(self, file_id):
        buyer = self.buyer()
        if not buyer or not re.fullmatch(r"[0-9a-f]{48}", file_id):
            abort(404)
        with self.db() as con:
            row = con.execute("""
                SELECT f.filename FROM wl_files f JOIN wl_offers o USING(product_key)
                WHERE f.id=? AND (
                    EXISTS (SELECT 1 FROM wl_active_purchases a WHERE a.buyer=? AND a.product_key=f.product_key
                        AND (o.kind='pack' OR a.transaction_id=f.transaction_id))
                    OR (o.kind='pack' AND o.pass_released=1 AND ?)
                )
            """, (file_id, buyer, self.has_pass(con, buyer))).fetchone()
        path = self.root / file_id
        if not row or path.is_symlink() or not path.is_file():
            abort(404)
        return send_file(path, as_attachment=True, download_name=row["filename"], max_age=0)

    def render(self, name, **values):
        title = "Wallpaper library admin" if name == "admin" else (
            "Mis fondos" if request.args.get("lang") == "es" else "My Wallpapers"
        )
        return render_template(f"wallpaper_library/{name}.html", robots_content="noindex,nofollow",
                               meta_title=f"{title} | LaifuDreams", **values)

    def admin(self):
        if request.method == "POST":
            action = request.form.get("action")
            try:
                if action == "add-offer":
                    self.add_offer()
                    flash("Payhip product connected.")
                elif action == "upload":
                    notice_sent = self.upload()
                    flash("Downloads saved.")
                    if notice_sent is not None:
                        flash("Customer notified." if notice_sent else "Customer notification could not be sent. Contact them from your order screen.")
                elif action == "link-order":
                    self.link_existing_order()
                    flash("Purchase linked. The buyer can sign in with their verified checkout email.")
                else:
                    abort(400)
            except (ValueError, OSError, zipfile.BadZipFile) as exc:
                flash(str(exc) if isinstance(exc, ValueError) else "The uploaded file could not be saved.")
            return redirect(url_for(".admin"))
        with self.db() as con:
            offers = con.execute("""
                SELECT o.*, p.published, COUNT(f.id) files FROM wl_offers o
                LEFT JOIN products p ON p.id=o.product_id LEFT JOIN wl_files f USING(product_key)
                GROUP BY o.product_key ORDER BY o.kind, o.title
            """).fetchall()
            products = con.execute("""
                SELECT p.id, p.title, p.price_cents FROM products p LEFT JOIN wl_offers o ON o.product_id=p.id
                WHERE o.product_id IS NULL AND TRIM(p.payhip_url)<>'' ORDER BY p.title
            """).fetchall()
            orders = con.execute("""
                SELECT a.transaction_id, a.product_key, o.title, COUNT(f.id) files
                FROM wl_active_purchases a JOIN wl_offers o USING(product_key)
                LEFT JOIN wl_files f ON f.product_key=a.product_key AND f.transaction_id=a.transaction_id
                WHERE o.kind='custom' GROUP BY a.transaction_id, a.product_key
                ORDER BY a.created_epoch DESC LIMIT 100
            """).fetchall()
        return self.render("admin", offers=offers, products=products, orders=orders)

    def add_offer(self):
        kind = request.form.get("kind")
        if kind not in {"pack", "pass", "custom"}:
            raise ValueError("Choose the purchase type.")
        product_id = request.form.get("product_id", type=int) if kind == "pack" else None
        in_pass = request.form.get("in_pass") == "1" and kind == "pack"
        with self.db() as con:
            con.execute("BEGIN IMMEDIATE")
            if kind == "pack":
                product = con.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
                if not product:
                    raise ValueError("Choose an existing catalog product.")
                if in_pass and product["price_cents"] != 399:
                    raise ValueError("Only standard $3.99 packs can be added to the pass.")
                title = product["title"]
                key = self.payhip_product_key(product["payhip_url"])
            else:
                title = request.form.get("title", "").strip()
                if not title or len(title) > 120 or not title.isprintable():
                    raise ValueError("Enter a product title of up to 120 characters.")
                key = self.payhip_product_key(request.form.get("payhip_url", ""))
            if not KEY.fullmatch(key):
                raise ValueError("Invalid Payhip product key.")
            if con.execute("SELECT 1 FROM wl_offers WHERE product_key=? OR product_id=?", (key, product_id)).fetchone():
                raise ValueError("That product is already connected.")
            released = bool(in_pass and product["published"])
            con.execute("INSERT INTO wl_offers VALUES (?,?,?,?,?,?)",
                        (key, kind, title, product_id, int(in_pass), int(released)))

    def link_existing_order(self):
        transaction = request.form.get("transaction_id", "").strip()
        email = normalize_email(request.form.get("email"))
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", transaction) or not email:
            raise ValueError("Enter the Payhip transaction ID and confirmed checkout email.")
        buyer = self.digest("buyer", email)
        with self.db() as con:
            con.execute("BEGIN IMMEDIATE")
            if not con.execute("SELECT 1 FROM payhip_orders WHERE transaction_id=? AND paid_seen=1",
                               (transaction,)).fetchone():
                raise ValueError("The paid order must already appear in LaifuDreams Sales.")
            prior = con.execute("SELECT buyer FROM wl_buyers WHERE transaction_id=?", (transaction,)).fetchone()
            if prior and prior["buyer"] != buyer:
                raise ValueError("That order is already linked to a different email.")
            self.record_buyer(con, transaction, email)

    def upload(self):
        key = request.form.get("product_key", "")
        transaction = request.form.get("transaction_id", "")
        uploads = [file for file in request.files.getlist("files") if file.filename]
        if not 1 <= len(uploads) <= 10:
            raise ValueError("Choose one to ten files.")
        with self.db() as con:
            offer = con.execute("SELECT * FROM wl_offers WHERE product_key=?", (key,)).fetchone()
        if not offer or offer["kind"] not in {"pack", "custom"}:
            raise ValueError("Choose a connected wallpaper product.")
        standard = offer["kind"] == "pack"
        if standard and (transaction or len(uploads) != 1):
            raise ValueError("Upload one ZIP for a standard pack.")
        if not standard and not transaction:
            raise ValueError("Choose a paid custom order.")
        written = []
        rows = []
        names = set()
        try:
            for upload in uploads:
                filename = secure_filename(upload.filename)
                extension = Path(filename).suffix.lower()
                allowed = {".zip"} if standard else {".zip", ".jpg", ".jpeg", ".png", ".webp"}
                if not filename or len(filename) > 150 or extension not in allowed or filename.casefold() in names:
                    raise ValueError("Use distinct filenames and allowed file types (ZIP, JPG, PNG, or WebP for custom orders).")
                names.add(filename.casefold())
                file_id = secrets.token_hex(24)
                path = self.root / file_id
                with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as output:
                    written.append(path)
                    upload.save(output)
                    output.flush()
                    os.fsync(output.fileno())
                size = path.stat().st_size
                if not size:
                    raise ValueError("Choose a nonempty file.")
                if extension == ".zip":
                    with zipfile.ZipFile(path) as archive:
                        if not any(not entry.is_dir() for entry in archive.infolist()):
                            raise ValueError("The ZIP contains no files.")
                else:
                    try:
                        with Image.open(path) as image:
                            expected = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}
                            if image.format != expected[extension]:
                                raise ValueError("The wallpaper format does not match its filename.")
                            image.verify()
                    except (OSError, Image.DecompressionBombError, SyntaxError) as exc:
                        raise ValueError("Choose a valid wallpaper image.") from exc
                rows.append((file_id, key, transaction, filename, size))
            prior = []
            recipient = None
            with self.db() as con:
                con.execute("BEGIN IMMEDIATE")
                if standard:
                    prior = [row["id"] for row in con.execute(
                        "SELECT id FROM wl_files WHERE product_key=? AND transaction_id=''", (key,))]
                    con.execute("DELETE FROM wl_files WHERE product_key=? AND transaction_id=''", (key,))
                else:
                    order = con.execute("""
                        SELECT COALESCE(c.email, b.custom_notice_email) AS email
                        FROM wl_active_purchases a LEFT JOIN wl_accounts c USING(buyer)
                        JOIN wl_buyers b USING(transaction_id)
                        WHERE a.transaction_id=? AND a.product_key=?
                    """, (transaction, key)).fetchone()
                    if not order:
                        raise ValueError("That paid custom order is unavailable.")
                    recipient = order["email"]
                    existing = con.execute("""
                        SELECT id, filename FROM wl_files WHERE product_key=? AND transaction_id=?
                    """, (key, transaction))
                    prior = [row["id"] for row in existing if row["filename"].casefold() in names]
                    con.executemany("DELETE FROM wl_files WHERE id=?", [(file_id,) for file_id in prior])
                con.executemany("INSERT INTO wl_files VALUES (?,?,?,?,?)", rows)
        except BaseException:
            for path in written:
                path.unlink(missing_ok=True)
            raise
        for old_id in prior:
            try:
                (self.root / old_id).unlink(missing_ok=True)
            except OSError:
                current_app.logger.warning("An older private wallpaper file could not be removed.")
        if recipient:
            return self.email(recipient, "Your custom LaifuDreams wallpapers are ready",
                              f"Your finished wallpapers are ready in My Wallpapers: "
                              f"{self.public_url('/my-wallpapers')}")
        return None if standard else False
