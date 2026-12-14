"""Private, owner-issued upload invitations for verified custom orders."""

from contextlib import closing, contextmanager
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import tempfile
import time

import click
from flask import Blueprint, abort, redirect, render_template, request, session, url_for
from PIL import Image, ImageOps
from werkzeug.exceptions import RequestEntityTooLarge


FILE_LIMIT = 3 * 1024 * 1024
REQUEST_LIMIT = 10 * 1024 * 1024
PHOTO_LIMIT = 3
MAX_PIXELS = 26_000_000
INVITE_TTL = 7 * 86400
STAGING_TTL = 14 * 86400
FORM_ENDPOINTS = {"pet_photos.access", "pet_photos.upload"}
SESSION_KEY = "pet_photo_grant"
ORDER_FORMAT = re.compile(r"[A-Za-z0-9_-]{1,100}")
CODE_FORMAT = re.compile(r"[A-Za-z0-9_-]{43}")
FORMATS = ("JPEG", "PNG", "WEBP")


def _private(path, directory=False):
    status = path.lstat()
    expected_type = stat.S_ISDIR if directory else stat.S_ISREG
    if status.st_uid != os.getuid() or status.st_mode & 0o077 or not expected_type(status.st_mode):
        raise OSError("Intake storage must be private and owned by the service account")


class PhotoDimensionsError(Exception):
    pass


def _clean_photo(upload):
    data = upload.stream.read(FILE_LIMIT + 1)
    if not data or len(data) > FILE_LIMIT:
        raise ValueError("Each photo must be 3 MB or smaller.")
    try:
        with Image.open(BytesIO(data), formats=FORMATS) as source:
            if source.width * source.height > MAX_PIXELS or getattr(source, "n_frames", 1) != 1:
                raise PhotoDimensionsError
            source.verify()
        with Image.open(BytesIO(data), formats=FORMATS) as source:
            image = ImageOps.exif_transpose(source)
            image.thumbnail((2600, 2600))
            # Use a fresh image so EXIF, location, comments and profiles never carry over.
            rgb = Image.new("RGB", image.size, "white")
            rgba = image.convert("RGBA")
            rgb.paste(rgba, mask=rgba.getchannel("A"))
            output = BytesIO()
            rgb.save(output, "JPEG", quality=88)
            return output.getvalue()
    except PhotoDimensionsError as exc:
        raise ValueError("Use still photos of up to 26 megapixels.") from exc
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise ValueError("Use a readable JPG, PNG or WebP photo.") from exc


class PetPhotos:
    def __init__(self, directory):
        self.root = directory
        self.database = directory / "intake.sqlite3"
        self.flag = directory / "enabled"

    def enabled(self):
        try:
            _private(self.root, directory=True)
            _private(self.flag)
            _private(self.database)
            return True
        except OSError:
            return False

    @contextmanager
    def connect(self):
        _private(self.root, directory=True)
        _private(self.database)
        with closing(sqlite3.connect(self.database, timeout=5)) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA secure_delete=ON")
            with connection:
                yield connection

    def enable(self):
        self.root.mkdir(mode=0o700, exist_ok=True)
        _private(self.root, directory=True)
        try:
            os.close(os.open(self.database, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS invitations (
                    order_ref TEXT PRIMARY KEY, digest TEXT UNIQUE,
                    expires INTEGER NOT NULL, uploaded INTEGER,
                    phone_model TEXT, notes TEXT, permission_time INTEGER
                );
                CREATE TABLE IF NOT EXISTS photos (
                    order_ref TEXT REFERENCES invitations(order_ref) ON DELETE CASCADE,
                    position INTEGER NOT NULL, jpeg BLOB NOT NULL,
                    PRIMARY KEY (order_ref, position)
                );
            """)
        try:
            os.close(os.open(self.flag, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            _private(self.flag)

    def active(self, digest):
        if not isinstance(digest, str):
            return False
        with self.connect() as db:
            return db.execute(
                "SELECT 1 FROM invitations WHERE digest=? AND expires>? AND uploaded IS NULL",
                (digest, int(time.time())),
            ).fetchone() is not None

    def invite(self, order):
        code = secrets.token_urlsafe(32)
        with self.connect() as db:
            result = db.execute("""
                INSERT INTO invitations (order_ref, digest, expires) VALUES (?, ?, ?)
                ON CONFLICT(order_ref) DO UPDATE SET digest=excluded.digest, expires=excluded.expires
                WHERE invitations.uploaded IS NULL
            """, (order, sha256(code.encode()).hexdigest(), int(time.time()) + INVITE_TTL))
            if not result.rowcount:
                raise click.ClickException("This order already has a submission. Use the support process.")
        return code

    def submit(self, digest, photos, phone_model, notes):
        now = int(time.time())
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            order = db.execute(
                "SELECT order_ref FROM invitations WHERE digest=? AND expires>? AND uploaded IS NULL",
                (digest, now),
            ).fetchone()
            if not order:
                return False
            db.executemany("INSERT INTO photos VALUES (?, ?, ?)", [
                (order[0], position, photo) for position, photo in enumerate(photos, start=1)
            ])
            db.execute("""
                UPDATE invitations SET uploaded=?, permission_time=?, phone_model=?, notes=?, digest=NULL
                WHERE order_ref=?
            """, (now, now, phone_model, notes, order[0]))
        from custom_orders import notify
        notify(order[0])
        return True

    def purge(self):
        now = int(time.time())
        with self.connect() as db:
            return db.execute("""
                DELETE FROM invitations WHERE (uploaded IS NULL AND expires<=?)
                OR (uploaded IS NOT NULL AND uploaded<=?)
            """, (now, now - STAGING_TTL)).rowcount


def register_pet_photos(app, public_url):
    inbox = PetPhotos(Path.home() / "Library" / "Application Support" / "LaifuDreams Private Intake")
    bp = Blueprint("pet_photos", __name__, url_prefix="/your-pet-dreams/photos")

    def page(stage, message="", status=200):
        return render_template("pet_photo_intake.html", stage=stage, message=message), status

    @bp.before_request
    def available():
        if not inbox.enabled():
            abort(404)

    @bp.after_request
    def private_headers(response):
        response.headers["Cache-Control"] = "private, no-store, max-age=0"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        return response

    @bp.errorhandler(400)
    @bp.errorhandler(403)
    @bp.errorhandler(404)
    def unavailable(error):
        return page("help", "This request could not be completed.", error.code)

    @bp.errorhandler(sqlite3.DatabaseError)
    @bp.errorhandler(OSError)
    def retry(_error):
        return page("help", "Uploads are temporarily unavailable. Try again shortly or contact us.", 503)

    @bp.errorhandler(RequestEntityTooLarge)
    def too_large(_error):
        stage = "upload" if request.endpoint == "pet_photos.upload" else "access"
        return page(stage, "The submission was too large. Check the limits below and try again.", 413)

    @bp.route("", methods=["GET"])
    def start():
        return page("access")

    @bp.post("/access")
    def access():
        code = request.form.get("code", "").strip()
        digest = sha256(code.encode()).hexdigest() if CODE_FORMAT.fullmatch(code) else ""
        session.pop(SESSION_KEY, None)
        if not inbox.active(digest):
            return page("access", "This code is invalid, expired or already used. Contact us for help.", 403)
        session[SESSION_KEY] = digest
        session.pop("pet_photo_received", None)
        return redirect(url_for(".upload"), code=303)

    @bp.route("/upload", methods=["GET", "POST"])
    def upload():
        digest = session.get(SESSION_KEY)
        if not inbox.active(digest):
            return redirect(url_for(".start"), code=303)
        if request.method in {"GET", "HEAD"}:
            return page("upload")
        photos = request.files.getlist("photos")
        permission = request.form.get("photo_permission")
        phone_model = request.form.get("phone_model", "").strip()
        notes = request.form.get("notes", "").strip()
        if not 1 <= len(photos) <= PHOTO_LIMIT or len(request.files) != 1:
            return page("upload", "Choose one to three photos.", 400)
        if permission != "yes":
            return page("upload", "Confirm permission to use your photos before sending them.", 400)
        if len(phone_model) > 80 or any(ord(c) < 32 or ord(c) == 127 for c in phone_model):
            return page("upload", "Enter a phone model using up to 80 characters.", 400)
        if len(notes) > 600 or any(ord(c) < 32 and c not in "\n\r\t" for c in notes):
            return page("upload", "Use up to 600 characters for pet and design notes.", 400)
        try:
            cleaned = [_clean_photo(photo) for photo in photos]
        except ValueError as exc:
            return page("upload", str(exc), 400)
        if not inbox.submit(digest, cleaned, phone_model, notes):
            return page("access", "This link is no longer available. Contact us for help.", 409)
        session.pop(SESSION_KEY, None)
        session["pet_photo_received"] = True
        return redirect(url_for(".received"), code=303)

    @bp.get("/received")
    def received():
        if not session.get("pet_photo_received"):
            return redirect(url_for(".start"), code=303)
        return page("received")

    # App-level guard runs before the existing CSRF hook reads a multipart body.
    def intake_limits():
        if request.endpoint not in FORM_ENDPOINTS or request.method != "POST":
            return
        if not inbox.enabled():
            abort(404)
        if request.endpoint == "pet_photos.upload" and not inbox.active(session.get(SESSION_KEY)):
            abort(403)
        request.max_content_length = REQUEST_LIMIT if request.endpoint.endswith(".upload") else 4096
        request.max_form_memory_size = 128 * 1024
        request.max_form_parts = 8

    @app.cli.group("pet-photos")
    def cli():
        """Manage paid custom-order uploads from the M1 service account."""

    @cli.command("enable")
    def enable():
        inbox.enable()
        click.echo("Intake enabled.")

    @cli.command("disable")
    def disable():
        inbox.flag.unlink(missing_ok=True)
        click.echo("Intake disabled. Previously received photos remain available for collection.")

    @cli.command("invite")
    @click.argument("order_reference")
    @click.option("--payment-verified", is_flag=True, help="Confirm a paid, eligible custom order in Payhip.")
    def invite(order_reference, payment_verified):
        if not inbox.enabled() or not payment_verified or not ORDER_FORMAT.fullmatch(order_reference):
            raise click.ClickException("Enable intake and verify an eligible paid order reference in Payhip.")
        code = inbox.invite(order_reference)
        click.echo("Send to the verified checkout email only.")
        click.echo(f"{public_url('/your-pet-dreams/photos')}#{code}")
        click.echo(f"Manual access code: {code}")

    @cli.command("status")
    def status():
        with inbox.connect() as db:
            for order, expires, uploaded in db.execute(
                "SELECT order_ref, expires, uploaded FROM invitations ORDER BY uploaded DESC, expires"
            ):
                deadline = uploaded + STAGING_TTL if uploaded is not None else expires
                stage = "received" if uploaded is not None else "invited"
                click.echo(f"{order}\t{stage}\t{time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(deadline))}")

    @cli.command("collect")
    @click.argument("order_reference")
    @click.argument("destination", type=click.Path(path_type=Path))
    def collect(order_reference, destination):
        """Copy the submission to a new private folder for the verified order."""
        destination = destination.expanduser()
        if not destination.is_absolute() or destination.resolve().is_relative_to(Path(app.root_path).resolve()):
            raise click.ClickException("Choose an absolute destination outside the application.")
        if destination.resolve().is_relative_to(inbox.root.resolve()):
            raise click.ClickException("Choose a destination outside intake staging.")
        _private(destination.parent, directory=True)
        with inbox.connect() as db:
            order = db.execute(
                "SELECT phone_model, permission_time, notes FROM invitations WHERE order_ref=? AND uploaded IS NOT NULL",
                (order_reference,),
            ).fetchone()
            photos = db.execute(
                "SELECT position, jpeg FROM photos WHERE order_ref=? ORDER BY position", (order_reference,),
            ).fetchall()
        if not order or not photos:
            raise click.ClickException("There is no photo submission for that reference.")
        if destination.exists() or destination.is_symlink():
            raise click.ClickException("The destination must be a new private folder.")
        with tempfile.TemporaryDirectory(prefix=".intake-", dir=destination.parent) as work:
            staging = Path(work) / "order"
            staging.mkdir(mode=0o700)
            for position, jpeg in photos:
                (staging / f"photo-{position}.jpg").write_bytes(jpeg)
            (staging / "order.txt").write_text(
                f"Payhip order: {order_reference}\nPhone model: {order[0] or 'Ask customer if needed'}\n"
                f"Processing consent recorded at: {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(order[1]))}\n"
                f"Pet and design notes: {order[2] or 'None provided'}\n",
                encoding="utf-8",
            )
            staging.rename(destination)
        click.echo("Verify the private copies, then run close to clear intake staging.")

    @cli.command("close")
    @click.argument("order_reference")
    def close(order_reference):
        """Revoke an invitation and delete its intake copies."""
        with inbox.connect() as db:
            removed = db.execute("DELETE FROM invitations WHERE order_ref=?", (order_reference,)).rowcount
        click.echo("Intake cleared." if removed else "No intake record found.")

    @cli.command("purge")
    def purge():
        click.echo(f"Expired intake records cleared: {inbox.purge()}")

    app.register_blueprint(bp)
    app.jinja_env.globals["pet_photo_intake_enabled"] = inbox.enabled
    return intake_limits
