from __future__ import annotations

import csv
import hashlib
import hmac
import io
import ipaddress
import json
import os
import re
import xml.etree.ElementTree as ET
import secrets
import shutil
import sqlite3
from decimal import Decimal, InvalidOperation
import time
import zipfile
from datetime import datetime, timedelta, timezone
from functools import wraps, lru_cache
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from flask import (
    Flask, abort, flash, g, redirect, render_template, request,
    send_from_directory, send_file, session, url_for, has_request_context
)
from PIL import Image, ImageOps
from werkzeug.security import check_password_hash

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
DB = DATA / "laifudreams.db"
PRODUCTS_DIR = BASE / "static" / "products"
PRODUCT_STAGING_DIR = DATA / "staging" / "product-previews"
PRODUCT_DELETE_RECOVERY_DIR = DATA / "recovery" / "product-deletes"
WALLPAPER_BUILD_ROOT = DATA / "wallpaper-builds"
WALLPAPER_BUILD_RETENTION_SECONDS = 14 * 24 * 60 * 60
WALLPAPER_BUILD_UPLOAD_MAX_BYTES = 40 * 1024 * 1024
WALLPAPER_MASTER_MAX_PIXELS = 80_000_000
ADMIN_HASH_FILE = DATA / "admin_password_hash.txt"
ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
PAYHIP_STORE_URL_RAW = os.environ.get("LAIFUDREAMS_PAYHIP_STORE_URL", "https://payhip.com/LaifuDreams").strip()
PAYHIP_ALLOWED_HOSTS_RAW = os.environ.get(
    "LAIFUDREAMS_PAYHIP_ALLOWED_HOSTS",
    "payhip.com,www.payhip.com,shop.laifudreams.com",
).strip()


def _persistent_secret() -> str:
    DATA.mkdir(parents=True, exist_ok=True)
    env = os.environ.get("LAIFUDREAMS_SECRET_KEY", "").strip()
    if env:
        return env
    secret_file = DATA / "SECRET_KEY"
    if secret_file.exists():
        value = secret_file.read_text().strip()
        if value:
            return value
    value = secrets.token_hex(32)
    secret_file.write_text(value + "\n")
    try:
        secret_file.chmod(0o600)
    except OSError:
        pass
    return value


app = Flask(__name__)
from scripts.privacy_backend import register_privacy
register_privacy(app, 'LaifuDreams', 'G-VX1LB8VQTS', '1744199226884297')
app.config.update(
    SECRET_KEY=_persistent_secret(),
    MAX_CONTENT_LENGTH=12 * 1024 * 1024,
    SESSION_COOKIE_SECURE=os.environ.get("LAIFUDREAMS_SECURE_COOKIES", "1").strip() == "1",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)


def public_url(path: str = "/") -> str:
    base = os.environ.get("LAIFUDREAMS_PUBLIC_BASE_URL", "https://laifudreams.com").strip().rstrip("/")
    if not base:
        base = "https://laifudreams.com"
    return base + ("/" if path == "/" else "/" + path.lstrip("/"))


@lru_cache(maxsize=32)
def _purpose_secret(purpose: str) -> str:
    """Derive an isolated signing/HMAC key from the persistent session secret.

    The root SECRET_KEY remains the Flask session key. Other unrelated features use
    domain-separated derived keys so a token/hash from one purpose cannot be reused
    as a valid token/hash for another purpose.
    """
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", purpose):
        raise ValueError("Invalid purpose key label.")
    root = str(app.config["SECRET_KEY"]).encode("utf-8")
    material = ("laifudreams-purpose-v1\0" + purpose).encode("utf-8")
    return hmac.new(root, material, hashlib.sha256).hexdigest()


def _configured_payhip_hosts() -> frozenset[str]:
    hosts: set[str] = set()
    for item in PAYHIP_ALLOWED_HOSTS_RAW.split(","):
        host = item.strip().lower().rstrip(".")
        if not host:
            continue
        if not re.fullmatch(r"[a-z0-9.-]+", host):
            raise RuntimeError("Invalid hostname in LAIFUDREAMS_PAYHIP_ALLOWED_HOSTS.")
        if host.startswith(".") or ".." in host:
            raise RuntimeError("Invalid hostname in LAIFUDREAMS_PAYHIP_ALLOWED_HOSTS.")
        hosts.add(host)
    if not hosts:
        raise RuntimeError("LAIFUDREAMS_PAYHIP_ALLOWED_HOSTS must contain at least one hostname.")
    return frozenset(hosts)


PAYHIP_ALLOWED_HOSTS = _configured_payhip_hosts()


def _validate_payhip_url(value: str, *, allow_blank: bool = True) -> str:
    raw = (value or "").strip()
    if not raw:
        if allow_blank:
            return ""
        raise ValueError("A Payhip URL is required.")

    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise ValueError("Payhip URL contains invalid control characters.")

    try:
        parts = urlsplit(raw)
        port = parts.port
    except (TypeError, ValueError) as exc:
        raise ValueError("Payhip URL is not valid.") from exc

    if parts.scheme.lower() != "https":
        raise ValueError("Payhip URL must use HTTPS.")

    host = (parts.hostname or "").lower().rstrip(".")
    if not host or host not in PAYHIP_ALLOWED_HOSTS:
        raise ValueError("Payhip URL must use an approved Payhip hostname.")

    if parts.username is not None or parts.password is not None:
        raise ValueError("Payhip URL must not contain embedded credentials.")

    if port not in (None, 443):
        raise ValueError("Payhip URL must use the standard HTTPS port.")

    return raw


def _safe_payhip_url(value: str) -> str:
    try:
        return _validate_payhip_url(value, allow_blank=True)
    except ValueError:
        return ""


def _payhip_checkout_destination(value: str, *, is_bundle: bool = False) -> str:
    """Use bundle pricing pages; upgrade ordinary products to direct checkout."""
    safe = _validate_payhip_url(value, allow_blank=False)
    if is_bundle:
        return safe
    parts = urlsplit(safe)
    path_parts = [part for part in parts.path.split("/") if part]
    if len(path_parts) == 2 and path_parts[0].lower() == "b":
        product_key = path_parts[1]
        if re.fullmatch(r"[A-Za-z0-9_-]+", product_key):
            return _validate_payhip_url(
                f"https://shop.laifudreams.com/buy?link={product_key}",
                allow_blank=False,
            )
    return safe


PAYHIP_STORE_URL = _validate_payhip_url(PAYHIP_STORE_URL_RAW, allow_blank=False)


class StoreConnection(sqlite3.Connection):
    def __exit__(self, *args):
        try:
            return super().__exit__(*args)
        finally:
            self.close()


def db(*, timeout: float = 5) -> StoreConnection:
    con = sqlite3.connect(DB, timeout=timeout, factory=StoreConnection)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    # Keep SQLite's lock wait explicit and aligned with the connection timeout.
    # R1.1 analytics uses timeout=0.05 (50 ms); normal storefront/admin work keeps
    # the existing 5-second ceiling. WAL is configured once by the R1.2 installer.
    con.execute(f"PRAGMA busy_timeout={max(0, int(timeout * 1000))}")
    return con


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# LaifuDreams B3: merchandising helpers. "New" is intentionally automatic so
# products do not require another persistent flag that can become stale.
NEW_PRODUCT_DAYS = 30


def is_new_product(created_at: str) -> bool:
    raw = (created_at or "").strip()
    if not raw:
        return False
    try:
        created = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return False
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    else:
        created = created.astimezone(timezone.utc)
    age = datetime.now(timezone.utc) - created
    return timedelta(0) <= age < timedelta(days=NEW_PRODUCT_DAYS)


def slugify(value: str) -> str:
    value = (value or "").strip().lower()
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value or "product"


ANALYTICS_RECORDING_ENABLED = False
ANALYTICS_RAW_RETENTION_DAYS = 14
ANALYTICS_REFERRER_RETENTION_DAYS = 90
ANALYTICS_DAILY_RETENTION_DAYS = None  # long-term anonymous daily totals
ANALYTICS_RESPECT_DNT = True
ANALYTICS_RESPECT_GPC = True
ANALYTICS_BOT_TOKENS = (
    "bot", "spider", "crawler", "slurp", "bingpreview", "facebookexternalhit",
    "twitterbot", "discordbot", "whatsapp", "telegrambot", "headless", "phantomjs",
    "selenium", "playwright", "puppeteer", "curl/", "wget/", "python-requests",
)
























def _payhip_product_signature(product_id: int, destination: str) -> str:
    material = f"{product_id}\0{destination}".encode("utf-8")
    return hmac.new(
        _purpose_secret("payhip-outbound").encode("utf-8"),
        material,
        hashlib.sha256,
    ).hexdigest()


def _payhip_product_outbound_url(product_id: int, destination: str) -> str:
    safe_destination = _validate_payhip_url(destination, allow_blank=False)
    return url_for(
        "payhip_product_outbound",
        product_id=product_id,
        destination=safe_destination,
        signature=_payhip_product_signature(product_id, safe_destination),
    )


EXPECTED_SCHEMA_MIGRATIONS = (
    (1, "catalog_baseline"),
    (2, "admin_login_throttle"),
    (3, "analytics_foundation"),
    (4, "payhip_click_tracking"),
    (5, "analytics_dashboard_semantics"),
    (6, "contact_requests"),
    (7, "product_slug_history"),
    (8, "category_management"),
    (9, "payhip_sales"),
    (10, "bundle_management"),
    (11, "campaign_arrivals"),
)


def _read_schema_migrations() -> tuple[tuple[int, str], ...]:
    if not DB.is_file():
        raise RuntimeError(
            "LaifuDreams database is missing. "
            "Run scripts/migrate_laifudreams.py migrate before starting the web app."
        )

    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5)
    try:
        table = con.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type='table' AND name='schema_migrations'"
        ).fetchone()
        if not table:
            raise RuntimeError(
                "LaifuDreams schema is unversioned. "
                "Run scripts/migrate_laifudreams.py migrate before starting the web app."
            )
        rows = tuple(
            (int(version), str(name))
            for version, name in con.execute(
                "SELECT version,name FROM schema_migrations ORDER BY version"
            ).fetchall()
        )

        required_tables = {
            "categories",
            "products",
            "admin_login_failures",
            "schema_migrations",
            "analytics_events",
            "analytics_daily",
            "analytics_product_daily",
            "analytics_referrer_daily",
            "analytics_campaign_daily",
            "contact_requests",
            "payhip_orders", "payhip_order_items", "payhip_sales_events",
            "product_slug_history",
            "bundle_members",
        }
        actual_tables = {
            row[0]
            for row in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        missing = sorted(required_tables - actual_tables)
        if missing:
            raise RuntimeError(
                "LaifuDreams schema is incomplete; missing table(s): "
                + ", ".join(missing)
            )

        campaign_columns = {
            "analytics_events": {"utm_source", "utm_medium", "utm_campaign"},
            "analytics_campaign_daily": {"day", "utm_source", "utm_medium", "utm_campaign", "views", "visitor_days"},
        }
        for table, expected in campaign_columns.items():
            actual = {row[1] for row in con.execute(f"PRAGMA table_info({table})")}
            if not expected.issubset(actual):
                raise RuntimeError("Campaign schema is incomplete: " + table)

        # Verify the sales schema before accepting orders.
        sales_columns = {'payhip_orders': ['transaction_id', 'currency', 'price_cents', 'created_epoch', 'paid_seen', 'first_received', 'last_received'], 'payhip_order_items': ['transaction_id', 'product_key', 'product_name', 'quantity'], 'payhip_sales_events': ['event_key', 'transaction_id', 'kind', 'event_epoch', 'amount_cents', 'received_at']}
        for table, expected in sales_columns.items():
            actual = {row[1] for row in con.execute(f"PRAGMA table_info({table})")}
            if not set(expected).issubset(actual):
                raise RuntimeError("Sales schema is incomplete: " + table)

        required_indexes = {
            "idx_products_category",
            "idx_products_featured",
            "idx_admin_login_failures_client_time",
            "idx_analytics_events_day_type",
            "idx_analytics_events_product_day",
            "idx_contact_requests_client_time",
            "idx_contact_requests_read_time",
            "idx_product_slug_history_product",
            "idx_categories_visibility_order",
            "idx_payhip_orders_created", "idx_payhip_events_order",
            "idx_bundle_members_member",
        }
        actual_indexes = {
            row[0]
            for row in con.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            ).fetchall()
        }
        missing_indexes = sorted(required_indexes - actual_indexes)
        if missing_indexes:
            raise RuntimeError(
                "LaifuDreams schema is incomplete; missing index(es): "
                + ", ".join(missing_indexes)
            )
        for table_name in ("analytics_daily", "analytics_product_daily"):
            columns = {
                str(row[1])
                for row in con.execute(f"PRAGMA table_info({table_name})").fetchall()
            }
            if "payhip_clicks" not in columns:
                raise RuntimeError(
                    "LaifuDreams schema is incomplete; missing column: "
                    f"{table_name}.payhip_clicks"
                )
        category_columns = {
            str(row[1])
            for row in con.execute("PRAGMA table_info(categories)").fetchall()
        }
        if "visible" not in category_columns:
            raise RuntimeError(
                "LaifuDreams schema is incomplete; missing column: categories.visible"
            )
        if con.execute(
            "SELECT 1 FROM categories WHERE visible NOT IN (0,1) LIMIT 1"
        ).fetchone():
            raise RuntimeError(
                "LaifuDreams schema is invalid; categories.visible contains an invalid value"
            )
        history_columns = {
            str(row[1])
            for row in con.execute("PRAGMA table_info(product_slug_history)").fetchall()
        }
        if not {"old_slug", "product_id", "created_at"}.issubset(history_columns):
            raise RuntimeError(
                "LaifuDreams schema is incomplete; product_slug_history columns are missing"
            )
        if con.execute(
            "SELECT 1 FROM product_slug_history h JOIN products p ON p.slug=h.old_slug LIMIT 1"
        ).fetchone():
            raise RuntimeError(
                "LaifuDreams schema is invalid; a historical product slug overlaps a current slug"
            )
        return rows
    finally:
        con.close()


def _require_current_schema() -> None:
    rows = _read_schema_migrations()
    if rows != EXPECTED_SCHEMA_MIGRATIONS:
        current = rows[-1][0] if rows else 0
        expected = EXPECTED_SCHEMA_MIGRATIONS[-1][0]
        raise RuntimeError(
            f"LaifuDreams schema version mismatch: current={current}, expected={expected}. "
            "Run scripts/migrate_laifudreams.py migrate before starting the web app."
        )


def csrf_token() -> str:
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(24)
        session["csrf_token"] = token
    return token


app.jinja_env.globals["csrf_token"] = csrf_token
app.jinja_env.globals["payhip_store_url"] = PAYHIP_STORE_URL
app.jinja_env.globals["is_new_product"] = is_new_product
app.jinja_env.globals["public_url"] = public_url


@app.before_request
def _assign_request_id():
    g.request_id = secrets.token_hex(12)


# Disposable derivatives of existing public previews; originals are untouched.
RESPONSIVE_PREVIEW_WIDTHS = (320, 640, 960, 1440)
RESPONSIVE_PREVIEW_CACHE = DATA / "cache" / "responsive-previews"


def _preview_source(filename):
    name = str(filename or "")
    if not name or Path(name).name != name or "\\" in name or name.startswith("."):
        raise ValueError("Invalid preview name")
    if Path(name).suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise ValueError("Unsupported preview")
    path = PRODUCTS_DIR / name
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(PRODUCTS_DIR.resolve()):
        raise ValueError("Preview unavailable")
    stat = path.stat()
    return path, stat.st_mtime_ns, stat.st_size


@lru_cache(maxsize=512)
def _preview_dimensions(filename, modified_ns, byte_size):
    path, _, _ = _preview_source(filename)
    with Image.open(path) as image:
        width, height = image.size
        if width < 1 or height < 1 or width * height > 50000000:
            raise ValueError("Preview dimensions outside safe bounds")
        orientation = image.getexif().get(274, 1)
        return (height, width) if orientation in (5, 6, 7, 8) else (width, height)


def responsive_preview(filename):
    """Jinja attributes for small preview delivery, with an original-file fallback."""
    original = url_for("static", filename="products/" + str(filename or ""))
    result = {"src": original, "srcset": "", "width": 360, "height": 450}
    try:
        _, modified, length = _preview_source(filename)
        width, height = _preview_dimensions(filename, modified, length)
        choices = [(size, url_for("static", filename="products/" + filename, w=size))
                   for size in RESPONSIVE_PREVIEW_WIDTHS if size < width]
        choices.append((width, original))
        result.update(width=width, height=height,
                      srcset=", ".join(f"{url} {size}w" for size, url in choices))
        result["src"] = next((url for size, url in choices if size >= min(640, width)), original)
    except (OSError, ValueError, Image.DecompressionBombError):
        pass
    return result


app.jinja_env.globals["responsive_preview"] = responsive_preview


@app.before_request
def _serve_responsive_preview():
    if request.endpoint != "static" or request.method not in ("GET", "HEAD"):
        return None
    filename = str((request.view_args or {}).get("filename", ""))
    logo = filename == "brand/apple-touch-icon.png"
    if (not filename.startswith("products/") and not logo) or "w" not in request.args:
        return None
    allowed_widths = (48, 96, 144) if logo else RESPONSIVE_PREVIEW_WIDTHS
    values = request.args.getlist("w")
    if len(values) != 1 or values[0] not in {str(w) for w in allowed_widths}:
        abort(400)
    try:
        if logo:
            source = BASE / "static" / "brand" / "apple-touch-icon.png"
            if source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to((BASE / "static" / "brand").resolve()):
                raise ValueError("Logo unavailable")
            stat = source.stat()
            modified, length = stat.st_mtime_ns, stat.st_size
        else:
            source, modified, length = _preview_source(filename[len("products/"):])
    except (OSError, ValueError):
        abort(404)
    width = int(values[0])
    # Versioned cache keys account for source replacement without rewriting it.
    key = hashlib.sha256(f"v2|{filename}|{modified}|{length}|{width}".encode()).hexdigest()
    cached = RESPONSIVE_PREVIEW_CACHE / (key + ".webp")
    temp_path = None
    try:
        if not RESPONSIVE_PREVIEW_CACHE.resolve().is_relative_to(DATA.resolve()):
            raise ValueError("Invalid cache directory")
        _ensure_private_dir(RESPONSIVE_PREVIEW_CACHE)
        if cached.is_symlink():
            raise ValueError("Invalid cache entry")
        if not cached.is_file():
            with Image.open(source) as image:
                if image.width * image.height > 50000000:
                    raise ValueError("Preview too large")
                image = ImageOps.exif_transpose(image)
                image.thumbnail((width, image.height), Image.Resampling.LANCZOS)
                if image.mode not in ("RGB", "RGBA"):
                    image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
                temp_path = RESPONSIVE_PREVIEW_CACHE / (key + "-" + secrets.token_hex(8) + ".tmp")
                image.save(temp_path, "WEBP", quality=78, method=4)
            os.replace(temp_path, cached)
        response = send_file(cached, mimetype="image/webp", conditional=True)
        response.headers["X-LaifuDreams-Preview"] = "responsive"
        return response
    except (OSError, ValueError, Image.DecompressionBombError):
        # A full disk/unavailable cache must not break an existing preview.
        if temp_path:
            _discard_file(temp_path)
        response = send_file(source, conditional=True)
        response._preview_cache_failed = True
        return response


def _public_static_cache_seconds(response):
    """Cache only successful public asset routes; never private preview routes."""
    # Cache the allowlisted public Journal and quiz assets.
    public_styles_and_scripts = {
        # Growth V3.1 verified public WebP assets
        ('static', 'performance-v3/puppy-heart-logo-256-e082acbe53b0b281.webp'): {"image/webp"},
        ('static', 'performance-v3/reference-480-c3a4b7d47bf5b86a.webp'): {"image/webp"},
        ('static', 'performance-v3/reference-768-3e997c26f90a449d.webp'): {"image/webp"},
        ('static', 'performance-v3/solo-star-bernie-device-pack-480-9a47bf4d2745821b.webp'): {"image/webp"},
        ('static', 'performance-v3/solo-star-bernie-device-pack-768-1740e9e8acd56d3f.webp'): {"image/webp"},
        ('static', 'performance-v3/solo-star-bernie-real-480-5945d0e081a52745.webp'): {"image/webp"},
        ('static', 'performance-v3/wallpaper-480-a7fe11c4ed1d2cbe.webp'): {"image/webp"},
        ('static', 'performance-v3/wallpaper-768-57214315541c127f.webp'): {"image/webp"},
        ('static', 'performance-v3/whole-mood-bernie-device-pack-480-73ff7b2dd9fd520e.webp'): {"image/webp"},
        ('static', 'performance-v3/whole-mood-bernie-device-pack-768-4371260355625a0b.webp'): {"image/webp"},
        ("laifu_journal.static", "journal.css"): {"text/css"},
        ("static", "pet-lock-screen-quiz.css"): {"text/css"},
        ("static", "pet-lock-screen-quiz.js"): {"text/javascript", "application/javascript"},
        ("static", "pet-lock-screen-quiz.86f3b80f73d3.min.css"): {"text/css"},
        ("static", "pet-lock-screen-quiz.976d27624cb7.min.js"): {"text/javascript", "application/javascript"},
    }
    asset = (request.endpoint, (request.view_args or {}).get("filename"))
    allowed_types = public_styles_and_scripts.get(asset)
    if (
        allowed_types
        and request.method in ("GET", "HEAD")
        and response.status_code in (200, 206, 304)
        and (response.status_code == 304 or response.mimetype in allowed_types)
        and not response.headers.get("Set-Cookie")
        and not request.headers.get("Authorization")
    ):
        return 3600
    if getattr(response, "_preview_cache_failed", False):
        return None
    if request.endpoint != "static" or request.method not in ("GET", "HEAD"):
        return None
    if response.status_code not in (200, 206, 304):
        return None
    filename = str((request.view_args or {}).get("filename", ""))
    parts = filename.split("/")
    if len(parts) < 2 or parts[0] not in {"css", "js", "brand", "products", "ruxpin-spotlight", "home-card-thumbnails"}:
        return None
    if "\\" in filename or any(not part or part.startswith(".") for part in parts):
        return None
    suffix = Path(filename).suffix.lower()
    allowed = {
        "css": {".css"}, "js": {".js"},
        "brand": {".png", ".jpg", ".jpeg", ".webp", ".ico", ".svg", ".webmanifest"},
        "products": {".png", ".jpg", ".jpeg", ".webp"},
        "ruxpin-spotlight": {".png", ".jpg", ".jpeg", ".webp"},
        "home-card-thumbnails": {".png", ".jpg", ".jpeg", ".webp"},
    }
    if suffix not in allowed[parts[0]]:
        return None
    # Previews get a new filename when replaced. Keep a bounded one-day TTL;
    # mutable CSS, JS and branding revalidate after one hour.
    return 86400 if parts[0] in {"products", "home-card-thumbnails"} else 3600


def _public_crawler_request():
    """Only the two public machine-readable routes; no forms or click events."""
    return request.endpoint in {"sitemap", "robots_txt", "pinterest_feed", "ads_txt"} and request.method in {"GET", "HEAD"}


@app.after_request
def _security_headers(response):
    response.headers["X-Request-ID"] = getattr(g, "request_id", secrets.token_hex(12))
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    # R1.5: enforce HTTPS at the application layer as defense in depth behind Cloudflare.
    response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; base-uri 'self'; form-action 'self' https://812f3ac9.sibforms.com; frame-ancestors 'none'; object-src 'none'; script-src 'self' https://sibforms.com https://www.google.com/recaptcha/ https://www.gstatic.com/recaptcha/ https://connect.facebook.net; script-src-attr 'none'; style-src 'self'; style-src-attr 'none'; img-src 'self' https://builtbyindies.com/badge/6d608a38-55ba-4665-9165-8fba92c60c94.svg https://sitepatent.com/api/badge https://codetrendy.com/api/badge data: https://www.facebook.com https://i.ytimg.com https://mediapronet.com/api/badge https://domainrating.app/badge/laifudreams.com.svg; font-src 'self'; connect-src 'self' https://812f3ac9.sibforms.com https://sibforms.com https://www.google.com/recaptcha/ https://www.facebook.com; frame-src https://www.google.com/recaptcha/ https://recaptcha.google.com/recaptcha/ https://www.youtube-nocookie.com; manifest-src 'self'; media-src 'self'; worker-src 'self'",
    )
    asset_seconds = _public_static_cache_seconds(response)
    if asset_seconds is not None:
        response.headers["Cache-Control"] = f"public, max-age={asset_seconds}"
        response.headers.pop("Expires", None)
    elif (
        _public_crawler_request() and response.status_code == 200
        and not request.headers.get("Cookie")
        and not request.headers.get("Authorization")
        and not response.headers.get("Set-Cookie")
    ):
        response.headers["Cache-Control"] = "public, max-age=300"
        response.headers.pop("Expires", None)
    else:
        # HTML includes per-session forms; redirects record click events. Keep
        # dynamic responses and errors out of shared/browser caches.
        response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@app.before_request
def _ensure_csrf():
    # LD-GROWTH-V3-4D: bounded upload only for the authenticated preview/delivery manager.
    _preview_beta_limits()
    _preview_studio_v37a_result = _preview_studio_v37a_limits()
    if _preview_studio_v37a_result is not None:
        return _preview_studio_v37a_result
    if request.endpoint == "my_pet_dream_preview_v34c2.manage" and request.method == "POST" and session.get("laifudreams_admin"):
        request.max_content_length = 34 * 1024 * 1024
    _pet_photo_intake_limits()
    if request.endpoint == "wallpaper_library.admin" and request.method == "POST":
        if not session.get("laifudreams_admin"):
            return redirect(url_for("admin_login", next=request.path))
        request.max_content_length = _wallpaper_library_upload_limit
    if request.endpoint == "payhip_sales_webhook" and request.method == "POST":
        request.max_content_length = 65536
        return
    if request.endpoint in {"admin_wallpaper_builder", "admin_pack_workflow"} and request.method == "POST":
        # A1.2 masters can be materially larger than storefront preview uploads.
        # Keep the larger allowance scoped to this authenticated admin workflow.
        request.max_content_length = WALLPAPER_BUILD_UPLOAD_MAX_BYTES
    # Static GET/HEAD requests serve public files and never process a form.
    # Avoid session creation so CDN responses do not carry Set-Cookie.
    if (request.endpoint == "static" and request.method in ("GET", "HEAD")) or _public_crawler_request():
        return
    csrf_token()
    if request.method == "POST":
        supplied = request.headers.get("X-CSRF-Token", "") if request.endpoint == "dreams_meta_event" else request.form.get("csrf_token", "")
        if not supplied or not secrets.compare_digest(supplied, session.get("csrf_token", "")):
            abort(400)


@app.context_processor
def inject_globals():
    # Category navigation follows publication and Admin category visibility.
    # Failed DB access must not recursively prevent the error template rendering.
    try:
        with db() as c:
            navigation_categories = c.execute("""
                SELECT c.name, c.slug FROM categories c
                WHERE c.visible=1 AND EXISTS (
                    SELECT 1 FROM products p
                    WHERE p.category_id=c.id AND p.published=1
                )
                ORDER BY c.sort_order, c.name, c.id
            """).fetchall()
    except sqlite3.DatabaseError:
        navigation_categories = []
    return {"brand_name": "LaifuDreams", "navigation_categories": navigation_categories}


def _price(cents: int) -> str:
    return f"${cents / 100:.2f}"


app.jinja_env.filters["money"] = _price


def admin_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not session.get("laifudreams_admin"):
            return redirect(url_for("admin_login", next=request.path))
        return fn(*args, **kwargs)
    return wrapped


ANALYTICS_DASHBOARD_RANGES = {
    "today": ("Today", 1),
    "7": ("7 days", 7),
    "30": ("30 days", 30),
    "90": ("90 days", 90),
    "all": ("All time", None),
}




def _safe_next(value: str | None, default: str = "/admin") -> str:
    if not value:
        return default
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc or not value.startswith("/"):
        return default
    return value


def _admin_hash() -> str:
    if not ADMIN_HASH_FILE.exists():
        return ""
    return ADMIN_HASH_FILE.read_text().strip()


ADMIN_LOGIN_WINDOW_SECONDS = 15 * 60
ADMIN_LOGIN_MAX_FAILURES = 5


def _admin_login_client_key() -> str:
    remote = (request.remote_addr or "").strip()
    source = remote or "unknown"

    # The production app is bound to loopback behind Cloudflare. Only trust
    # Cloudflare's client-address header when the immediate peer is loopback;
    # never accept that header from an arbitrary direct client.
    if remote in {"127.0.0.1", "::1"}:
        cloudflare_ip = (request.headers.get("CF-Connecting-IP") or "").strip()
        if cloudflare_ip:
            source = cloudflare_ip

    key = _purpose_secret("admin-login-client").encode("utf-8")
    return hmac.new(key, source.encode("utf-8"), hashlib.sha256).hexdigest()


def _prune_admin_login_failures(connection, now: float) -> None:
    connection.execute(
        "DELETE FROM admin_login_failures WHERE created_at<?",
        (now - ADMIN_LOGIN_WINDOW_SECONDS,),
    )


def _admin_login_failure_count(client_key: str) -> int:
    now = time.time()
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        _prune_admin_login_failures(c, now)
        count = c.execute(
            "SELECT COUNT(*) FROM admin_login_failures WHERE client_key=?",
            (client_key,),
        ).fetchone()[0]
        c.commit()
    return int(count)


def _record_admin_login_failure(client_key: str) -> int:
    now = time.time()
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        _prune_admin_login_failures(c, now)
        c.execute(
            "INSERT INTO admin_login_failures(client_key,created_at) VALUES(?,?)",
            (client_key, now),
        )
        count = c.execute(
            "SELECT COUNT(*) FROM admin_login_failures WHERE client_key=?",
            (client_key,),
        ).fetchone()[0]
        c.commit()
    return int(count)


def _clear_admin_login_failures(client_key: str) -> None:
    with db() as c:
        c.execute("DELETE FROM admin_login_failures WHERE client_key=?", (client_key,))
        c.commit()



CONTACT_RATE_LIMIT_WINDOW_SECONDS = 60 * 60
CONTACT_RATE_LIMIT_MAX_SUBMISSIONS = 5
CONTACT_FORM_MIN_SECONDS = 2
CONTACT_FORM_MAX_AGE_SECONDS = 24 * 60 * 60


def _contact_client_key() -> str:
    remote = (request.remote_addr or "").strip()
    source = remote or "unknown"

    # Production is loopback-bound behind Cloudflare. Only accept the
    # connecting-IP header from that local reverse-proxy path.
    if remote in {"127.0.0.1", "::1"}:
        cloudflare_ip = (request.headers.get("CF-Connecting-IP") or "").strip()
        if cloudflare_ip:
            try:
                source = str(ipaddress.ip_address(cloudflare_ip))
            except ValueError:
                source = remote or "unknown"
    else:
        try:
            source = str(ipaddress.ip_address(source))
        except ValueError:
            source = "unknown"

    key = _purpose_secret("contact-client").encode("utf-8")
    return hmac.new(key, ("contact\0" + source).encode("utf-8"), hashlib.sha256).hexdigest()


def _contact_form_guard(issued_at: int | None = None) -> str:
    issued = int(time.time() if issued_at is None else issued_at)
    material = f"contact-form\0{issued}".encode("utf-8")
    signature = hmac.new(
        _purpose_secret("contact-form").encode("utf-8"),
        material,
        hashlib.sha256,
    ).hexdigest()
    return f"{issued}.{signature}"


def _contact_form_guard_valid(value: str) -> bool:
    try:
        issued_text, supplied = (value or "").split(".", 1)
        issued = int(issued_text)
    except (TypeError, ValueError):
        return False
    expected = _contact_form_guard(issued).split(".", 1)[1]
    if not secrets.compare_digest(supplied, expected):
        return False
    age = time.time() - issued
    return CONTACT_FORM_MIN_SECONDS <= age <= CONTACT_FORM_MAX_AGE_SECONDS


def _bounded_contact_text(form, field: str, label: str, max_length: int, *, required: bool = False) -> str:
    value = (form.get(field) or "").strip()
    if required and not value:
        raise ValueError(f"{label} is required.")
    if len(value) > max_length:
        raise ValueError(f"{label} is too long (maximum {max_length} characters).")
    return value


def _contact_form_values(form) -> dict:
    request_type = (form.get("request_type") or "support").strip().lower()
    if request_type not in {"support", "wallpaper"}:
        raise ValueError("Choose a valid request type.")

    name = _bounded_contact_text(form, "name", "Name", 80)
    email = _bounded_contact_text(form, "email", "Email", 254).lower()
    subject = _bounded_contact_text(form, "subject", "Subject", 120, required=True)
    breed_theme = _bounded_contact_text(form, "breed_theme", "Breed or theme", 120)
    message = _bounded_contact_text(form, "message", "Message", 4000, required=True)

    if request_type == "support" and not email:
        raise ValueError("Enter your email address so we can reply to your support question.")
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ValueError("Enter a valid email address. Email is optional only for wallpaper requests.")
    if request_type == "wallpaper" and not breed_theme:
        raise ValueError("Breed or theme is required for a wallpaper request.")

    return {
        "request_type": request_type,
        "name": name,
        "email": email,
        "subject": subject,
        "breed_theme": breed_theme,
        "message": message,
    }

def _unique_slug(connection, title: str, product_id: int | None = None) -> str:
    base = slugify(title)
    slug = base
    n = 2
    while True:
        if product_id:
            current = connection.execute(
                "SELECT id FROM products WHERE slug=? AND id<>?", (slug, product_id)
            ).fetchone()
        else:
            current = connection.execute(
                "SELECT id FROM products WHERE slug=?", (slug,)
            ).fetchone()
        historical = connection.execute(
            "SELECT product_id FROM product_slug_history WHERE old_slug=?", (slug,)
        ).fetchone()
        if not current and not historical:
            return slug
        slug = f"{base}-{n}"
        n += 1


def _ensure_private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    try:
        path.chmod(0o700)
    except OSError:
        pass


def _discard_file(path: Path | None) -> None:
    if not path:
        return
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        pass


def _stage_preview(file_storage, *, jpeg_only=False) -> Path:
    filename = (file_storage.filename or "").strip()
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValueError("Preview must be JPG, PNG, or WebP.")

    _ensure_private_dir(PRODUCT_STAGING_DIR)
    staged_path = PRODUCT_STAGING_DIR / f"{secrets.token_hex(16)}.webp"

    try:
        image = Image.open(file_storage.stream)
        if jpeg_only and image.format != "JPEG":
            raise ValueError("The wallpaper set preview must be a JPEG image.")
        image = ImageOps.exif_transpose(image)
        image.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
        if image.mode not in ("RGB", "RGBA"):
            image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
        image.save(staged_path, "WEBP", quality=88, method=6)

        with Image.open(staged_path) as check:
            check.verify()

        return staged_path
    except Exception as exc:
        _discard_file(staged_path)
        if jpeg_only:
            raise ValueError("Upload a valid JPG or JPEG for the wallpaper set preview.") from exc
        raise ValueError("That image could not be processed.") from exc


def _stage_wallpaper_set_preview():
    upload = request.files.get("wallpaper_set_preview")
    if upload and upload.filename:
        if request.form.get("remove_wallpaper_set_preview"):
            raise ValueError("Choose either a replacement or removal for the wallpaper set preview.")
        if Path(upload.filename).suffix.lower() not in {".jpg", ".jpeg"}:
            raise ValueError("The wallpaper set preview must be a JPG or JPEG.")
        return _stage_preview(upload, jpeg_only=True)
    return None


def _install_staged_preview(staged_path: Path, product_slug: str) -> tuple[str, Path]:
    PRODUCTS_DIR.mkdir(parents=True, exist_ok=True)
    out_name = f"{product_slug}-{secrets.token_hex(4)}.webp"
    out_path = PRODUCTS_DIR / out_name

    if out_path.exists():
        raise RuntimeError("Generated preview destination already exists.")

    os.replace(staged_path, out_path)
    return out_name, out_path


def _create_product_delete_recovery(product, slug_history=()) -> Path:
    _ensure_private_dir(PRODUCT_DELETE_RECOVERY_DIR)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    token = secrets.token_hex(4)
    temp_dir = PRODUCT_DELETE_RECOVERY_DIR / f".tmp-{stamp}-product-{product['id']}-{token}"
    final_dir = PRODUCT_DELETE_RECOVERY_DIR / f"{stamp}-product-{product['id']}-{token}"

    temp_dir.mkdir(mode=0o700)
    try:
        product_data = {key: product[key] for key in product.keys()}
        (temp_dir / "product.json").write_text(
            json.dumps(product_data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        slug_history_data = [
            {key: row[key] for key in row.keys()} if hasattr(row, "keys") else dict(row)
            for row in slug_history
        ]
        (temp_dir / "slug_history.json").write_text(
            json.dumps(slug_history_data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        preview_name = (product["preview_filename"] or "").strip()
        preview_copied = False
        preview_missing = False
        if preview_name:
            source = PRODUCTS_DIR / preview_name
            if source.is_file():
                preview_dir = temp_dir / "preview"
                preview_dir.mkdir()
                shutil.copy2(source, preview_dir / preview_name)
                preview_copied = True
            else:
                # The asset is already gone, so blocking deletion cannot preserve it.
                # Keep the catalog row + slug history recoverable and record the gap.
                preview_missing = True

        set_preview = product["wallpaper_set_preview"]
        if set_preview and (PRODUCTS_DIR / set_preview).is_file():
            set_dir = temp_dir / "wallpaper-set-preview"
            set_dir.mkdir()
            shutil.copy2(PRODUCTS_DIR / set_preview, set_dir / set_preview)

        manifest = {
            "created_at": utcnow(),
            "product_id": product["id"],
            "slug": product["slug"],
            "preview_filename": preview_name,
            "preview_copied": preview_copied,
            "preview_missing": preview_missing,
            "slug_history_count": len(slug_history_data),
        }
        (temp_dir / "manifest.json").write_text(
            json.dumps(manifest, indent=2) + "\n",
            encoding="utf-8",
        )

        os.replace(temp_dir, final_dir)
        return final_dir
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise


PRODUCT_TITLE_MAX = 160
PRODUCT_DESCRIPTION_MAX = 5000
PRODUCT_FORMATS_MAX = 200
PRODUCT_INCLUDES_MAX = 5000

# LaifuDreams A1.1: wallpaper pack setup assistant. Keep these defaults shared
# with the Payhip draft importer so standard packs do not drift between workflows.
STANDARD_WALLPAPER_PACK_FORMATS = "JPG / PNG"
STANDARD_WALLPAPER_PACK_INCLUDES = (
    "1290 × 2796 Phone JPG",
    "1440 × 3200 Phone JPG",
    "2048 × 2732 Tablet JPG",
    "3840 × 2160 4K Desktop JPG",
    "4096 × 4096 Master Artwork PNG",
)
STANDARD_WALLPAPER_PACK_INCLUDES_TEXT = "\n".join(STANDARD_WALLPAPER_PACK_INCLUDES)

# LaifuDreams A1.2: private wallpaper asset builder. Generated customer ZIPs are
# admin-only working artifacts; Payhip remains the customer download authority.
WALLPAPER_DEVICE_TARGETS = (
    ("phone-1290x2796", "1290 × 2796 Phone", 1290, 2796, "jpg"),
    ("phone-1440x3200", "1440 × 3200 Phone", 1440, 3200, "jpg"),
    ("tablet-2048x2732", "2048 × 2732 Tablet", 2048, 2732, "jpg"),
    ("desktop-3840x2160", "3840 × 2160 4K Desktop", 3840, 2160, "jpg"),
)
WALLPAPER_SEAMLESS_TARGET = ("seamless-2508x2508", "2508 × 2508 Seamless Pattern", 2508, 2508, "png")
WALLPAPER_MASTER_TARGET = ("master-4096x4096", "4096 × 4096 Master Artwork", 4096, 4096, "png")
LEGACY_WALLPAPER_PACK_INCLUDES = (*STANDARD_WALLPAPER_PACK_INCLUDES[:-1], "2508 × 2508 Seamless Pattern PNG")


def _wallpaper_expected_outputs(manifest):
    """Accept both new master packs and retained legacy seamless packs."""
    keys = {row.get("key") for row in manifest.get("outputs", [])}
    fifth = WALLPAPER_MASTER_TARGET if WALLPAPER_MASTER_TARGET[0] in keys else WALLPAPER_SEAMLESS_TARGET
    return {key: (w, h, ext) for key, _, w, h, ext in (*WALLPAPER_DEVICE_TARGETS, fifth)}


WALLPAPER_CROP_FOCUS = {
    "center": (0.5, 0.5),
    "top": (0.5, 0.0),
    "bottom": (0.5, 1.0),
    "left": (0.0, 0.5),
    "right": (1.0, 0.5),
}


def _wallpaper_build_token(value: str) -> str:
    token = (value or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{32}", token):
        raise ValueError("Invalid wallpaper build reference.")
    return token


def _wallpaper_build_dir(token: str) -> Path:
    token = _wallpaper_build_token(token)
    root = WALLPAPER_BUILD_ROOT.resolve()
    path = (WALLPAPER_BUILD_ROOT / token).resolve()
    if root not in path.parents:
        raise ValueError("Invalid wallpaper build path.")
    return path


def _cleanup_wallpaper_builds(now: float | None = None) -> None:
    """Delete only expired A1.2 build directories; never follow symlinks."""
    if not WALLPAPER_BUILD_ROOT.exists():
        return
    cutoff = (time.time() if now is None else now) - WALLPAPER_BUILD_RETENTION_SECONDS
    for path in WALLPAPER_BUILD_ROOT.iterdir():
        if path.is_symlink() or not path.is_dir() or not re.fullmatch(r"[0-9a-f]{32}", path.name):
            continue
        try:
            if path.stat().st_mtime < cutoff:
                shutil.rmtree(path)
        except OSError:
            continue


def _wallpaper_upload_copy(file_storage, build_dir: Path, stem: str) -> Path:
    filename = (file_storage.filename or "").strip()
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValueError("Wallpaper masters must be JPG, PNG, or WebP.")
    if ext == "jpeg":
        ext = "jpg"
    path = build_dir / f"{stem}.{ext}"
    file_storage.stream.seek(0)
    with path.open("wb") as out:
        shutil.copyfileobj(file_storage.stream, out, length=1024 * 1024)
    if not path.is_file() or path.stat().st_size < 1:
        raise ValueError("The uploaded wallpaper master was empty.")
    try:
        with Image.open(path) as check:
            if getattr(check, "n_frames", 1) != 1:
                raise ValueError("Animated images are not supported as wallpaper masters.")
            width, height = check.size
            if width < 1 or height < 1 or width * height > WALLPAPER_MASTER_MAX_PIXELS:
                raise ValueError("Wallpaper master dimensions are outside the safe processing limit.")
            check.verify()
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("That wallpaper master could not be read as an image.") from exc
    return path


def _wallpaper_open_source(path: Path) -> Image.Image:
    try:
        with Image.open(path) as source:
            if getattr(source, "n_frames", 1) != 1:
                raise ValueError("Animated images are not supported as wallpaper masters.")
            width, height = source.size
            if width < 1 or height < 1 or width * height > WALLPAPER_MASTER_MAX_PIXELS:
                raise ValueError("Wallpaper master dimensions are outside the safe processing limit.")
            result = ImageOps.exif_transpose(source)
            result.load()
            return result.copy()
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("That wallpaper master could not be processed.") from exc


def _wallpaper_crop_fraction(source_size: tuple[int, int], target_size: tuple[int, int]) -> float:
    sw, sh = source_size
    tw, th = target_size
    source_ratio = sw / sh
    target_ratio = tw / th
    if source_ratio > target_ratio:
        return max(0.0, 1.0 - target_ratio / source_ratio)
    return max(0.0, 1.0 - source_ratio / target_ratio)


def _wallpaper_upscale_factor(source_size: tuple[int, int], target_size: tuple[int, int]) -> float:
    sw, sh = source_size
    tw, th = target_size
    return max(tw / sw, th / sh)


def _wallpaper_rgb_for_jpeg(image: Image.Image) -> Image.Image:
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        background.alpha_composite(rgba)
        return background.convert("RGB")
    return image.convert("RGB")


def _wallpaper_make_preview(source_path: Path, preview_path: Path) -> None:
    with Image.open(source_path) as image:
        image = ImageOps.exif_transpose(image)
        image.thumbnail((720, 720), Image.Resampling.LANCZOS)
        if image.mode not in ("RGB", "RGBA"):
            image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
        image.save(preview_path, "WEBP", quality=82, method=4)
    with Image.open(preview_path) as check:
        check.verify()



def _wallpaper_make_tiling_preview(source_path: Path, preview_path: Path) -> None:
    """Repeat the finished pattern for manual seam review; never repair its edges."""
    with Image.open(source_path) as source:
        source.load()
        if source.width != source.height:
            raise ValueError("A tiling review requires a square pattern output.")
        tile = source.convert("RGBA").resize((512, 512), Image.Resampling.LANCZOS)
        repeated = Image.new("RGBA", (1024, 1024))
        for x in (0, 512):
            for y in (0, 512):
                repeated.paste(tile, (x, y))
        repeated.save(preview_path, "WEBP", lossless=True, exact=True)
        tile.close()
        repeated.close()


def _wallpaper_verify_output(path: Path, width: int, height: int, expected_format: str) -> None:
    with Image.open(path) as check:
        actual_format = (check.format or "").upper()
        actual_size = check.size
        check.verify()
    expected = "JPEG" if expected_format == "jpg" else "PNG"
    if actual_size != (width, height) or actual_format != expected:
        raise RuntimeError(
            f"Generated wallpaper verification failed for {path.name}: "
            f"{actual_size[0]}×{actual_size[1]} {actual_format}."
        )


def _wallpaper_read_manifest(token: str) -> dict:
    build_dir = _wallpaper_build_dir(token)
    manifest_path = build_dir / "manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ValueError("Wallpaper build is no longer available.")
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("Wallpaper build metadata is unavailable.") from exc
    if data.get("token") != token or data.get("version") != 1:
        raise ValueError("Wallpaper build metadata is invalid.")
    return data


def _wallpaper_build_assets(product, artwork_upload, seamless_upload, *, use_artwork_for_seamless: bool,
                            confirm_seamless_source: bool, crop_focus: str) -> dict:
    """Build private review assets and a ZIP without changing catalog or Payhip state."""
    if crop_focus not in WALLPAPER_CROP_FOCUS:
        raise ValueError("Choose a valid crop focus.")
    if not artwork_upload or not artwork_upload.filename:
        raise ValueError("Choose an artwork master to build the wallpaper sizes.")
    if seamless_upload and seamless_upload.filename and use_artwork_for_seamless:
        raise ValueError("Choose either a separate seamless master or use the artwork master, not both.")
    # Confirmation alone selects the artwork when no separate tile was uploaded.
    # Selecting a source without confirmation still fails closed below.
    if confirm_seamless_source and not (seamless_upload and seamless_upload.filename):
        use_artwork_for_seamless = True
    has_seamless_source = bool(use_artwork_for_seamless or (seamless_upload and seamless_upload.filename))
    if has_seamless_source and not confirm_seamless_source:
        raise ValueError("Confirm that the selected square source is truly seamless before generating the pattern PNG.")

    _ensure_private_dir(WALLPAPER_BUILD_ROOT)
    _cleanup_wallpaper_builds()
    token = secrets.token_hex(16)
    build_dir = _wallpaper_build_dir(token)
    build_dir.mkdir(mode=0o700)
    outputs_dir = build_dir / "outputs"
    previews_dir = build_dir / "previews"
    outputs_dir.mkdir(mode=0o700)
    previews_dir.mkdir(mode=0o700)

    try:
        artwork_path = _wallpaper_upload_copy(artwork_upload, build_dir, "source-artwork")
        seamless_path = None
        if seamless_upload and seamless_upload.filename:
            seamless_path = _wallpaper_upload_copy(seamless_upload, build_dir, "source-seamless")
        elif use_artwork_for_seamless:
            seamless_path = artwork_path

        source = _wallpaper_open_source(artwork_path)
        source_size = source.size
        centering = WALLPAPER_CROP_FOCUS[crop_focus]
        slug = str(product["slug"])
        outputs = []
        global_warnings: list[str] = []
        with Image.open(artwork_path) as master_check:
            source_format = master_check.format
        if source_size != (4096, 4096) or source_format != "PNG":
            global_warnings.append("Recommended LaifuDreams master: 4096 × 4096 PNG. This supported source was processed; inspect crops and sharpness.")

        for key, label, width, height, extension in WALLPAPER_DEVICE_TARGETS:
            filename = f"{slug}-{key}.{extension}"
            output_path = outputs_dir / filename
            fitted = ImageOps.fit(
                source, (width, height), method=Image.Resampling.LANCZOS, centering=centering
            )
            jpeg = _wallpaper_rgb_for_jpeg(fitted)
            jpeg.save(output_path, "JPEG", quality=94, subsampling=0, optimize=True)
            _wallpaper_verify_output(output_path, width, height, extension)

            preview_name = f"{key}.webp"
            _wallpaper_make_preview(output_path, previews_dir / preview_name)
            warnings = []
            crop_fraction = _wallpaper_crop_fraction(source_size, (width, height))
            upscale = _wallpaper_upscale_factor(source_size, (width, height))
            if crop_fraction >= 0.25:
                warnings.append(f"Heavy crop: about {crop_fraction * 100:.0f}% of one source dimension is outside this aspect ratio.")
            if upscale > 1.15:
                warnings.append(f"Upscaled about {upscale:.1f}× from the artwork master; inspect sharpness at full size.")
            outputs.append({
                "key": key, "label": label, "filename": filename, "preview": preview_name,
                "width": width, "height": height, "format": "JPG", "warnings": warnings,
            })

        seamless_generated = False
        if seamless_path is not None:
            seamless = _wallpaper_open_source(seamless_path)
            if seamless.width != seamless.height:
                raise ValueError(
                    f"The seamless master must be exactly square; received {seamless.width} × {seamless.height}. "
                    "A1.2 will not crop a seamless source because cropping can break the tile boundary."
                )
            key, label, width, height, extension = WALLPAPER_SEAMLESS_TARGET
            filename = f"{slug}-{key}.{extension}"
            output_path = outputs_dir / filename
            resized = seamless.resize((width, height), Image.Resampling.LANCZOS)
            if resized.mode not in ("RGB", "RGBA"):
                resized = resized.convert("RGBA" if "A" in resized.getbands() else "RGB")
            resized.save(output_path, "PNG", optimize=True)
            _wallpaper_verify_output(output_path, width, height, extension)
            preview_name = f"{key}.webp"
            _wallpaper_make_preview(output_path, previews_dir / preview_name)
            tiling_preview_name = f"{key}-tiling.webp"
            _wallpaper_make_tiling_preview(output_path, previews_dir / tiling_preview_name)
            warnings = [
                "Seamlessness is user-confirmed. A1.2 resizes the square tile without cropping, but cannot prove artistic edge continuity."
            ]
            upscale = _wallpaper_upscale_factor(seamless.size, (width, height))
            if upscale > 1.15:
                warnings.append(f"Upscaled about {upscale:.1f}× from the seamless master; inspect pattern detail at full size.")
            outputs.append({
                "key": key, "label": label, "filename": filename, "preview": preview_name,
                "width": width, "height": height, "format": "PNG", "warnings": warnings,
                "tiling_preview": tiling_preview_name,
            })
            seamless_generated = True
        else:
            key, label, width, height, extension = WALLPAPER_MASTER_TARGET
            filename = f"{slug}-{key}.{extension}"
            output_path = outputs_dir / filename
            # Preserve the whole artwork. Rectangular inputs receive transparent
            # padding rather than a crop or distortion; exact-size PNG pixels stay intact.
            master = source.convert("RGBA")
            warnings = []
            if source_size != (width, height):
                master = ImageOps.pad(master, (width, height), method=Image.Resampling.LANCZOS,
                                      color=(0, 0, 0, 0), centering=(0.5, 0.5))
            if source_size[0] != source_size[1]:
                warnings.append("Transparent padding added to preserve the full rectangular artwork in a square file.")
            upscale = min(width / source_size[0], height / source_size[1])
            if upscale > 1.15:
                warnings.append(f"Upscaled about {upscale:.1f}×; a larger pixel size does not add original detail.")
            master.save(output_path, "PNG", optimize=True)
            master.close()
            _wallpaper_verify_output(output_path, width, height, extension)
            preview_name = f"{key}.webp"
            _wallpaper_make_preview(output_path, previews_dir / preview_name)
            outputs.append({
                "key": key, "label": label, "filename": filename, "preview": preview_name,
                "width": width, "height": height, "format": "PNG", "warnings": warnings,
            })

        source.close()
        complete = len(outputs) == 5
        expected_includes = "\n".join(LEGACY_WALLPAPER_PACK_INCLUDES) if seamless_generated else STANDARD_WALLPAPER_PACK_INCLUDES_TEXT
        if str(product["includes_text"] or "").strip() != expected_includes:
            global_warnings.append(
                "This product listing does not exactly match the standard five-size includes list; review the catalog details before publishing."
            )
        if int(product["published"]):
            global_warnings.append(
                "This catalog product is already published. A1.2 does not update Payhip or replace any customer download automatically."
            )

        readme_name = "README-PERSONAL-USE.txt"
        readme = (
            f"{product['title']}\n"
            "LaifuDreams Wallpaper Pack\n\n"
            "For personal, non-commercial use only. Do not resell, share, redistribute, or repackage the files.\n"
            "See the current Personal Use License at https://laifudreams.com/license\n\n"
            "Prepared sizes:\n" + "\n".join(
                f"- {row['label']} {row['format']}" for row in outputs
            ) + "\n\n"
            + "WALLPAPER SETUP\nExtract the ZIP first, then select an image inside it. Keep your original download as a backup.\n\nChoose the image labeled for your device: phone, tall phone, tablet or desktop. The sizes above describe the files actually in this ZIP. Different screens may crop the same image differently.\n\nIPHONE / IPAD\nIn Files, tap the ZIP to extract a folder. Open the folder, select a wallpaper image and use Share > Save Image to add it to Photos (the wording may vary).\nOn iPhone, open Settings > Wallpaper > Add New Wallpaper > Photos. Select the saved image, adjust its position, then tap Add and choose your Lock Screen / Home Screen setup.\nOn iPad, open Settings > Wallpaper and choose a photo. Select the saved tablet image and preview the crop before applying it. Menu names vary by software version.\n\nANDROID\nExtract the ZIP using your file manager. Open a phone image in Gallery / Photos and look for Set as wallpaper, or choose your photo through your device's wallpaper settings. On Pixel, touch and hold an empty Home Screen area, open Wallpaper & style, change the wallpaper and choose your photo. Preview before applying. Other manufacturers use different menus.\n\nMAC\nDouble-click the ZIP. Open System Settings > Wallpaper > Add Photo, choose the desktop image from the extracted folder and adjust its fit. You can also Control-click an image in Finder and choose Set Desktop Picture where available.\n\nWINDOWS\nRight-click the ZIP and choose Extract All. Open Settings > Personalization > Background, choose Picture, then Browse to select the desktop image. Try Fit if Fill cuts off a detail; Fit may leave borders.\n\nCROP AND IMAGE QUALITY\nTry both phone versions if available. Adjust zoom and position before saving, leaving room for the clock and icons. Use the purchased image rather than a screenshot or compressed public preview.\nThe 4096 × 4096 Master Artwork PNG, when included, gives you square artwork to crop for your own personal use. It is not sold as a seamless repeat tile. Smaller uploads may have been upscaled; rectangular uploads have transparent padding. A square shape alone does not prove seamless tiling. Repeat it as a pattern only if the listing promises a seamless file and its joins look correct.\n\nNEED HELP?\nEmail contact@laifudreams.com with your order reference, device/model and the filename you tried. Describe the problem; if sending a screenshot, hide private notifications. Do not send passwords or full card details.\nDownload and setup help: https://laifudreams.com/faq#set-wallpaper\n\n"
        )
        (outputs_dir / readme_name).write_text(readme, encoding="utf-8")

        zip_name = f"{slug}-wallpaper-pack{'-DRAFT' if not complete else ''}.zip"
        zip_path = build_dir / zip_name
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED) as archive:
            for row in outputs:
                archive.write(outputs_dir / row["filename"], arcname=row["filename"])
            archive.write(outputs_dir / readme_name, arcname=readme_name)
        with zipfile.ZipFile(zip_path, "r") as archive:
            bad = archive.testzip()
            if bad:
                raise RuntimeError(f"Generated ZIP verification failed at {bad}.")

        manifest = {
            "version": 1,
            "token": token,
            "created_at": utcnow(),
            "product_id": int(product["id"]),
            "product_title": str(product["title"]),
            "product_slug": slug,
            "source_width": int(source_size[0]),
            "source_height": int(source_size[1]),
            "source_format": source_format,
            "crop_focus": crop_focus,
            "outputs": outputs,
            "output_count": len(outputs),
            "complete": bool(complete),
            "pattern_status": "generated" if seamless_generated else "master_artwork_included",
            "master_artwork_generated": not seamless_generated,
            "pattern_source": ("separate_master" if seamless_upload and seamless_upload.filename
                               else "artwork_master") if seamless_generated else None,
            "warnings": global_warnings,
            "zip_name": zip_name,
            "expires_after_days": WALLPAPER_BUILD_RETENTION_SECONDS // (24 * 60 * 60),
        }
        (build_dir / "manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        return manifest
    except Exception:
        shutil.rmtree(build_dir, ignore_errors=True)
        raise


def _wallpaper_assistant_title(subject: str, volume: str = "") -> str:
    subject = re.sub(r"\s+", " ", str(subject or "")).strip()
    if not subject:
        raise ValueError("Pack subject/name is required.")
    if len(subject) > 120:
        raise ValueError("Pack subject/name must be 120 characters or fewer.")
    base = subject if re.search(r"\bdreams$", subject, flags=re.I) else f"{subject} Dreams"
    title = f"{base} Wallpaper Pack"
    raw_volume = str(volume or "").strip()
    if raw_volume:
        if not raw_volume.isdigit() or not 1 <= int(raw_volume) <= 99:
            raise ValueError("Volume must be a whole number from 1 to 99.")
        title += f" Vol. {int(raw_volume)}"
    if len(title) > PRODUCT_TITLE_MAX:
        raise ValueError(f"Generated title must be {PRODUCT_TITLE_MAX} characters or fewer.")
    return title


def _wallpaper_assistant_description(subject: str, supplied: str) -> str:
    supplied = str(supplied or "").strip()
    if supplied:
        if len(supplied) > PRODUCT_DESCRIPTION_MAX:
            raise ValueError(f"Product story must be {PRODUCT_DESCRIPTION_MAX} characters or fewer.")
        return supplied
    clean = re.sub(r"\s+", " ", str(subject or "")).strip()
    return (
        f"A coordinated {clean} wallpaper collection designed for phones, tablets, desktops, "
        "plus a 4096 × 4096 Master Artwork PNG to crop for your personal use. The pack carries one LaifuDreams design across the five "
        "standard wallpaper sizes."
    )


def _bounded_product_text(form, field, label, max_length, *, required=False):
    value = form.get(field, "").strip()
    if required and not value:
        raise ValueError(f"{label} is required.")
    if len(value) > max_length:
        raise ValueError(f"{label} must be {max_length} characters or fewer.")
    return value


def _parse_price_cents(raw):
    value = (raw or "").strip()
    if not value:
        raise ValueError("Price is required.")
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("Price must be a valid USD amount, such as 4.99.") from exc
    if not amount.is_finite():
        raise ValueError("Price must be a valid USD amount, such as 4.99.")
    if amount < 0:
        raise ValueError("Price cannot be negative.")
    if amount.as_tuple().exponent < -2:
        raise ValueError("Price cannot have more than two decimal places.")
    cents = amount * 100
    if cents != cents.to_integral_value():
        raise ValueError("Price cannot have more than two decimal places.")
    return int(cents)


def _product_description_blocks(value: str) -> list[dict[str, object]]:
    """Turn a plain-text product story into safe, readable display blocks."""
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []

    # Older Payhip-imported listings sometimes mixed the story, exact file specs,
    # and digital-delivery boilerplate into one paragraph. The latter two now
    # have dedicated cards, so keep only the useful narrative here.
    include_match = re.search(r"\bYour download includes\b", text, flags=re.I)
    if include_match:
        intro = text[: include_match.start()].strip()
        tail = text[include_match.start() :]
        perfect_match = re.search(r"\bPerfect for\b", tail, flags=re.I)
        perfect = ""
        if perfect_match:
            perfect = tail[perfect_match.start() :]
            cutoff = re.search(
                r"\b(?:High-resolution digital artwork|Digital product only|Made with)\b",
                perfect, flags=re.I,
            )
            if cutoff:
                perfect = perfect[: cutoff.start()].strip()
        text = "\n".join(part for part in (intro, perfect) if part).strip()
    else:
        cutoff = re.search(
            r"\b(?:High-resolution digital artwork|Digital product only)\b",
            text, flags=re.I,
        )
        if cutoff:
            text = text[: cutoff.start()].strip()

    # Drop standalone import/editor labels only; preserve narrative and real lists.
    # File specs moved to the dedicated card can leave an empty heading in intro.
    text = "\n".join(
        line for line in text.split("\n")
        if not re.fullmatch(
            r"[\s✨📦🐾]*?(?:what[’']?s included|what is included|description)\s*:?\s*",
            line, flags=re.I,
        )
    ).strip()

    # Honor explicit editor line breaks and common bullet characters.
    text = re.sub(r"(?<!\n)[ \t]+[•▪◦][ \t]*", "\n• ", text)
    blocks: list[dict[str, object]] = []
    bullets: list[str] = []

    def flush_bullets() -> None:
        nonlocal bullets
        if bullets:
            blocks.append({"type": "list", "items": bullets})
            bullets = []

    for raw_line in text.split("\n"):
        line = re.sub(r"[ \t]+", " ", raw_line).strip()
        if not line:
            flush_bullets()
            continue
        bullet = re.match(r"^(?:[-*•▪◦])\s+(.+)$", line)
        if bullet:
            bullets.append(bullet.group(1).strip())
            continue
        flush_bullets()
        blocks.append({"type": "paragraph", "text": line})

    flush_bullets()
    return blocks


def _product_form_values(form):
    title = _bounded_product_text(form, "title", "Title", PRODUCT_TITLE_MAX, required=True)
    description = _bounded_product_text(form, "description", "Description", PRODUCT_DESCRIPTION_MAX)
    formats = _bounded_product_text(form, "formats", "Formats", PRODUCT_FORMATS_MAX)
    includes_text = _bounded_product_text(form, "includes_text", "What's included", PRODUCT_INCLUDES_MAX)
    price_cents = _parse_price_cents(form.get("price", ""))
    category_id_raw = form.get("category_id", "").strip()
    if category_id_raw:
        try:
            category_id = int(category_id_raw)
        except ValueError as exc:
            raise ValueError("Please choose a valid category.") from exc
        if category_id <= 0:
            raise ValueError("Please choose a valid category.")
    else:
        category_id = None
    return {"title": title, "description": description, "price_cents": price_cents,
            "category_id": category_id,
            "payhip_url": _validate_payhip_url(form.get("payhip_url", ""), allow_blank=True),
            "formats": formats, "includes_text": includes_text,
            "featured": 1 if form.get("featured") else 0,
            "published": 1 if form.get("published") else 0}


# LaifuDreams B5: admin product workflow. Keep readiness advisory rather than
# schema-backed so the checklist can evolve without a migration.
ADMIN_PRODUCT_SEARCH_MAX = 100
ADMIN_PRODUCT_STATUS_FILTERS = {"all", "published", "draft", "featured", "new"}
ADMIN_PRODUCT_READINESS_FILTERS = {"all", "ready", "attention"}
ADMIN_PRODUCT_SORTS = {
    "updated": "p.updated_at DESC, p.id DESC",
    "newest": "p.created_at DESC, p.id DESC",
    "az": "p.title COLLATE NOCASE ASC, p.id ASC",
}


def _product_readiness_issues(product) -> tuple[str, ...]:
    values = dict(product)
    issues = []
    if not str(values.get("description") or "").strip():
        issues.append("Description")
    if values.get("category_id") is None:
        issues.append("Category")
    if not str(values.get("preview_filename") or "").strip():
        issues.append("Preview image")
    if not _safe_payhip_url(str(values.get("payhip_url") or "")):
        issues.append("Payhip checkout link")
    if not str(values.get("formats") or "").strip():
        issues.append("Formats")
    if not str(values.get("includes_text") or "").strip():
        issues.append("What's included")
    return tuple(issues)


def _product_payhip_label(value: str) -> str:
    safe = _safe_payhip_url(value)
    if not safe:
        return "Missing"
    parts = urlsplit(safe)
    host = (parts.hostname or "").lower().rstrip(".")
    if host == "shop.laifudreams.com":
        return "Branded Payhip"
    if parts.path.rstrip("/").lower() == "/buy" or parts.path.lower().startswith("/buy/"):
        return "Direct checkout"
    return "Payhip page"


def _require_publish_readiness(values, preview_filename: str, form) -> None:
    proposed = dict(values)
    proposed["preview_filename"] = preview_filename
    issues = _product_readiness_issues(proposed)
    if values["published"] and issues and not form.get("confirm_incomplete_publish"):
        missing = ", ".join(issues)
        raise ValueError(
            "This product still needs: " + missing + ". "
            "Leave Published unchecked for a draft, or check Publish anyway if this is intentional."
        )


# LaifuDreams A1.3: product quality and publish gate. This stays schema-free:
# it evaluates current catalog/media/build state at review time and publishes only
# after explicit admin review. Payhip remains the download/checkout authority.
QUALITY_META_TITLE_MAX = 70


def _quality_normalize_include(value: str) -> str:
    value = str(value or "").replace("×", "x").replace("X", "x")
    return re.sub(r"\s+", " ", value).strip().lower()


def _quality_preview_state(filename: str) -> tuple[bool, str]:
    name = str(filename or "").strip()
    if name == "__pending_preview__":
        return True, "A new storefront cover is selected for this save."
    if not name:
        return False, "Add a storefront cover / preview image."
    if Path(name).name != name:
        return False, "The configured cover filename is not safe."
    path = PRODUCTS_DIR / name
    try:
        resolved = path.resolve()
        if path.is_symlink() or not path.is_file() or PRODUCTS_DIR.resolve() not in resolved.parents:
            return False, "The configured cover file is missing. Upload or replace it."
        with Image.open(path) as check:
            check.verify()
    except Exception:
        return False, "The configured cover file is missing or unreadable. Upload or replace it."
    return True, f"Cover file verified: {name}."


def _quality_latest_complete_wallpaper_build(product_id) -> dict | None:
    try:
        product_id = int(product_id)
    except (TypeError, ValueError):
        return None
    if product_id <= 0 or not WALLPAPER_BUILD_ROOT.exists():
        return None
    candidates = []
    for build_dir in WALLPAPER_BUILD_ROOT.iterdir():
        if build_dir.is_symlink() or not build_dir.is_dir() or not re.fullmatch(r"[0-9a-f]{32}", build_dir.name):
            continue
        try:
            manifest = _wallpaper_read_manifest(build_dir.name)
            if int(manifest.get("product_id", 0)) != product_id or not manifest.get("complete"):
                continue
            expected = _wallpaper_expected_outputs(manifest)
            rows = manifest.get("outputs") or []
            if len(rows) != 5 or {str(row.get("key")) for row in rows} != set(expected):
                continue
            outputs_dir = build_dir / "outputs"
            for row in rows:
                key = str(row.get("key"))
                filename = str(row.get("filename") or "")
                if Path(filename).name != filename:
                    raise ValueError("unsafe generated filename")
                width, height, ext = expected[key]
                _wallpaper_verify_output(outputs_dir / filename, width, height, ext)
            zip_name = str(manifest.get("zip_name") or "")
            zip_path = build_dir / zip_name
            if Path(zip_name).name != zip_name or "DRAFT" in zip_name or not zip_path.is_file():
                continue
            with zipfile.ZipFile(zip_path, "r") as archive:
                if archive.testzip():
                    continue
            candidates.append((build_dir.stat().st_mtime, manifest))
        except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, KeyError):
            continue
    if not candidates:
        return None
    return max(candidates, key=lambda item: item[0])[1]


def _product_quality_report(connection, product) -> dict:
    values = dict(product or {})
    checks = []

    def add(key: str, label: str, status: str, detail: str, *, blocking: bool = False) -> None:
        checks.append({"key": key, "label": label, "status": status, "detail": detail, "blocking": bool(blocking)})

    title = str(values.get("title") or "").strip()
    slug = str(values.get("slug") or "").strip() or slugify(title)
    description = str(values.get("description") or "").strip()
    formats = str(values.get("formats") or "").strip()
    includes_text = str(values.get("includes_text") or "").strip()
    price_cents = int(values.get("price_cents") or 0)

    if title:
        add("title", "Product title", "pass", title)
    else:
        add("title", "Product title", "blocker", "Add a product title.", blocking=True)
    if description:
        add("description", "Product story", "pass", "Description is present.")
    else:
        add("description", "Product story", "blocker", "Add the customer-facing product description.", blocking=True)
    if price_cents > 0:
        add("price", "Price", "pass", f"Price is ${price_cents / 100:.2f}.")
    else:
        add("price", "Price", "blocker", "Set a price greater than $0.00.", blocking=True)

    category = None
    category_id = values.get("category_id")
    if category_id is not None:
        category = connection.execute(
            "SELECT slug,name,visible FROM categories WHERE id=?", (category_id,)
        ).fetchone()
    if category:
        category_slug = str(category[0])
        category_name = str(category[1])
        category_visible = bool(category[2])
        add(
            "category", "Category", "pass" if category_visible else "warning",
            category_name if category_visible else f"{category_name} is hidden; the product can still have a direct URL."
        )
    else:
        category_slug = ""
        add("category", "Category", "blocker", "Choose an existing category.", blocking=True)

    preview_ok, preview_detail = _quality_preview_state(str(values.get("preview_filename") or ""))
    add("cover", "Cover / preview", "pass" if preview_ok else "blocker", preview_detail, blocking=not preview_ok)

    payhip = _safe_payhip_url(str(values.get("payhip_url") or ""))
    if payhip:
        add("payhip", "Payhip checkout", "pass", f"Validated {_product_payhip_label(payhip)} link.")
    else:
        add("payhip", "Payhip checkout", "blocker", "Add a valid approved Payhip or branded checkout URL.", blocking=True)

    if formats:
        add("formats", "Formats", "pass", formats)
    else:
        add("formats", "Formats", "blocker", "List the customer file formats.", blocking=True)
    if includes_text:
        add("includes", "Included files", "pass", "The included-files list is present.")
    else:
        add("includes", "Included files", "blocker", "List the files included in the customer download.", blocking=True)

    member_rows = []
    product_id = values.get("id")
    if product_id:
        member_rows = connection.execute(
            """SELECT p.id,p.title,p.price_cents,p.published
               FROM bundle_members bm JOIN products p ON p.id=bm.member_product_id
               WHERE bm.bundle_product_id=? ORDER BY bm.sort_order,p.title COLLATE NOCASE""",
            (product_id,),
        ).fetchall()
    is_bundle = category_slug == "bundles" or bool(member_rows)
    normalized_includes = {_quality_normalize_include(line) for line in includes_text.splitlines() if line.strip()}
    required_includes = {_quality_normalize_include(line) for line in STANDARD_WALLPAPER_PACK_INCLUDES}
    is_wallpaper = (not is_bundle) and (
        "wallpaper" in title.lower() or bool(normalized_includes & required_includes)
    )

    requires_customer_file_confirmation = False
    asset_build = None
    if is_bundle:
        if len(member_rows) >= 2:
            add("bundle_members", "Bundle members", "pass", f"{len(member_rows)} products are assigned to this bundle.")
        else:
            add("bundle_members", "Bundle members", "blocker", "Assign at least two products in Admin → Bundles.", blocking=True)
        unpublished = [str(row[1]) for row in member_rows if not int(row[3])]
        if member_rows and not unpublished:
            add("bundle_public", "Bundle availability", "pass", "All assigned member products are published.")
        elif unpublished:
            add("bundle_public", "Bundle availability", "blocker", "Publish these bundle members first: " + ", ".join(unpublished[:5]) + ("…" if len(unpublished) > 5 else ""), blocking=True)
        member_total = sum(int(row[2] or 0) for row in member_rows if int(row[3]))
        if member_rows and not unpublished and member_total > price_cents:
            add("bundle_value", "Bundle value", "pass", f"Bundle saves ${(member_total - price_cents) / 100:.2f} versus the published member prices.")
        elif member_rows and not unpublished:
            add("bundle_value", "Bundle value", "warning", "The bundle does not currently show a positive savings versus its member prices.")
    elif is_wallpaper:
        # Existing listings may still promise the legacy 2508 seamless tile.
        listed_sizes = (LEGACY_WALLPAPER_PACK_INCLUDES
                        if _quality_normalize_include(LEGACY_WALLPAPER_PACK_INCLUDES[-1]) in normalized_includes
                        else STANDARD_WALLPAPER_PACK_INCLUDES)
        missing = [line for line in listed_sizes if _quality_normalize_include(line) not in normalized_includes]
        format_words = {part for part in re.split(r"[^A-Za-z0-9]+", formats.upper()) if part}
        if missing:
            add("wallpaper_sizes", "Standard five-size pack", "blocker", "Missing from What's included: " + "; ".join(missing), blocking=True)
        elif not {"JPG", "PNG"}.issubset(format_words):
            add("wallpaper_sizes", "Standard five-size pack", "blocker", "Standard wallpaper packs must list both JPG and PNG formats.", blocking=True)
        else:
            add("wallpaper_sizes", "Standard five-size pack", "pass", "All five LaifuDreams wallpaper sizes are listed.")

        asset_build = (
            _pack_verified_build(getattr(g, "pack_build", None))
            if has_request_context() and getattr(g, "pack_workflow", False)
            else _quality_latest_complete_wallpaper_build(product_id)
        )
        if asset_build:
            generated_keys = {row["key"] for row in asset_build["outputs"]}
            promised_key = (WALLPAPER_SEAMLESS_TARGET[0] if listed_sizes == LEGACY_WALLPAPER_PACK_INCLUDES
                            else WALLPAPER_MASTER_TARGET[0])
            if promised_key not in generated_keys or (
                _quality_normalize_include(STANDARD_WALLPAPER_PACK_INCLUDES[-1]) in normalized_includes
                and WALLPAPER_MASTER_TARGET[0] not in generated_keys
            ):
                add("file_listing_match", "Listed files match ZIP", "blocker",
                    "The listed square PNG does not match this ZIP. Match What's included to the reviewed master artwork or legacy seamless file before publishing.", blocking=True)
            add("asset_proof", "Customer files", "pass", f"A1.2 verified a complete five-output build ({asset_build.get('created_at','recent build')}).")
        elif has_request_context() and getattr(g, "pack_workflow", False) and getattr(g, "pack_build", None):
            add("asset_proof", "Customer files", "blocker", "The working build is incomplete or its files no longer match the reviewed ZIP. Rebuild and review all five outputs.", blocking=True)
        else:
            requires_customer_file_confirmation = True
            add("asset_proof", "Customer files", "warning", "No retained complete A1.2 build proves the final ZIP. Confirm the Payhip download contains the five listed files before publishing.")
    else:
        add("asset_proof", "Customer files", "pass", "Standard wallpaper-build proof is not required for this product type.")

    if not is_bundle and product_id:
        memberships = connection.execute(
            "SELECT COUNT(*) FROM bundle_members WHERE member_product_id=?", (product_id,)
        ).fetchone()[0]
        if int(memberships or 0):
            add("bundle_placement", "Bundle placement", "pass", f"This product is included in {int(memberships)} bundle(s).")
        else:
            add("bundle_placement", "Bundle placement", "pass", "No bundle membership selected; this is optional for individual packs.")

    meta_title = f"{title} | LaifuDreams" if title else ""
    meta_description = _product_meta_summary(title) if title else ""
    canonical = public_url(f"/product/{slug}") if slug else ""
    if meta_title and len(meta_title) <= QUALITY_META_TITLE_MAX and 1 <= len(meta_description) <= 160 and canonical:
        add("seo", "SEO / social metadata", "pass", f"Generated title ({len(meta_title)} chars), description ({len(meta_description)} chars), and canonical URL are ready.")
    elif meta_title and meta_description and canonical:
        add("seo", "SEO / social metadata", "warning", f"Metadata is generated automatically, but the title is {len(meta_title)} characters; consider a shorter product title.")
    else:
        add("seo", "SEO / social metadata", "blocker", "A valid title/slug is required to generate product metadata.", blocking=True)

    blockers = tuple(row["label"] for row in checks if row["blocking"])
    warnings = tuple(row["label"] for row in checks if row["status"] == "warning")
    return {
        "checks": checks,
        "blockers": blockers,
        "warnings": warnings,
        "ready": not blockers and not requires_customer_file_confirmation,
        "ready_after_confirmation": not blockers and requires_customer_file_confirmation,
        "requires_customer_file_confirmation": requires_customer_file_confirmation,
        "is_wallpaper": is_wallpaper,
        "is_bundle": is_bundle,
        "asset_build": asset_build,
        "meta_title": meta_title,
        "meta_description": meta_description,
        "canonical_url": canonical,
    }


def _require_publish_quality(connection, current_product, values, preview_filename: str, form) -> None:
    if not values.get("published"):
        return
    if form.get("confirm_incomplete_publish"):
        # Preserve B5's deliberate emergency override. The dedicated A1.3 gate never
        # offers this shortcut and remains the recommended publishing path.
        return
    proposed = dict(current_product or {})
    proposed.update(values)
    proposed["preview_filename"] = preview_filename
    if not proposed.get("slug"):
        proposed["slug"] = slugify(str(proposed.get("title") or ""))
    report = _product_quality_report(connection, proposed)
    if report["blockers"]:
        raise ValueError("Quality Gate needs: " + ", ".join(report["blockers"]) + ". Review A1.3 before publishing.")
    if report["requires_customer_file_confirmation"] and not form.get("confirm_customer_files"):
        raise ValueError(
            "Quality Gate needs final customer-file confirmation. Run A1.2 or confirm that the Payhip download contains the five listed files."
        )


def _validate_product_category(c, category_id):
    if category_id is None:
        return
    if c.execute("SELECT 1 FROM categories WHERE id=?", (category_id,)).fetchone() is None:
        raise ValueError("The selected category no longer exists. Please choose another category.")


CATEGORY_NAME_MAX = 80
CATEGORY_DESCRIPTION_MAX = 500
CATEGORY_SORT_ORDER_MIN = 0
CATEGORY_SORT_ORDER_MAX = 9999


def _category_form_values(form):
    name = (form.get("name") or "").strip()
    description = (form.get("description") or "").strip()
    if not name:
        raise ValueError("Category name is required.")
    if len(name) > CATEGORY_NAME_MAX:
        raise ValueError(f"Category name must be {CATEGORY_NAME_MAX} characters or fewer.")
    if len(description) > CATEGORY_DESCRIPTION_MAX:
        raise ValueError(
            f"Category description must be {CATEGORY_DESCRIPTION_MAX} characters or fewer."
        )
    raw_order = (form.get("sort_order") or "0").strip()
    try:
        sort_order = int(raw_order)
    except ValueError as exc:
        raise ValueError("Sort order must be a whole number.") from exc
    if not CATEGORY_SORT_ORDER_MIN <= sort_order <= CATEGORY_SORT_ORDER_MAX:
        raise ValueError(
            f"Sort order must be between {CATEGORY_SORT_ORDER_MIN} and {CATEGORY_SORT_ORDER_MAX}."
        )
    return {
        "name": name,
        "description": description,
        "sort_order": sort_order,
        "visible": 1 if form.get("visible") else 0,
    }


def _unique_category_slug(connection, name: str) -> str:
    base = slugify(name)[:100].strip("-") or "category"
    slug = base
    suffix = 2
    while connection.execute("SELECT 1 FROM categories WHERE slug=?", (slug,)).fetchone():
        tail = f"-{suffix}"
        slug = f"{base[:100-len(tail)].rstrip('-')}{tail}"
        suffix += 1
    return slug


def _your_pet_checkout_destination(tier: str) -> str:
    settings = {
        "phone": "LAIFUDREAMS_YOUR_PET_PHONE_PAYHIP_URL",
        "single": "LAIFUDREAMS_YOUR_PET_SINGLE_PAYHIP_URL",
        "multi": "LAIFUDREAMS_YOUR_PET_MULTI_PAYHIP_URL",
    }
    if tier not in settings or os.environ.get("LAIFUDREAMS_YOUR_PET_LAUNCH", "0").strip() != "1":
        return ""
    try:
        default = "https://shop.laifudreams.com/b/S2nEY" if tier == "phone" else ""
        value = _validate_payhip_url(os.environ.get(settings[tier], default), allow_blank=True)
        # Read only server configuration: request parameters never choose a destination.
        return value if value and re.fullmatch(r"/b/[A-Za-z0-9_-]+/?", urlsplit(value).path) else ""
    except ValueError:
        return ""


# Your Pet Dreams: additive public page; no catalog writes or customer uploads.

# laifudreams-llms-txt-v1
@app.route("/llms.txt")
def llms_txt():
    from flask import send_file
    return send_file(
        Path(__file__).resolve().parent / "llms.txt",
        mimetype="text/plain",
        max_age=3600,
    )

@app.route("/pet-wallpaper-preview")
def pet_wallpaper_preview():
    return render_template(
        "pet_wallpaper_preview.html",
        meta_title='Free Pet Wallpaper Preview From Your Photo | LaifuDreams',
        meta_description='Turn a photo of your dog or cat into illustrated phone wallpaper. Try a free, private preview in the LaifuDreams Preview Studio.',
        canonical_url=public_url("/pet-wallpaper-preview"),
        meta_image=public_url("/static/home-spotlight/bernie-pocket-star-840.6f431ae4168e.webp"),
        robots_content="index, follow",
        example_small='home-spotlight/bernie-pocket-star-420.bb9631a9e5f9.webp',
        example_large='home-spotlight/bernie-pocket-star-840.6f431ae4168e.webp',
    )


@app.route("/your-pet-dreams")
def your_pet_dreams():
    launched = os.environ.get("LAIFUDREAMS_YOUR_PET_LAUNCH", "0").strip() == "1"
    def checkout(tier):
        return url_for("payhip_custom_outbound", tier=tier) if _your_pet_checkout_destination(tier) else ""
    return render_template(
        "your_pet_dreams.html",
        phone_checkout=checkout("phone"),
        single_checkout=checkout("single"),
        multi_checkout=checkout("multi"),
        meta_title="Custom Pet Wallpaper From Your Photo | LaifuDreams",
        meta_description="Turn a photo of your pet into a custom pet wallpaper. Choose a phone portrait or a matching set for phone, tablet and desktop. Packages start at $19.99.",
        canonical_url=public_url("/your-pet-dreams"),
        meta_image=public_url("/static/your-pet-dreams/bernie-single.webp"),
        robots_content="index, follow" if launched else "noindex, follow",
    )


# LAIFUDREAMS-DOG-VIDEOS-V1
@app.route("/dog-videos")
def dog_videos():
    # LAIFUDREAMS-ITEMLIST-V1
    from video_hub import catalog

    dog_categories = {
        "Dog Adventures",
        "Wallpaper Reveals",
        "Wallpaper Collections",
        "Quiz",
    }
    featured = [
        video for video in catalog()
        if video.get("category") in dog_categories
        and "ragdoll" not in video.get("display_title", "").lower()
        and "kitten" not in video.get("display_title", "").lower()
        and "cat" not in video.get("display_title", "").lower().split()
    ][:6]

    return render_template(
        "dog_videos.html",
        featured_dog_videos=featured,
        meta_title="Watch the Dog Videos | LaifuDreams",
        meta_description="Watch LaifuDreams dog videos, pet wallpaper reveals and playful adventures featuring Bernie, Jean Pierre and more.",
        canonical_url=public_url("/dog-videos"),
        robots_content="index, follow",
    )


# LAIFUDREAMS-CONTENT-UPGRADE-V1
PRODUCT_PREVIEW_ALTS = {'corgi-dreams-wallpaper-pack': 'Corgi Dreams pack cover: orange-and-white and tricolor Corgis on turquoise with daisies, hearts, bones and paw prints', 'golden-retriever-puppy-dreams': 'Golden Retriever Puppy Dreams cover showing illustrated golden puppies in multiple poses', 'siberian-husky-dreams-wallpaper-pack': 'Siberian Husky Dreams pack cover: black, gray and red-and-white Huskies on blue with snowflakes and hearts', 'chihuahua-dreams-wallpaper-pack': 'Chihuahua Dreams pack cover: tan, brown and black-and-tan Chihuahuas with pink hearts and brown paw prints on cream', 'dalmatian-dreams-wallpaper-pack': 'Dalmatian Dreams pack cover: spotted dogs with pink collars on lavender with hearts, paw prints and stars', 'ragdoll-dreams-fluffy-edition': 'Ragdoll Dreams Fluffy Edition pack cover: blue-eyed cream-and-brown cats on powder blue with pastel paws and hearts', 'rottweiler-dreams-wallpaper-pack': 'Rottweiler Dreams pack cover: black-and-tan puppies on cream with orange hearts, purple paw prints and bones'}
app.jinja_env.globals["product_preview_alts"] = PRODUCT_PREVIEW_ALTS

GUIDE_PAGES = {'pet-photos': {'title': 'How to choose photos for your custom pet wallpaper', 'summary': 'Sharp eyes, true markings and a little personality: choose reference photos that help us recognize your pet.', 'label': 'BEFORE YOU ORDER', 'minutes': '5 min'}, 'wallpaper-cropping': {'title': 'Keep the ears. Make room for the clock.', 'summary': 'Choose the right shape, adjust the crop and check the real lock screen before you save your pet wallpaper.', 'label': 'GET THE RIGHT FIT', 'minutes': '5 min'}, 'wallpaper-setup': {'title': 'How to Set a Wallpaper on Your Phone, Tablet or Computer', 'summary': 'Unzip your download and set your wallpaper on iPhone, iPad, Android, Mac or Windows. Fix common problems with cropping, blur and missing files.', 'label': 'SETUP & TROUBLESHOOTING', 'minutes': '6 min'}, 'bernie-and-jean-pierre': {'title': 'Bernie & Jean Pierre: the dogs behind the wallpapers', 'summary': 'See the real reference photos, portrait artwork and repeat layouts, and the details that connect each dog to his illustration.', 'label': 'BEHIND THE ART', 'minutes': '4 min'}}

@app.route("/guides")
def wallpaper_guides():
    return render_template("guides.html", guides=GUIDE_PAGES,
        meta_title="Pet Wallpaper Guides | LaifuDreams",
        meta_description="Choose better pet photos, fit your wallpaper and set it up on your devices. Practical guides and the stories behind Bernie and Jean Pierre.",
        canonical_url=public_url("/guides"), robots_content="index, follow")

@app.route("/guides/<slug>")
def wallpaper_guide(slug):
    guide = GUIDE_PAGES.get(slug)
    if guide is None:
        abort(404)
    return render_template("guides/" + slug + ".html", guide=guide, guides=GUIDE_PAGES, guide_slug=slug,
        meta_title=guide["title"] + " | LaifuDreams", meta_description=guide["summary"],
        canonical_url=public_url("/guides/" + slug), robots_content="index, follow")

@app.route("/daily-paw-drop")
def daily_paw_drop_page():
    return render_template(
        "daily_paw_drop_page.html",
        meta_title='Daily Paw Drop | Free Pet Phone Wallpaper | LaifuDreams',
        meta_description="Download a free illustrated pet phone wallpaper every day. Get today's 1080 × 2340 JPG for your lock screen, with no signup.",
        canonical_url=public_url("/daily-paw-drop"),
        robots_content="index, follow",
    )


@app.route("/free-wallpapers")
def free_wallpapers():
    return render_template("free_wallpapers.html",
        meta_title="Free Bernie & Jean Pierre Wallpapers | LaifuDreams",
        meta_description="Download free Bernie and Jean Pierre wallpaper samples. Compare exact sizes, choose WebP or JPG, and get help fitting them to your screen.",
        canonical_url=public_url("/free-wallpapers"), robots_content="index, follow")

@app.route("/static/free-wallpapers/index.html")
def legacy_free_wallpapers():
    return redirect(url_for("free_wallpapers"), code=301)


@app.route("/")
def home():
    with db() as c:
        categories = c.execute("""
            SELECT c.* FROM categories c
            WHERE c.visible=1
              AND EXISTS (
                  SELECT 1 FROM products p
                  WHERE p.category_id=c.id AND p.published=1
              )
            ORDER BY c.sort_order,c.name
        """).fetchall()
        featured = c.execute(
            """
            SELECT p.*, c.name AS category_name, c.slug AS category_slug, c.visible AS category_visible
            FROM products p LEFT JOIN categories c ON c.id=p.category_id
            WHERE p.published=1 AND p.featured=1
            ORDER BY p.updated_at DESC, p.id DESC LIMIT 4
            """
        ).fetchall()
        newest = c.execute(
            """
            SELECT p.*, c.name AS category_name, c.slug AS category_slug, c.visible AS category_visible
            FROM products p LEFT JOIN categories c ON c.id=p.category_id
            WHERE p.published=1
            ORDER BY p.created_at DESC, p.id DESC LIMIT 12
            """
        ).fetchall()
    featured_ids = {int(p["id"]) for p in featured}
    newest = [p for p in newest if int(p["id"]) not in featured_ids][:8 - len(featured)]
    hero_product = next((p for p in [*featured, *newest] if p["preview_filename"]), None)
    pass  # retired custom analytics
    return render_template(
        "home.html", categories=categories, featured=featured, newest=newest, hero_product=hero_product,
        meta_title="Pet Wallpapers & Custom Pet Art | LaifuDreams",
        meta_description="Shop illustrated dog and cat wallpapers for phones, iPads and computers, or turn a favorite photo of your own pet into a custom wallpaper.",
        canonical_url=public_url("/"),
    )


@app.route("/lifetime-pass")
def lifetime_pass():
    return render_template(
        "lifetime_pass.html",
        checkout_url=_validate_payhip_url("https://payhip.com/b/z3cps", allow_blank=False),
        meta_title="Lifetime Wallpaper Pass | LaifuDreams",
        meta_description="Get current and future eligible LaifuDreams wallpaper packs for phone, tablet and desktop with one $99 purchase.",
        canonical_url=public_url("/lifetime-pass"),
        meta_image=public_url(url_for("static", filename="brand/lifetime-wallpaper-pass.webp")),
    )


@app.route("/shop")
def shop():
    from laifu_catalog_groups import category_scope
    # LaifuDreams B4: catalog search + sorting. Keep the default ordering identical
    # to the pre-B4 storefront while allowing bounded, server-side discovery tools.
    category = request.args.get("category", "").strip()
    search_query = re.sub(r"\s+", " ", request.args.get("q", "").strip())[:100]
    sort_key = request.args.get("sort", "featured").strip().lower()
    sort_sql = {
        "featured": "p.featured DESC, p.created_at DESC",
        "newest": "p.created_at DESC, p.id DESC",
        "az": "p.title COLLATE NOCASE ASC, p.id ASC",
    }
    if sort_key not in sort_sql:
        sort_key = "featured"

    try:
        requested_page = max(1, int(request.args.get("page", "1")))
    except (TypeError, ValueError):
        requested_page = 1
    page = requested_page
    per_page = 12

    with db() as c:
        categories = c.execute("""
            SELECT c.* FROM categories c
            WHERE c.visible=1
              AND EXISTS (
                  SELECT 1 FROM products p
                  WHERE p.category_id=c.id AND p.published=1
              )
            ORDER BY CASE c.slug
                WHEN 'dogs' THEN 1 WHEN 'cats' THEN 2 WHEN 'birds' THEN 3
                WHEN 'fish' THEN 4 WHEN 'bundles' THEN 5 ELSE 6 END,
                c.sort_order,c.name
        """).fetchall()

        args = []
        where_parts = ["p.published=1"]
        if category:
            scope, group_slugs = category_scope(category)
            where_parts.append(scope)
            args.extend(group_slugs)
        if search_query:
            # Match each search term across title, description, and category name.
            # LIKE metacharacters are escaped so user input is treated literally.
            for term in search_query.split()[:8]:
                escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                pattern = f"%{escaped}%"
                where_parts.append(
                    "(p.title LIKE ? ESCAPE '\\' OR p.description LIKE ? ESCAPE '\\' OR COALESCE(c.name,'') LIKE ? ESCAPE '\\')"
                )
                args.extend((pattern, pattern, pattern))

        where = "WHERE " + " AND ".join(where_parts)
        total = c.execute(
            f"SELECT COUNT(*) FROM products p LEFT JOIN categories c ON c.id=p.category_id {where}",
            args,
        ).fetchone()[0]
        pages = max(1, (total + per_page - 1) // per_page)
        page = min(page, pages)
        products = c.execute(
            f"""
            SELECT p.*, c.name AS category_name, c.slug AS category_slug, c.visible AS category_visible
            FROM products p LEFT JOIN categories c ON c.id=p.category_id
            {where}
            ORDER BY {sort_sql[sort_key]}
            LIMIT ? OFFSET ?
            """,
            [*args, per_page, (page - 1) * per_page],
        ).fetchall()

    pass  # retired custom analytics
    filtered_variant = any(key in request.args for key in ("category", "q", "sort"))
    return render_template(
        "shop.html", products=products, categories=categories, selected_category=category,
        search_query=search_query, sort_key=sort_key,
        page=page, pages=pages, total=total,
        meta_title="Shop | LaifuDreams",
        meta_description="Shop playful dog and animal wallpapers for phones, tablets and desktops. Explore digital wallpaper packs, bundles and original designs at LaifuDreams.",
        canonical_url=public_url(f"/shop?page={page}" if page > 1 and not filtered_variant else "/shop"),
        # LaifuDreams S4/B4 indexing controls: search, sort, and category filters
        # are derived browsing variants and remain noindex. Plain pagination stays
        # indexable to preserve the existing S5 pagination SEO contract.
        robots_content="noindex,follow" if filtered_variant else "index,follow",
    )


@app.route("/category/<slug>")
def category(slug):
    from laifu_catalog_groups import category_scope
    scope, group_slugs = category_scope(slug)
    try:
        page = max(1, int(request.args.get("page", "1")))
    except (TypeError, ValueError):
        page = 1
    per_page = 12
    with db() as c:
        cat = c.execute("SELECT * FROM categories WHERE slug=? AND visible=1", (slug,)).fetchone()
        if not cat:
            abort(404)
        total = c.execute(f"SELECT COUNT(*) FROM products p JOIN categories c ON c.id=p.category_id WHERE p.published=1 AND {scope}", group_slugs).fetchone()[0]
        pages = max(1, (total + per_page - 1) // per_page)
        page = min(page, pages)
        products = c.execute(
            f"""
            SELECT p.*, c.name AS category_name, c.slug AS category_slug, c.visible AS category_visible
            FROM products p LEFT JOIN categories c ON c.id=p.category_id
            WHERE p.published=1 AND {scope}
            ORDER BY p.featured DESC, p.created_at DESC
            LIMIT ? OFFSET ?
            """,
            (*group_slugs, per_page, (page - 1) * per_page),
        ).fetchall()
    pass  # retired custom analytics
    return render_template(
        "category.html", category=cat, products=products, page=page, pages=pages, total=total,
        meta_title=f"{cat['name']} | LaifuDreams",
        meta_description=cat["description"], canonical_url=public_url(f"/category/{slug}" + (f"?page={page}" if page > 1 else "")),
        # LaifuDreams S4 indexing controls: self-canonicalize paginated categories,
        # but prevent thin/empty categories from entering the search index.
        robots_content="noindex,follow" if total == 0 else "index,follow",
    )


def _product_meta_summary(title: str) -> str:
    # Dedicated catalog summary; never truncate a sales paragraph or invent specs.
    clean = re.sub(r"<[^>]*>", " ", title or "")
    clean = re.sub(r"[^\w\s&'’().,-]", " ", clean)
    clean = " ".join(clean.split()).strip(" .,-") or "LaifuDreams digital artwork"
    breed_descriptions = {'Dachshund Dreams Wallpaper Pack': 'Bring playful dachshund charm to your screens with Dachshund Dreams. Explore digital wallpapers for phone, tablet and desktop from LaifuDreams.', 'Beagle Dreams Wallpaper Pack': 'Give your screens a cheerful beagle makeover with Beagle Dreams. Explore dog-themed digital wallpapers for phone, tablet and desktop.', 'Golden Retriever Dreams Wallpaper Pack': 'Brighten your screens with Golden Retriever Dreams. Discover playful golden retriever digital wallpapers for phone, tablet and desktop.'}
    if clean in breed_descriptions:
        return breed_descriptions[clean]
    suffix = ". Preview the design and included files, then download for personal use through Payhip."
    budget = 160 - len("Explore ") - len(suffix)
    if len(clean) > budget:
        head = clean[:budget + 1]
        clean = head.rsplit(" ", 1)[0] if " " in head else "LaifuDreams digital artwork"
        clean = clean.rstrip(" .,-")
    return "Explore " + clean + suffix


# C1 bundle membership is explicit catalog data. Never infer membership from category.
def _bundle_connections(connection, product_id):
    bundle_rows = connection.execute(
        """SELECT b.id,b.slug,b.title,b.price_cents,b.published,bm.sort_order,bm.label
           FROM bundle_members bm JOIN products b ON b.id=bm.bundle_product_id
           WHERE bm.member_product_id=? ORDER BY bm.sort_order,b.id""",
        (product_id,),
    ).fetchall()
    member_rows = connection.execute(
        """SELECT p.id,p.slug,p.title,p.price_cents,p.published,bm.sort_order,bm.label
           FROM bundle_members bm JOIN products p ON p.id=bm.member_product_id
           WHERE bm.bundle_product_id=? ORDER BY bm.sort_order,p.title COLLATE NOCASE""",
        (product_id,),
    ).fetchall()
    if member_rows:
        members = [
            {"breed": str(r["label"] or r["title"]), "product": dict(r) if r["published"] else None}
            for r in member_rows
        ]
        published = [dict(r) for r in member_rows if r["published"]]
        bundle = connection.execute("SELECT price_cents FROM products WHERE id=?", (product_id,)).fetchone()
        saving = None
        if bundle and len(published) == len(member_rows):
            difference = sum(int(r["price_cents"]) for r in published) - int(bundle["price_cents"])
            if difference > 0:
                saving = difference
        return {"members": members, "bundle": None, "savings_cents": saving, "member_count": len(member_rows)}
    for row in bundle_rows:
        if row["published"]:
            return {"members": [], "bundle": dict(row), "savings_cents": None, "member_count": 0}
    return {"members": [], "bundle": None, "savings_cents": None, "member_count": 0}


WALLPAPER_PACK_PREVIEWS = {
    "hxQTo": "wallpaper-pack-preview-hxQTo-v1.jpg",
    "U0XEh": "wallpaper-pack-preview-U0XEh-v1.jpg",
    "SjTls": "wallpaper-pack-preview-SjTls-v1.jpg",
    "Ex72d": "wallpaper-pack-preview-Ex72d-v1.jpg",
    "5ui4N": "wallpaper-pack-preview-5ui4N-v1.jpg",
    "1ikdG": "wallpaper-pack-preview-1ikdG-v1.jpg",
    "u5vtf": "wallpaper-pack-preview-u5vtf-v1.jpg",
    "CiA3c": "wallpaper-pack-preview-CiA3c-v1.jpg",
    "gxhbR": "wallpaper-pack-preview-gxhbR-v1.jpg",
    "Iwv1C": "wallpaper-pack-preview-Iwv1C-v1.jpg",
    "Nq4JW": "wallpaper-pack-preview-Nq4JW-v1.jpg",
    "63D5F": "wallpaper-pack-preview-63D5F-v1.jpg",
    "dQlmG": "wallpaper-pack-preview-dQlmG-v1.jpg",
    "pFHdO": "wallpaper-pack-preview-pFHdO-v1.jpg",
    "O4bVB": "wallpaper-pack-preview-O4bVB-v1.jpg",
    "GE2WN": "wallpaper-pack-preview-GE2WN-v1.jpg",
    "BbwZl": "wallpaper-pack-preview-BbwZl-v1.jpg",
    "WJC02": "wallpaper-pack-preview-WJC02-v1.jpg",
    "nC5fi": "wallpaper-pack-preview-nC5fi-v1.jpg",
    "Hd1hK": "wallpaper-pack-preview-Hd1hK-v1.jpg",
    "s5NPb": "wallpaper-pack-preview-s5NPb-v1.jpg",
}


@app.template_global()
def wallpaper_pack_preview(product):
    """Prefer the saved secondary preview, then the approved catalog fallback."""
    filename = product["wallpaper_set_preview"]
    if filename is None:
        if product["price_cents"] != 399:
            return None
        try:
            key = _payhip_import_key(product["payhip_url"])
        except ValueError:
            return None
        filename = WALLPAPER_PACK_PREVIEWS.get(key)
    if not filename:
        return None
    try:
        _preview_source(filename)
    except (OSError, ValueError):
        return None
    return {**responsive_preview(filename), "original": url_for("static", filename=f"products/{filename}")}



# LaifuDreams product catalog cleanup
def _full_wallpaper_device_set(includes):
    dimensions = {
        (int(width), int(height))
        for line in includes
        for width, height in re.findall(r"(?<!\d)(\d{3,5})\s*[×xX]\s*(\d{3,5})(?!\d)", line)
    }
    phone_sizes = {(1080, 2340), (1290, 2796), (1440, 3200)}
    return bool(dimensions & phone_sizes) and {(2048, 2732), (3840, 2160)} <= dimensions


def _released_lifetime_pack(connection, product_id):
    # Match the pass catalog's released pack and shared download rules.
    try:
        files = connection.execute(
            """
            SELECT f.id
              FROM wl_offers AS o
              JOIN wl_files AS f ON f.product_key = o.product_key
             WHERE o.product_id = ? AND o.kind = 'pack'
               AND o.in_pass = 1 AND o.pass_released = 1 AND f.transaction_id = ''
            """,
            (product_id,),
        )
        return any((_wallpaper_library.root / row[0]).is_file() for row in files)
    except sqlite3.OperationalError as error:
        if "no such table: wl_" in str(error):
            return False
        raise


@app.route("/product/<slug>")
def product(slug):
    with db() as c:
        p = c.execute(
            """
            SELECT p.*, c.name AS category_name, c.slug AS category_slug, c.visible AS category_visible
            FROM products p LEFT JOIN categories c ON c.id=p.category_id
            WHERE p.slug=? AND p.published=1
            """,
            (slug,),
        ).fetchone()
        if not p:
            historical = c.execute(
                """
                SELECT p.slug
                FROM product_slug_history h
                JOIN products p ON p.id=h.product_id
                WHERE h.old_slug=? AND p.published=1
                """,
                (slug,),
            ).fetchone()
            if historical:
                return redirect(url_for("product", slug=historical["slug"]), code=301)
            replacement_slug = {
                "chihuahua-dream-": "chihuahua-dreams-wallpaper-pack",
                "dog-dreams-ultimate-wallpaper-bundle-vol-2": "dog-dreams-ultimate-wallpaper-bundle-volume-2",
            }.get(slug)
            if replacement_slug:
                replacement = c.execute(
                    "SELECT slug FROM products WHERE slug=? AND published=1",
                    (replacement_slug,),
                ).fetchone()
                if replacement:
                    return redirect(url_for("product", slug=replacement["slug"]), code=301)
            abort(404)

        # LaifuDreams B3: prioritize published products from the same collection,
        # then featured/newer products as a safe fallback. Never recommend the
        # product currently being viewed.
        related = c.execute(
            """
            SELECT p.*, c.name AS category_name, c.slug AS category_slug, c.visible AS category_visible
            FROM products p LEFT JOIN categories c ON c.id=p.category_id
            WHERE p.published=1 AND p.id<>?
            ORDER BY
                CASE WHEN ? IS NOT NULL AND p.category_id=? THEN 0 ELSE 1 END,
                p.featured DESC,
                p.created_at DESC
            LIMIT 4
            """,
            (int(p["id"]), p["category_id"], p["category_id"]),
        ).fetchall()
        bundle_connections = _bundle_connections(c, int(p["id"]))
        standard_pack = p["category_slug"] != "bundles" and not bundle_connections["members"]
        catalog_lifetime_pack = (
            standard_pack and p["price_cents"] == 399
            and _released_lifetime_pack(c, int(p["id"]))
        )
    includes = [line.strip() for line in (p["includes_text"] or "").splitlines() if line.strip()]
    description_blocks = _product_description_blocks(p["description"])
    image_url = public_url(url_for("static", filename=f"products/{p['preview_filename']}")) if p["preview_filename"] else None
    safe_payhip_url = _safe_payhip_url(p["payhip_url"])
    checkout_destination = (
        _payhip_checkout_destination(
            safe_payhip_url,
            is_bundle=(p["category_slug"] == "bundles" or bool(bundle_connections["members"])),
        )
        if safe_payhip_url
        else ""
    )
    payhip_outbound_url = (
        _payhip_product_outbound_url(int(p["id"]), checkout_destination)
        if checkout_destination
        else ""
    )
    pass  # retired custom analytics
    return render_template(
        "product.html", catalog_lifetime_pack=catalog_lifetime_pack, catalog_full_device_set=standard_pack and _full_wallpaper_device_set(includes), p=p, includes=includes, description_blocks=description_blocks, related=related, bundle_connections=bundle_connections, payhip_outbound_url=payhip_outbound_url, payhip_direct_checkout=checkout_destination,
        meta_title=f"{p['title']} | LaifuDreams",
        meta_description=(
            "Give your phone a Corgi lock screen. Preview the playful Corgi artwork and compare the included phone, tablet, 4K desktop and square files."
            if slug == "corgi-dreams-wallpaper-pack"
            else _product_meta_summary(p["title"])
        ),
        og_type="product", product_price="%.2f" % (p["price_cents"] / 100), product_available=bool(payhip_outbound_url), canonical_url=public_url(f"/product/{slug}"),
        meta_image=image_url,
    )


@app.route("/go/payhip/custom/<tier>")
def payhip_custom_outbound(tier):
    destination = _your_pet_checkout_destination(tier)
    if not destination:
        abort(404)
    pass  # retired custom analytics
    response = redirect(destination, code=302)
    # A cached redirect must not keep checkout open after the pilot is disabled.
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@app.route("/go/payhip/store")
def payhip_store_outbound():
    pass  # retired custom analytics
    return redirect(PAYHIP_STORE_URL, code=302)


@app.route("/go/payhip/product/<int:product_id>")
def payhip_product_outbound(product_id):
    destination = request.args.get("destination", "")
    signature = request.args.get("signature", "")
    try:
        safe_destination = _validate_payhip_url(destination, allow_blank=False)
    except ValueError:
        abort(404)
    expected = _payhip_product_signature(product_id, safe_destination)
    if not signature or not secrets.compare_digest(signature, expected):
        abort(404)
    pass  # retired custom analytics
    return redirect(safe_destination, code=302)


# LaifuDreams S6: unique metadata for informational pages.
INFO_PAGE_METADATA = {
    "/gifts": (
        "Pet Wallpaper Gifts | LaifuDreams",
        "Give a custom pet wallpaper made from a favorite photo. See how gifting works, what to expect and how to order.",
    ),
    "/about": (
        "About LaifuDreams | Wallpapers & Digital Art",
        "Meet LaifuDreams, a digital-art brand currently focused on animal wallpapers and personalized pet portraits, with room for new styles and seasonal collections.",
    ),
    "/faq": (
        "Wallpaper Downloads FAQ | LaifuDreams",
        "Get help with ready-made wallpaper downloads and custom pet orders, including Payhip checkout, preview approval, email delivery and installation.",
    ),
    "/license": (
        "Personal Use License | LaifuDreams",
        "Read the LaifuDreams personal use license, including permitted use on your devices and restrictions on sharing, redistribution and commercial use.",
    ),
    "/privacy": (
        "Privacy & Pet Photos | LaifuDreams",
        "Learn how LaifuDreams handles pet photos, ChatGPT-assisted artwork, file retention, contact requests and store analytics, with checkout through Payhip.",
    ),
    "/terms": (
        "Digital Art Terms & Refunds | LaifuDreams",
        "Read LaifuDreams purchase terms for ready-made downloads and custom pet artwork, including delivery, preview approval, personal use and refund promises.",
    ),
    "/reviews": (
        "Pet Wallpaper Reviews | LaifuDreams",
        "Read what pet owners say about LaifuDreams custom pet wallpapers, and learn how we collect and publish reviews with permission.",
    ),
    "/delivery": (
        "Wallpaper Delivery & Files | LaifuDreams",
        "See when you receive your wallpaper: instant Payhip downloads for ready-made packs and the preview, approval and delivery timeline for custom pet orders.",
    ),
    "/contact": (
        "Contact & Wallpaper Requests | LaifuDreams",
        "Contact LaifuDreams for download help or suggest a wallpaper breed or theme. Support questions need a reply email; breed suggestions can be anonymous.",
    ),
}


def _info_page_metadata(path: str) -> dict:
    title, description = INFO_PAGE_METADATA[path]
    return {
        "meta_title": title,
        "meta_description": description,
        "canonical_url": public_url(path),
    }


@app.route("/about")
def about():
    return render_template("about.html", **_info_page_metadata("/about"))


@app.route("/faq")
def faq():
    return render_template("faq.html", **_info_page_metadata("/faq"))


@app.route("/license")
def license_page():
    return render_template("license.html", **_info_page_metadata("/license"))


@app.route("/privacy")
def privacy():
    return render_template("privacy.html", **_info_page_metadata("/privacy"))


@app.route("/gifts")
def gifts():
    card = os.path.join(app.static_folder or "", "downloads", "laifudreams-gift-card.pdf")
    return render_template(
        "gifts.html",
        gift_card_available=os.path.isfile(card),
        **_info_page_metadata("/gifts"),
    )


@app.route("/terms")
def terms():
    return render_template("terms.html", **_info_page_metadata("/terms"))


@app.route("/reviews")
def reviews_page():
    return render_template("reviews.html", **_info_page_metadata("/reviews"))


@app.route("/delivery")
def delivery_page():
    return render_template("delivery.html", **_info_page_metadata("/delivery"))


@app.route("/contact", methods=["GET", "POST"])
def contact():
    spanish = request.path == "/es/contacto"

    def show(guard, *, notify=False):
        if spanish:
            from laifudreams_es.registration import pilot_response
            return pilot_response("contact", form_guard=guard, prefill_notify=notify)
        return render_template("contact.html", form_guard=guard, prefill_notify=notify,
                               **_info_page_metadata("/contact"))

    def contact_redirect():
        return redirect(url_for("laifudreams_spanish_pilot.contact" if spanish else "contact"))

    if request.method == "POST":
        # Honeypot: silently accept bot-filled submissions without storing them.
        if (request.form.get("website") or "").strip():
            flash("Thanks! Your message has been received.")
            return contact_redirect()

        if not _contact_form_guard_valid(request.form.get("form_guard", "")):
            flash("Please review the form for a moment, then submit it again.")
            return show(_contact_form_guard(int(time.time()) - CONTACT_FORM_MIN_SECONDS)), 400

        try:
            values = _contact_form_values(request.form)
        except ValueError as exc:
            flash(str(exc))
            return show(_contact_form_guard(int(time.time()) - CONTACT_FORM_MIN_SECONDS)), 400

        client_key = _contact_client_key()
        cutoff = datetime.fromtimestamp(
            time.time() - CONTACT_RATE_LIMIT_WINDOW_SECONDS, timezone.utc
        ).isoformat(timespec="seconds")

        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            recent = c.execute(
                "SELECT COUNT(*) FROM contact_requests WHERE client_key=? AND created_at>=?",
                (client_key, cutoff),
            ).fetchone()[0]
            if int(recent) >= CONTACT_RATE_LIMIT_MAX_SUBMISSIONS:
                c.rollback()
                abort(429)
            c.execute(
                """
                INSERT INTO contact_requests(
                    request_type,name,email,subject,breed_theme,message,
                    client_key,is_read,created_at,read_at
                ) VALUES(?,?,?,?,?,?,?,0,?,NULL)
                """,
                (
                    values["request_type"], values["name"], values["email"],
                    values["subject"], values["breed_theme"], values["message"],
                    client_key, utcnow(),
                ),
            )
            c.commit()

        flash("Thanks! Your message has been received.")
        return contact_redirect()

    return show(_contact_form_guard(), notify=request.args.get("topic") == "preview-reopen")


@app.route("/robots.txt")
def robots_txt():
    body = (
        "User-agent: *\nAllow: /\nDisallow: /admin\n"
        f"Sitemap: {public_url('/sitemap.xml')}\n"
        f"Sitemap: {public_url('/blog/sitemap.xml')}\n"
    )
    return body, 200, {"Content-Type": "text/plain; charset=utf-8"}


# LaifuDreams AdSense authorized digital sellers
@app.route("/ads.txt")
def ads_txt():
    body = "google.com, pub-5642738886257906, DIRECT, f08c47fec0942fa0\n"
    return body, 200, {"Content-Type": "text/plain; charset=utf-8"}


# LaifuDreams S3 sitemap correctness
def _sitemap_lastmod(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return ""



def _pinterest_plain_text(value: str) -> str:
    """Return compact UTF-8-safe plain text for the Pinterest retail feed."""
    text = re.sub(r"<[^>]*>", " ", str(value or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:10000]


@app.route("/pinterest-feed.csv")
def pinterest_feed():
    """Public, read-only Pinterest retail catalog generated from published products."""
    with db() as c:
        rows = c.execute(
            """
            SELECT p.id,p.slug,p.title,p.description,p.price_cents,p.preview_filename,
                   p.payhip_url,c.name AS category_name
            FROM products p
            LEFT JOIN categories c ON c.id=p.category_id
            WHERE p.published=1
              AND p.price_cents>0
              AND TRIM(p.preview_filename)<>''
              AND TRIM(p.payhip_url)<>''
            ORDER BY p.id
            """
        ).fetchall()

    output = io.StringIO(newline="")
    writer = csv.writer(output, quoting=csv.QUOTE_ALL, lineterminator="\n")
    writer.writerow((
        "id", "title", "description", "link", "image_link",
        "price", "availability", "condition", "product_type", "google_product_category",
    ))
    for p in rows:
        description = _pinterest_plain_text(p["description"])
        if not description:
            description = _product_meta_summary(p["title"])
        category = _pinterest_plain_text(p["category_name"] or "Digital Wallpapers")[:1000]
        writer.writerow((
            f"laifudreams-{int(p['id'])}",
            str(p["title"] or "")[:500],
            description,
            public_url(f"/product/{p['slug']}"),
            public_url(f"/static/products/{p['preview_filename']}"),
            f"{int(p['price_cents']) / 100:.2f} USD",
            "in stock",
            "new",
            category,
            "5035",
        ))

    body = "\ufeff" + output.getvalue()
    return body, 200, {
        "Content-Type": "text/csv; charset=utf-8",
        "Content-Disposition": 'inline; filename="laifudreams-pinterest-feed.csv"',
    }

PUBLIC_SITEMAP_FIXED_PATHS = (
    "/bird-wallpapers",
    "/fish-wallpapers",
    "/gifts",
    "/daily-paw-drop",
    "/pet-wallpaper-preview",
    "/videos/christmas",
    "/videos/personalized-christmas-pet-wallpaper",
    "/static/pet-lock-screen-quiz.html",
    "/",
    "/shop",
    "/lifetime-pass",
    "/dog-videos",
    "/videos",
    "/free-wallpapers",
    "/guides",
    "/guides/pet-photos",
    "/guides/wallpaper-cropping",
    "/guides/wallpaper-setup",
    "/guides/bernie-and-jean-pierre",
    "/about",
    "/faq",
    "/contact",
    "/license",
    "/privacy",
    "/terms",
    "/reviews",
    "/delivery",
)


@app.route("/sitemap.xml")
def sitemap():
    entries = [(public_url(path), "") for path in PUBLIC_SITEMAP_FIXED_PATHS]
    entries.extend((public_url(path), "") for path in _keyword_gap_paths)
    with db() as c:
        categories = c.execute(
            """
            SELECT c.slug
            FROM categories c
            WHERE c.visible=1
              AND EXISTS (
                  SELECT 1 FROM products p
                  WHERE p.category_id=c.id AND p.published=1
              )
            ORDER BY c.sort_order,c.name
            """
        ).fetchall()
        products = c.execute(
            "SELECT slug,updated_at FROM products WHERE published=1 ORDER BY id"
        ).fetchall()

    if os.environ.get("LAIFUDREAMS_YOUR_PET_LAUNCH", "0").strip() == "1":
        entries.append((public_url("/your-pet-dreams"), ""))

    category_slugs = {row["slug"] for row in categories}
    entries.extend((public_url(f"/category/{r['slug']}"), "") for r in categories)
    if "animals" not in category_slugs and category_slugs.intersection({"dogs", "cats", "birds", "fish"}):
        entries.append((public_url("/category/animals"), ""))
    if cat_wallpaper_packs():
        entries.append((public_url("/cat-wallpapers"), ""))
    entries.extend(
        (public_url(f"/product/{r['slug']}"), _sitemap_lastmod(r["updated_at"]))
        for r in products
    )

    from video_hub import approved as _video_approved
    entries.extend((public_url("/videos/" + v["slug"]), "") for v in _video_approved())

    # LAIFUDREAMS-VIDEO-SITEMAP-V1
    from video_hub import public_paths as _watch_sitemap_paths
    _watch_existing = {loc for loc, _lastmod in entries}
    for _watch_path in _watch_sitemap_paths():
        _watch_url = public_url(_watch_path)
        if _watch_url not in _watch_existing:
            entries.append((_watch_url, ''))
            _watch_existing.add(_watch_url)
    # LAIFUDREAMS-SITEMAP-DEDUP-V1
    _journal_only = {
        public_url("/blog/do-poodles-shed"),
        public_url("/blog/puppy-schedule"),
    }
    entries = [
        (loc, lastmod) for loc, lastmod in entries
        if loc not in _journal_only
    ]
    root = ET.Element("urlset", {"xmlns": "http://www.sitemaps.org/schemas/sitemap/0.9"})
    for loc, lastmod in entries:
        url_node = ET.SubElement(root, "url")
        ET.SubElement(url_node, "loc").text = loc
        _ld_add_christmas_sitemap(url_node, loc, public_url)
        if lastmod:
            ET.SubElement(url_node, "lastmod").text = lastmod
    xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return xml, 200, {"Content-Type": "application/xml; charset=utf-8"}


# B9: authenticated event ingestion; never persist customer details or raw payloads.
PAYHIP_WEBHOOK_SIGNATURE_FILE = DATA / "payhip_webhook_signature.txt"

def _payhip_webhook_token():
    try:
        path = PAYHIP_WEBHOOK_SIGNATURE_FILE
        if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
            return ""
        if not path.resolve().is_relative_to(DATA.resolve()):
            return ""
        value = path.read_text().strip()
        return value if re.fullmatch(r"[a-f0-9]{64}", value) else ""
    except (OSError, UnicodeError):
        return ""

def _sales_integer(value, minimum=0, maximum=1000000000):
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError("Invalid integer")
    if not re.fullmatch(r"[0-9]{1,12}", str(value)):
        raise ValueError("Invalid integer")
    number = int(value)
    if not minimum <= number <= maximum:
        raise ValueError("Integer outside bounds")
    return number

def _sales_normalize(payload):
    if not isinstance(payload, dict) or payload.get("type") not in {"paid", "refunded"}:
        raise ValueError("Unsupported event")
    transaction = payload.get("id")
    if not isinstance(transaction, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", transaction):
        raise ValueError("Invalid transaction")
    currency = payload.get("currency")
    if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("Invalid currency")
    kind = payload["type"]
    price = _sales_integer(payload.get("price"))
    created = _sales_integer(payload.get("date" if kind == "paid" else "date_created"), 946684800, 4102444800)
    event_epoch = created if kind == "paid" else _sales_integer(payload.get("date_refunded"), created, 4102444800)
    if event_epoch > int(time.time()) + 86400:
        raise ValueError("Future event")
    amount = price if kind == "paid" else _sales_integer(payload.get("amount_refunded"), 1, price)
    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or not 1 <= len(raw_items) <= 100:
        raise ValueError("Invalid items")
    items = []
    for item in raw_items:
        if not isinstance(item, dict):
            raise ValueError("Invalid item")
        key = item.get("product_key")
        name = item.get("product_name")
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", key):
            raise ValueError("Invalid product key")
        if not isinstance(name, str) or not 1 <= len(name) <= 300 or any(ord(char)<32 or 0xD800<=ord(char)<=0xDFFF for char in name):
            raise ValueError("Invalid product name")
        items.append((key, name, _sales_integer(item.get("quantity"), 1, 10000)))
    items.sort()
    if len({item[0] for item in items}) != len(items):
        raise ValueError("Duplicate item")
    event_key = hashlib.sha256(json.dumps([transaction,kind,event_epoch,amount],separators=(",",":")).encode()).hexdigest()
    return transaction,currency,price,created,kind,event_epoch,amount,items,event_key

def _sales_store(event, payload):
    transaction,currency,price,created,kind,epoch,amount,items,key = event
    with db(timeout=5) as con:
        con.execute("BEGIN IMMEDIATE")
        order = con.execute("SELECT * FROM payhip_orders WHERE transaction_id=?",(transaction,)).fetchone()
        if order:
            prior = [(r['product_key'],r['quantity']) for r in con.execute("SELECT product_key,quantity FROM payhip_order_items WHERE transaction_id=? ORDER BY product_key",(transaction,))]
            if (order['currency'],order['price_cents'],order['created_epoch']) != (currency,price,created) or prior != [(i[0],i[2]) for i in items]:
                raise ValueError("Conflicting transaction")
        else:
            con.execute("INSERT INTO payhip_orders VALUES(?,?,?,?,?,?,?)",(transaction,currency,price,created,0,utcnow(),utcnow()))
            con.executemany("INSERT INTO payhip_order_items VALUES(?,?,?,?)",[(transaction,*i) for i in items])
        _wallpaper_library.link_order(con, transaction, payload)
        if con.execute("SELECT 1 FROM payhip_sales_events WHERE event_key=?",(key,)).fetchone():
            return "duplicate"
        if kind == "paid" and order and order['paid_seen']:
            raise ValueError("Conflicting paid event")
        con.execute("INSERT INTO payhip_sales_events VALUES(?,?,?,?,?,?)",(key,transaction,kind,epoch,amount,utcnow()))
        con.execute("UPDATE payhip_orders SET paid_seen=MAX(paid_seen,?),last_received=? WHERE transaction_id=?",(int(kind=='paid'),utcnow(),transaction))
    return "recorded"

def _sales_json_object(pairs):
    result = {}
    for key,value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result

@app.route("/api/payhip/webhook", methods=["POST"])
def payhip_sales_webhook():
    expected = _payhip_webhook_token()
    if not expected:
        return {"error":"Webhook not configured"},503
    if not request.is_json:
        return {"error":"JSON required"},415
    try:
        raw = request.get_data(cache=False)
        if len(raw)>65536:
            return {"error":"Request too large"},413
        payload = json.loads(raw,object_pairs_hook=_sales_json_object)
        supplied = payload.get("signature","") if isinstance(payload,dict) else ""
        if not isinstance(supplied,str) or not re.fullmatch(r"[a-f0-9]{64}",supplied) or not secrets.compare_digest(supplied,expected):
            return {"error":"Invalid verification"},401
        event = _sales_normalize(payload)
    except (ValueError,TypeError,UnicodeError,RecursionError):
        return {"error":"Invalid event"},400
    try:
        result = _sales_store(event, payload)
    except ValueError:
        return {"error":"Conflicting transaction; review in Payhip"},409
    except sqlite3.OperationalError:
        # Retries must remain possible; never acknowledge an uncommitted event.
        return {"error":"Temporarily unavailable"},503
    from pocket_star_v3 import process as process_pocket_star
    process_pocket_star(event, payload, result, db)
    _portal_invite_webhook(app, DB, event, payload, result)
    return {"status":result},200

_SALES_ROWS = '''WITH refunds AS (
 SELECT transaction_id, COUNT(*) reports, MAX(amount_cents) largest
 FROM payhip_sales_events WHERE kind='refunded' GROUP BY transaction_id
), resolved AS (
 SELECT o.*, COALESCE(r.reports,0) refund_reports,
 CASE WHEN COALESCE(r.reports,0)=0 THEN 0 WHEN r.largest=o.price_cents THEN o.price_cents
 WHEN r.reports=1 THEN r.largest ELSE NULL END refund_cents
 FROM payhip_orders o LEFT JOIN refunds r USING(transaction_id)
) '''

# LD-ADMIN-DAILY-VISITORS-V1
def _sales_report(selected):
    ranges={'7':('7 days',7),'30':('30 days',30),'90':('90 days',90),'all':('All received orders',None)}
    selected=selected if selected in ranges else '30'
    days=ranges[selected][1]
    since=int(time.time())-days*86400 if days else 0
    with db() as con:
        con.execute("PRAGMA query_only=ON")
        totals=[dict(r) for r in con.execute(_SALES_ROWS+'''SELECT currency,COUNT(*) orders,
          SUM(CASE WHEN price_cents>0 THEN 1 ELSE 0 END) charged_orders,
          SUM(CASE WHEN price_cents=0 THEN 1 ELSE 0 END) zero_dollar_orders,
          SUM(price_cents) gross, SUM(COALESCE(refund_cents,0)) refunds,
          SUM(CASE WHEN refund_cents IS NOT NULL THEN price_cents-refund_cents ELSE 0 END) resolved_sales,
          SUM(CASE WHEN refund_cents IS NULL THEN 1 ELSE 0 END) needs_review
          FROM resolved WHERE paid_seen=1 AND created_epoch>=? GROUP BY currency ORDER BY currency''',(since,))]
        recent=[dict(r) for r in con.execute(_SALES_ROWS+'''SELECT * FROM resolved WHERE created_epoch>=? ORDER BY created_epoch DESC,transaction_id LIMIT 100''',(since,))]
        units=[dict(r) for r in con.execute('''SELECT i.product_key,MAX(i.product_name) product_name,SUM(i.quantity) units,
          SUM(CASE WHEN o.price_cents>0 THEN i.quantity ELSE 0 END) charged_units,
          SUM(CASE WHEN o.price_cents=0 THEN i.quantity ELSE 0 END) zero_dollar_units
          FROM payhip_order_items i JOIN payhip_orders o USING(transaction_id)
          WHERE o.paid_seen=1 AND o.created_epoch>=? GROUP BY i.product_key ORDER BY units DESC,product_key LIMIT 50''',(since,))]
        last=con.execute("SELECT MAX(received_at) FROM payhip_sales_events").fetchone()[0]
    for row in recent:
        row["created_utc"] = datetime.fromtimestamp(row["created_epoch"], timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return dict(ranges=ranges,selected=selected,label=ranges[selected][0],totals=totals,recent=recent,units=units,last=last,configured=bool(_payhip_webhook_token()))

@app.template_filter("sales_money")
def _sales_money(amount):
    value=int(amount or 0)
    return f"{value//100:,}.{value%100:02d}"

@app.route("/admin/sales")
@admin_required
def admin_sales():
    report=_sales_report(request.args.get('range','30'))
    return render_template('admin.html',sales=report,meta_title='Sales | LaifuDreams Admin',robots_content='noindex,nofollow')


# LD-GROWTH-V3-2A
@app.route("/admin/growth", methods=["GET"])
@admin_required
def admin_growth_v3():
    selected = request.args.get("range", "30")
    if selected not in ("7", "30", "90", "all"):
        selected = "30"
    report = _sales_report(selected)
    # Only aggregates are passed to this template, never individual transactions.
    summary = {key: report[key] for key in ("ranges", "selected", "label", "totals", "units", "last", "configured")}
    # LD-GROWTH-V3-2B
    from growth_ga4_v32b import snapshot
    return render_template("admin_growth_v3.html", growth=summary, ga4=snapshot(selected),
                           meta_title="Growth & Conversions | LaifuDreams Admin",
                           robots_content="noindex,nofollow"), 200, {
        "Cache-Control": "private, no-store, max-age=0",
        "Referrer-Policy": "no-referrer",
        "X-Robots-Tag": "noindex, nofollow",
    }


# LD-ADMIN-ANALYTICS-NAV-V3
def _analytics_bookmark_headers(view):
    from functools import wraps
    from flask import make_response

    @wraps(view)
    def with_headers(*args, **kwargs):
        response = make_response(view(*args, **kwargs))
        response.headers["Cache-Control"] = "private, no-store, max-age=0"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        response.headers["X-LaifuDreams-Analytics"] = "bookmark-v3"
        return response

    return with_headers


@app.route("/admin/analytics", methods=["GET"], strict_slashes=False)
@_analytics_bookmark_headers
@admin_required
def admin_analytics_bookmark():
    from flask import redirect, request, url_for

    period = request.args.get("range")
    params = {"range": period} if period in ("7", "30", "90", "all") else {}
    return redirect(url_for("admin_growth_v3", **params), code=302)





# LaifuDreams S5: local, read-only SEO health checks (no external URL fetching).
SEO_HEALTH_BATCH_SIZE = 40
SEO_HEALTH_MAX_ROWS = 5000
SEO_HEALTH_SECONDS = 8


class SEOHealthParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_head = False
        self.in_title = False
        self.title_parts = []
        self.title_count = 0
        self.metas = {}
        self.canonicals = []
        self.jsonld = []
        self.json_buffer = None
        self.images = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "head":
            self.in_head = True
        if tag == "title" and self.in_head:
            self.in_title = True
            self.title_count += 1
        if tag == "meta" and self.in_head:
            key = (attrs.get("name") or attrs.get("property") or "").lower()
            self.metas.setdefault(key, []).append(attrs.get("content") or "")
        if tag == "link" and self.in_head and "canonical" in (attrs.get("rel") or "").lower().split():
            self.canonicals.append(attrs.get("href") or "")
        if tag == "script" and (attrs.get("type") or "").lower() == "application/ld+json":
            self.json_buffer = []
        if tag == "img":
            if not (getattr(self, "allow_quiz_placeholder", False) and attrs.get("id") == "art" and "hidden" in attrs and not (attrs.get("src") or "").strip()):
                self.images.add(attrs.get("src") or "")

    def handle_endtag(self, tag):
        if tag == "head":
            self.in_head = False
        if tag == "title":
            self.in_title = False
        if tag == "script" and self.json_buffer is not None:
            self.jsonld.append("".join(self.json_buffer))
            self.json_buffer = None

    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data)
        if self.json_buffer is not None:
            self.json_buffer.append(data)


# LaifuDreams SEO Health V2.1
def _seo_image_issue(value, local_get=None):
    """Check bounded local image bytes; never fetch a URL or decode full pixels."""
    try:
        parts = urlsplit(value)
        if value in ('https://builtbyindies.com/badge/6d608a38-55ba-4665-9165-8fba92c60c94.svg', 'https://sitepatent.com/api/badge?style=classic', 'https://codetrendy.com/api/badge?style=classic', 'https://mediapronet.com/api/badge?style=classic'):
            return ("info", "Approved external directory badge; availability is not checked locally.")
        if (not parts.scheme and not parts.netloc and not parts.query and not parts.fragment
                or parts.scheme == "https" and parts.netloc == "laifudreams.com"
                and not parts.query and not parts.fragment):
            if re.fullmatch(r"/daily-paw-drop/preview/\d{4}-\d{2}-\d{2}-\d{1,12}-[a-f0-9]{24,64}", parts.path):
                if local_get is None:
                    return ("warning", "Daily Paw Drop preview needs a local route check.")
                response = local_get(parts.path)
                try:
                    if response.status_code != 200 or not response.mimetype.startswith("image/"):
                        return ("error", f"Daily Paw Drop preview did not return an image (HTTP {response.status_code}).")
                    if response.content_length is not None and response.content_length > 20 * 1024 * 1024:
                        return ("warning", "Daily Paw Drop preview exceeds the inspection limit.")
                    # Iterate rather than reading an unbounded response into memory.
                    payload = bytearray()
                    for chunk in response.response:
                        payload.extend(chunk)
                        if len(payload) > 20 * 1024 * 1024:
                            return ("warning", "Daily Paw Drop preview exceeds the inspection limit.")
                    with Image.open(io.BytesIO(payload)) as img:
                        if img.width * img.height > 40_000_000:
                            return ("warning", "Daily Paw Drop preview exceeds the pixel inspection limit.")
                        img.verify()
                    return None
                finally:
                    response.close()
        if parts.scheme or parts.netloc:
            if parts.scheme != "https" or parts.netloc != "laifudreams.com":
                return ("warning", "External/noncanonical image cannot be verified locally.")
        decoded = unquote(parts.path)
        if not decoded.startswith("/static/") or "\\" in decoded:
            return ("error", "Image URL is not a supported local static path.")
        root = (BASE / "static").resolve()
        path = (root / decoded[len("/static/"):]).resolve()
        if root not in path.parents:
            return ("error", "Image path escapes the static directory.")
        if not path.is_file():
            return ("error", "Image file is missing.")
        if path.stat().st_size > 20 * 1024 * 1024:
            return ("warning", "Image exceeds the 20 MB inspection limit; integrity was not checked.")
        with Image.open(path) as img:
            if img.width * img.height > 40_000_000:
                return ("warning", "Image exceeds the 40 MP inspection limit; integrity was not checked.")
            img.verify()
    except Exception:
        return ("error", "Image could not be read as a valid image.")
    return None


def _seo_check_html(body, canonical, indexable, kind, headers, image_cache, local_get=None):
    parser = SEOHealthParser()
    parser.allow_quiz_placeholder = canonical == 'https://laifudreams.com/static/pet-lock-screen-quiz.html'
    parser.feed(body)
    issues = []
    def add(level, message):
        issues.append((level, message))
    title = "".join(parser.title_parts).strip()
    description = parser.metas.get("description", [])
    if parser.title_count != 1 or not title:
        add("error", "Expected one nonempty page title.")
    if len(description) != 1 or not description[0].strip():
        add("error", "Expected one nonempty meta description.")
    elif description[0] == "Beautiful wallpapers, downloadable art, printables and visual packs from LaifuDreams.":
        add("warning", "Uses the global description. Add unique page metadata in S6.")
    if parser.canonicals != [canonical]:
        add("error", "Canonical is missing, duplicated, or does not match this page's intended URL.")
    robots_values = parser.metas.get("robots", []) + parser.metas.get("googlebot", [])
    robots_values.append(headers.get("X-Robots-Tag", ""))
    directives = {v.strip().lower() for value in robots_values for v in value.split(",")}
    blocked = bool({"noindex", "none"} & directives)
    if indexable and blocked:
        add("error", "An indexable page has a noindex directive.")
    if not indexable and "noindex" not in directives:
        add("error", "This filtered or empty page must have noindex.")
    if {"nofollow", "none"} & directives:
        add("warning", "Links are marked nofollow; this storefront expects follow.")
    if len(parser.metas.get("robots", [])) > 1:
        add("warning", "Multiple robots meta tags need review.")
    if "none" in parser.metas.get("robots", []) or any(v.lower() == "null" for v in robots_values):
        add("warning", "Review unexpected robots metadata.")
    for key in ("og:title", "og:description", "og:url", "og:image", "twitter:card", "twitter:title", "twitter:description", "twitter:image"):
        values = parser.metas.get(key, [])
        if len(values) != 1 or not values[0].strip():
            add("warning", f"Missing or duplicate social metadata: {key}.")
    if parser.metas.get("og:url") != [canonical]:
        add("error", "Open Graph URL does not match the canonical.")
    objects = []
    try:
        for raw in parser.jsonld:
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("Expected an object")
            graph = data.get("@graph", [data])
            if not isinstance(graph, list) or any(not isinstance(x, dict) for x in graph):
                raise ValueError("Invalid graph")
            objects.extend(graph)
        types = {x.get("@type") for x in objects if isinstance(x.get("@type"), str)}
        needed = {"WebSite", "Organization"}
        if kind == "product":
            needed.update(("Product", "BreadcrumbList"))
        if kind == "category":
            needed.add("BreadcrumbList")
        if not needed.issubset(types):
            add("error", "JSON-LD is missing required types: " + ", ".join(sorted(needed - types)) + ".")
        for item in objects:
            if item.get("@type") == "Product":
                if not item.get("name") or item.get("url") != canonical:
                    add("error", "Product JSON-LD has a missing name or incorrect URL.")
                offer = item.get("offers")
                if offer is not None and (not isinstance(offer, dict) or offer.get("@type") != "Offer" or offer.get("url") != canonical):
                    add("error", "Product Offer JSON-LD is malformed or uses an incorrect URL.")
            if item.get("@type") == "BreadcrumbList":
                entries = item.get("itemListElement")
                if not isinstance(entries, list) or not entries or any(not isinstance(x, dict) or x.get("position") != i + 1 or not x.get("name") for i, x in enumerate(entries)) or entries[-1].get("item") != canonical:
                    add("error", "Breadcrumb JSON-LD is malformed or ends at the wrong URL.")
    except (ValueError, TypeError, RecursionError):
        add("error", "JSON-LD could not be parsed as valid structured data.")
    images = set(parser.images)
    for key in ("og:image", "twitter:image"):
        images.update(parser.metas.get(key, []))
    for value in sorted(images):
        if value not in image_cache:
            image_cache[value] = _seo_image_issue(value, local_get)
        issue = image_cache[value]
        if issue:
            add(issue[0], issue[1] + " URL: " + value[:180])
    return issues, title, description[0].strip() if len(description) == 1 else ""


def _seo_health_report(batch=1):
    started = time.monotonic()
    rows = []
    def row(label, path, issues, edit_url=""):
        status = "error" if any(x[0] == "error" for x in issues) else "warning" if any(x[0] == "warning" for x in issues) else "pass"
        rows.append({"label": label, "path": path, "status": status, "issues": issues, "edit_url": edit_url})
    # This snapshot never writes. Internal anonymous requests explicitly opt out
    # of analytics and never inherit the admin's cookies or proxy headers.
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=1)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA query_only=ON")
        con.execute("BEGIN")
        products = [dict(x) for x in con.execute("SELECT * FROM products WHERE published=1 ORDER BY id LIMIT ?", (SEO_HEALTH_MAX_ROWS + 1,))]
        categories = [dict(x) for x in con.execute("SELECT c.*, (SELECT COUNT(*) FROM products p WHERE p.category_id=c.id AND p.published=1) AS product_count FROM categories c WHERE visible=1 ORDER BY c.id LIMIT ?", (SEO_HEALTH_MAX_ROWS + 1,))]
        history = [dict(x) for x in con.execute("SELECT h.old_slug,p.slug,p.id,p.published FROM product_slug_history h JOIN products p ON p.id=h.product_id ORDER BY h.old_slug LIMIT ?", (SEO_HEALTH_MAX_ROWS + 1,))]
        drafts = con.execute("SELECT COUNT(*) FROM products WHERE published=0").fetchone()[0]
    finally:
        con.close()
    limited = any(len(x) > SEO_HEALTH_MAX_ROWS for x in (products, categories, history))
    products, categories, history = (x[:SEO_HEALTH_MAX_ROWS] for x in (products, categories, history))
    if limited:
        row("Coverage limit", "", [("warning", "Catalog snapshot exceeded 5,000 rows. Sitemap coverage is incomplete; a larger-catalog audit is required.")])
    if public_url("/") != "https://laifudreams.com/":
        row("Canonical host", "", [("error", "Public base URL differs from https://laifudreams.com. Review configuration before changing it.")])
    else:
        row("Canonical host", "", [])
    specs = []
    for c in categories:
        specs.append(("category", c["name"], c["slug"], c))
    for p in products:
        specs.append(("product", p["title"], p["slug"], p))
    for h in history:
        specs.append(("redirect", "Old product slug", h["old_slug"], h))
    batches = max(1, (len(specs) + SEO_HEALTH_BATCH_SIZE - 1) // SEO_HEALTH_BATCH_SIZE)
    batch = min(max(1, batch), batches)
    selected = specs[(batch - 1) * SEO_HEALTH_BATCH_SIZE:batch * SEO_HEALTH_BATCH_SIZE]
    client = app.test_client(use_cookies=False)
    def get(path):
        return client.get(path, base_url="https://laifudreams.com", headers={"DNT": "1", "Sec-GPC": "1", "User-Agent": "LaifuDreamsSEOHealth/1.0"}, follow_redirects=False)
    image_cache = {}
    seen_titles, seen_descriptions = {}, {}
    checked = 0
    def check_page(label, path, canonical, indexable=True, kind="page", extra=None, edit_url=""):
        nonlocal checked
        issues = list(extra or [])
        try:
            response = get(path)
            checked += 1
            if response.status_code != 200:
                issues.append(("error", f"Page returned HTTP {response.status_code}; expected 200."))
            elif len(response.data) > 2 * 1024 * 1024:
                issues.append(("warning", "Page exceeds the 2 MB inspection limit; metadata not checked."))
            else:
                found, title, description = _seo_check_html(response.get_data(as_text=True), canonical, indexable, kind, response.headers, image_cache, get)
                issues.extend(found)
                if indexable and kind != "pagination":
                    for value, seen, name in ((title, seen_titles, "title"), (description, seen_descriptions, "description")):
                        if value and value in seen:
                            issues.append(("warning", f"Duplicate {name} within this scan; also used by {seen[value]}."))
                        elif value:
                            seen[value] = path
        except Exception:
            app.logger.exception("SEO Health page check failed")
            issues.append(("error", "Page inspection failed. Review the application log."))
        row(label, path, issues, edit_url)
    for path in PUBLIC_SITEMAP_FIXED_PATHS:
        check_page("Home" if path == "/" else path[1:].title(), path, public_url(path))
    check_page("Shop pagination", "/shop?page=2", public_url("/shop?page=2" if len(products) > 12 else "/shop"), kind="pagination")
    check_page("Filtered shop", "/shop?category=__seo_health_probe__", public_url("/shop"), False)
    for kind, label, slug, data in selected:
        if time.monotonic() - started > SEO_HEALTH_SECONDS:
            row("Time limit", "", [("warning", "Scan reached its time budget. Some items in this batch were not checked; retry or use a smaller catalog audit.")])
            break
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug or ""):
            row(label, "", [("error", "Slug is not a clean lowercase URL segment. Review it in admin; preserve old links.")])
            continue
        path = f"/{'product' if kind == 'redirect' else kind}/{slug}"
        if kind == "redirect":
            try:
                response = get(path)
                expected_status = 301 if data["published"] else 404
                okay = response.status_code == expected_status
                if data["published"]:
                    okay = okay and response.headers.get("Location") == "/product/" + data["slug"]
                row(label, path, [] if okay else [("error", "Old slug must redirect once to the current published product, or return 404 for a draft.")])
            except Exception:
                row(label, path, [("error", "Old-slug check failed.")])
            continue
        extra = []
        if not str(data["description"]).strip():
            extra.append(("warning", "Description is empty in the catalog."))
        if kind == "product":
            if not data["preview_filename"]:
                extra.append(("error", "Published product has no preview image."))
            if slug != slugify(data["title"]):
                extra.append(("warning", "Slug differs from the title-based suggestion. Review only; an existing stable slug may be intentional."))
            edit_url = url_for("admin_product_edit", product_id=data["id"])
        else:
            edit_url = url_for("admin_categories")
            if not data["product_count"]:
                extra.append(("warning", "Empty category: noindex and sitemap exclusion are expected. Add products or hide it from navigation."))
        check_page(label, path, public_url(path), kind == "product" or bool(data["product_count"]), kind, extra, edit_url)
    sitemap_issues = []
    try:
        response = get("/sitemap.xml")
        if response.status_code != 200 or len(response.data) > 4 * 1024 * 1024:
            raise ValueError("Unavailable or oversized sitemap")
        tree = ET.fromstring(response.data)
        ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
        if tree.tag != ns + "urlset":
            raise ValueError("Invalid sitemap root")
        nodes = tree.findall(ns + "url")
        urls = []
        for node in nodes:
            locs = node.findall(ns + "loc")
            if len(locs) != 1 or not locs[0].text:
                raise ValueError("Invalid sitemap location")
            urls.append(locs[0].text)
        expected = {public_url(p) for p in PUBLIC_SITEMAP_FIXED_PATHS}
        if os.environ.get("LAIFUDREAMS_YOUR_PET_LAUNCH", "0").strip() == "1":
            expected.add(public_url("/your-pet-dreams"))
        expected.update(public_url("/product/" + p["slug"]) for p in products)
        expected.update(public_url("/category/" + c["slug"]) for c in categories if c["product_count"])
        # LAIFUDREAMS-VIDEO-SITEMAP-SEO-V1
        from video_hub import public_paths as _watch_expected_paths
        expected.update(public_url(p) for p in _watch_expected_paths())
        if len(urls) != len(set(urls)):
            sitemap_issues.append(("error", "Sitemap contains duplicate URLs."))
        # LaifuDreams SEO Health V2.3 sitemap expectations
        # Intentional public editorial and discovery pages.
        expected.update(public_url(p) for p in ('/artist-dog-portraits', '/bichon-frise-poodle-mix', '/bichon-poodle', '/cat-wallpapers', '/dog-breed-bichon-poodle-cross', '/dog-painted-portraits', '/dog-wallpapers/breeds', '/gift-for-someone-who-lost-a-dog', '/gifts-for-person-whose-dog-died', '/guides/print-your-pet-wallpapers', '/pet-art-guides', '/poochon-white', '/what-is-a-cavoodle-dog', '/what-is-a-spoodle'))
        # Normalize expected video slugs only; never normalize actual sitemap entries.
        from laifu_public_link_updates import VIDEO_SLUGS as _seo_public_video_slugs
        for _old, _new in _seo_public_video_slugs.items():
            _old_url = public_url("/videos/" + _old)
            if _old_url in expected:
                expected.remove(_old_url)
                expected.add(public_url("/videos/" + _new))
        if not limited and set(urls) != expected:
            sitemap_issues.append(("error", f"Sitemap differs from published catalog: {len(expected-set(urls))} missing, {len(set(urls)-expected)} unexpected URL(s)."))
            for missing_url in sorted(expected - set(urls))[:50]:
                sitemap_issues.append(("error", "Missing sitemap URL: " + missing_url))
            for unexpected_url in sorted(set(urls) - expected)[:50]:
                sitemap_issues.append(("error", "Unexpected sitemap URL: " + unexpected_url))
            if len(expected - set(urls)) > 50 or len(set(urls) - expected) > 50:
                sitemap_issues.append(("warning", "URL detail list capped at 50 per group."))
        if any(not u.startswith("https://laifudreams.com/") or urlsplit(u).query or urlsplit(u).fragment for u in urls):
            sitemap_issues.append(("error", "Sitemap contains a noncanonical host or query/fragment URL."))
        if limited:
            sitemap_issues.append(("warning", "Full sitemap membership comparison skipped because the catalog snapshot is incomplete."))
    except Exception:
        sitemap_issues.append(("error", "Sitemap could not be read as valid, bounded XML."))
    row("Sitemap coverage", "/sitemap.xml", sitemap_issues)
    counts = {status: sum(r["status"] == status for r in rows) for status in ("pass", "warning", "error")}
    rows.sort(key=lambda r: {"error": 0, "warning": 1, "pass": 2}[r["status"]])
    return {"rows": rows, "counts": counts, "checked_at": utcnow(), "seconds": round(time.monotonic()-started, 2), "checked_pages": checked, "published": len(products), "drafts": drafts, "batch": batch, "batches": batches, "total_items": len(specs)}


@app.route("/admin/seo")
@admin_required
def admin_seo():
    try:
        batch = max(1, int(request.args.get("batch", "1")))
    except (TypeError, ValueError):
        batch = 1
    report = _seo_health_report(batch)
    return render_template("admin.html", seo_health=report, meta_title="SEO Health | LaifuDreams Admin", robots_content="noindex,nofollow")


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    hash_value = _admin_hash()

    if request.method == "POST":
        client_key = _admin_login_client_key()

        if _admin_login_failure_count(client_key) >= ADMIN_LOGIN_MAX_FAILURES:
            flash("Too many failed login attempts. Try again in about 15 minutes.")
            return render_template(
                "admin_login.html",
                configured=bool(hash_value),
                meta_title="Admin Login | LaifuDreams",
                robots_content="noindex,nofollow",
            ), 429

        if not hash_value:
            flash("Admin password has not been configured. Run the installer/setup first.")
        elif check_password_hash(hash_value, request.form.get("password", "")):
            _clear_admin_login_failures(client_key)
            session.clear()
            session["laifudreams_admin"] = True
            session["csrf_token"] = secrets.token_urlsafe(24)
            return redirect(_safe_next(request.args.get("next")))
        else:
            failures = _record_admin_login_failure(client_key)
            if failures >= ADMIN_LOGIN_MAX_FAILURES:
                flash("Too many failed login attempts. Try again in about 15 minutes.")
                return render_template(
                    "admin_login.html",
                    configured=bool(hash_value),
                    meta_title="Admin Login | LaifuDreams",
                    robots_content="noindex,nofollow",
                ), 429
            flash("Incorrect password.")

    return render_template(
        "admin_login.html",
        configured=bool(hash_value),
        meta_title="Admin Login | LaifuDreams",
        robots_content="noindex,nofollow",
    )


@app.route("/admin/logout", methods=["POST"])
@admin_required
def admin_logout():
    session.clear()
    return redirect(url_for("home"))


@app.route("/admin")
@admin_required
def admin():
    # LaifuDreams B5: bounded admin-side search/filtering keeps a growing catalog
    # manageable without changing public storefront behavior or schema v8.
    search_query = re.sub(r"\s+", " ", request.args.get("q", "").strip())[:ADMIN_PRODUCT_SEARCH_MAX]
    status_filter = request.args.get("status", "all").strip().lower()
    readiness_filter = request.args.get("readiness", "all").strip().lower()
    sort_key = request.args.get("sort", "updated").strip().lower()
    category_raw = request.args.get("category", "").strip()
    if status_filter not in ADMIN_PRODUCT_STATUS_FILTERS:
        status_filter = "all"
    if readiness_filter not in ADMIN_PRODUCT_READINESS_FILTERS:
        readiness_filter = "all"
    if sort_key not in ADMIN_PRODUCT_SORTS:
        sort_key = "updated"
    try:
        category_filter = int(category_raw) if category_raw else None
        if category_filter is not None and category_filter <= 0:
            category_filter = None
    except ValueError:
        category_filter = None

    with db() as c:
        categories = c.execute("SELECT * FROM categories ORDER BY sort_order,name").fetchall()
        where_parts = []
        args = []
        if category_filter is not None:
            where_parts.append("p.category_id=?")
            args.append(category_filter)
        if status_filter == "published":
            where_parts.append("p.published=1")
        elif status_filter == "draft":
            where_parts.append("p.published=0")
        elif status_filter == "featured":
            where_parts.append("p.featured=1")
        if search_query:
            for term in search_query.split()[:8]:
                escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                pattern = f"%{escaped}%"
                where_parts.append(
                    "(p.title LIKE ? ESCAPE '\\' OR p.slug LIKE ? ESCAPE '\\' OR "
                    "p.description LIKE ? ESCAPE '\\' OR COALESCE(c.name,'') LIKE ? ESCAPE '\\')"
                )
                args.extend((pattern, pattern, pattern, pattern))
        where = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""
        rows = c.execute(
            f"""
            SELECT p.*, c.name AS category_name
            FROM products p LEFT JOIN categories c ON c.id=p.category_id
            {where}
            ORDER BY {ADMIN_PRODUCT_SORTS[sort_key]}
            """,
            args,
        ).fetchall()
        count_row = c.execute(
            """
            SELECT COUNT(*) AS total,
                   COALESCE(SUM(CASE WHEN published=1 THEN 1 ELSE 0 END),0) AS published,
                   COALESCE(SUM(CASE WHEN published=0 THEN 1 ELSE 0 END),0) AS drafts,
                   COALESCE(SUM(CASE WHEN featured=1 THEN 1 ELSE 0 END),0) AS featured
            FROM products
            """
        ).fetchone()

    products = []
    for row in rows:
        item = dict(row)
        item["is_new"] = is_new_product(item["created_at"])
        item["readiness_issues"] = _product_readiness_issues(item)
        item["payhip_label"] = _product_payhip_label(item["payhip_url"])
        if status_filter == "new" and not item["is_new"]:
            continue
        if readiness_filter == "ready" and item["readiness_issues"]:
            continue
        if readiness_filter == "attention" and not item["readiness_issues"]:
            continue
        products.append(item)

    admin_counts = dict(count_row)
    return render_template(
        "admin.html", products=products, categories=categories, admin_counts=admin_counts,
        search_query=search_query, status_filter=status_filter, readiness_filter=readiness_filter,
        category_filter=category_filter, sort_key=sort_key,
        meta_title="Admin | LaifuDreams", robots_content="noindex,nofollow",
    )


@app.route("/admin/bundles", methods=["GET", "POST"])
@admin_required
def admin_bundles():
    with db() as c:
        bundles = c.execute(
            """SELECT p.*, COUNT(bm.member_product_id) AS member_count
               FROM products p LEFT JOIN categories cat ON cat.id=p.category_id
               LEFT JOIN bundle_members bm ON bm.bundle_product_id=p.id
               WHERE cat.slug='bundles' OR EXISTS(SELECT 1 FROM bundle_members x WHERE x.bundle_product_id=p.id)
               GROUP BY p.id ORDER BY p.title COLLATE NOCASE"""
        ).fetchall()
        raw = request.values.get("bundle", "").strip()
        try:
            selected_id = int(raw) if raw else (int(bundles[0]["id"]) if bundles else None)
        except ValueError:
            selected_id = None
        selected = c.execute("SELECT * FROM products WHERE id=?", (selected_id,)).fetchone() if selected_id else None
        if selected and request.method == "POST":
            ids=[]
            for value in request.form.getlist("member_id"):
                try:
                    pid=int(value)
                except ValueError:
                    continue
                if pid != selected_id and pid not in ids:
                    ids.append(pid)
            valid={int(r[0]) for r in c.execute("SELECT id FROM products WHERE id<>?", (selected_id,)).fetchall()}
            if any(pid not in valid for pid in ids):
                abort(400)
            c.execute("BEGIN IMMEDIATE")
            c.execute("DELETE FROM bundle_members WHERE bundle_product_id=?", (selected_id,))
            for order,pid in enumerate(ids, start=1):
                c.execute("INSERT INTO bundle_members(bundle_product_id,member_product_id,sort_order,label) VALUES(?,?,?,?)", (selected_id,pid,order,""))
            c.commit()
            flash(f"Bundle membership updated ({len(ids)} products).")
            return redirect(url_for("admin_bundles", bundle=selected_id))
        products = c.execute(
            """SELECT p.id,p.title,p.slug,p.price_cents,p.published,c.name AS category_name,
                      CASE WHEN bm.member_product_id IS NULL THEN 0 ELSE 1 END AS selected_member,
                      COALESCE(bm.sort_order,999999) AS member_order
               FROM products p LEFT JOIN categories c ON c.id=p.category_id
               LEFT JOIN bundle_members bm ON bm.member_product_id=p.id AND bm.bundle_product_id=?
               WHERE p.id<>COALESCE(?, -1)
               ORDER BY selected_member DESC, member_order, p.title COLLATE NOCASE""",
            (selected_id, selected_id),
        ).fetchall()
        total = sum(int(r["price_cents"]) for r in products if r["selected_member"])
    return render_template("admin_bundles.html", bundles=bundles, selected=selected, products=products, member_total_cents=total, meta_title="Bundles | LaifuDreams", robots_content="noindex,nofollow")


@app.route("/admin/categories", methods=["GET", "POST"])
@admin_required
def admin_categories():
    edit_id_raw = (request.args.get("edit") or "").strip()
    edit_id = None
    if edit_id_raw:
        try:
            edit_id = int(edit_id_raw)
        except ValueError:
            abort(404)
        if edit_id <= 0:
            abort(404)

    with db() as c:
        edit_category = None
        if edit_id is not None:
            edit_category = c.execute("SELECT * FROM categories WHERE id=?", (edit_id,)).fetchone()
            if not edit_category:
                abort(404)

        if request.method == "POST":
            category_id_raw = (request.form.get("category_id") or "").strip()
            try:
                values = _category_form_values(request.form)
                c.execute("BEGIN IMMEDIATE")
                if category_id_raw:
                    try:
                        category_id = int(category_id_raw)
                    except ValueError as exc:
                        raise ValueError("Please choose a valid category.") from exc
                    existing = c.execute(
                        "SELECT * FROM categories WHERE id=?", (category_id,)
                    ).fetchone()
                    if not existing:
                        c.rollback()
                        abort(404)
                    c.execute(
                        """
                        UPDATE categories
                        SET name=?,description=?,sort_order=?,visible=?
                        WHERE id=?
                        """,
                        (
                            values["name"], values["description"],
                            values["sort_order"], values["visible"], category_id,
                        ),
                    )
                    message = "Category updated. Its public URL slug was kept unchanged."
                else:
                    slug = _unique_category_slug(c, values["name"])
                    c.execute(
                        """
                        INSERT INTO categories(slug,name,description,sort_order,visible)
                        VALUES(?,?,?,?,?)
                        """,
                        (
                            slug, values["name"], values["description"],
                            values["sort_order"], values["visible"],
                        ),
                    )
                    message = "Category created."
                c.commit()
                flash(message)
                return redirect(url_for("admin_categories"))
            except sqlite3.IntegrityError:
                c.rollback()
                flash("That category name conflicts with an existing category.")
            except ValueError as exc:
                c.rollback()
                flash(str(exc))

        categories = c.execute(
            """
            SELECT c.*,
                   COUNT(p.id) AS product_count,
                   COALESCE(SUM(CASE WHEN p.published=1 THEN 1 ELSE 0 END),0) AS published_count
            FROM categories c
            LEFT JOIN products p ON p.category_id=c.id
            GROUP BY c.id
            ORDER BY c.sort_order,c.name
            """
        ).fetchall()
        if edit_id is not None:
            edit_category = c.execute("SELECT * FROM categories WHERE id=?", (edit_id,)).fetchone()

    return render_template(
        "admin_categories.html",
        categories=categories,
        edit_category=edit_category,
        meta_title="Categories | LaifuDreams Admin",
        robots_content="noindex,nofollow",
    )


@app.route("/admin/category/<int:category_id>/delete", methods=["POST"])
@admin_required
def admin_category_delete(category_id):
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        category_row = c.execute(
            "SELECT id,name FROM categories WHERE id=?", (category_id,)
        ).fetchone()
        if not category_row:
            c.rollback()
            abort(404)
        product_count = int(
            c.execute(
                "SELECT COUNT(*) FROM products WHERE category_id=?", (category_id,)
            ).fetchone()[0]
        )
        if product_count:
            c.rollback()
            flash(
                f"Cannot delete {category_row['name']}: {product_count} product"
                f"{'s' if product_count != 1 else ''} still use this category. "
                "Move those products first, or hide the category instead."
            )
            return redirect(url_for("admin_categories"))
        c.execute("DELETE FROM categories WHERE id=?", (category_id,))
        c.commit()
    flash("Category deleted.")
    return redirect(url_for("admin_categories"))




@app.route("/admin/requests")
@admin_required
def admin_requests():
    status_filter = (request.args.get("status") or "unread").strip().lower()
    type_filter = (request.args.get("type") or "all").strip().lower()
    if status_filter not in {"all", "unread", "read"}:
        status_filter = "unread"
    if type_filter not in {"all", "support", "wallpaper"}:
        type_filter = "all"

    clauses = []
    params: list[object] = []
    if status_filter == "unread":
        clauses.append("is_read=0")
    elif status_filter == "read":
        clauses.append("is_read=1")
    if type_filter != "all":
        clauses.append("request_type=?")
        params.append(type_filter)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""

    with db() as c:
        rows = c.execute(
            "SELECT * FROM contact_requests" + where + " ORDER BY created_at DESC,id DESC LIMIT 500",
            tuple(params),
        ).fetchall()
        unread_count = int(
            c.execute("SELECT COUNT(*) FROM contact_requests WHERE is_read=0").fetchone()[0]
        )

    return render_template(
        "admin_requests.html",
        requests=rows,
        status_filter=status_filter,
        type_filter=type_filter,
        unread_count=unread_count,
        meta_title="Contact Requests | LaifuDreams Admin",
        robots_content="noindex,nofollow",
    )


@app.route("/admin/requests/<int:request_id>")
@admin_required
def admin_request_detail(request_id):
    status_filter = (request.args.get("status") or "unread").strip().lower()
    type_filter = (request.args.get("type") or "all").strip().lower()
    if status_filter not in {"all", "unread", "read"}:
        status_filter = "unread"
    if type_filter not in {"all", "support", "wallpaper"}:
        type_filter = "all"
    with db() as c:
        message = c.execute("SELECT * FROM contact_requests WHERE id=?", (request_id,)).fetchone()
    if message is None:
        abort(404)
    return render_template(
        "admin_requests.html", message=message,
        status_filter=status_filter, type_filter=type_filter,
        meta_title="Read Message | LaifuDreams Admin",
        robots_content="noindex,nofollow",
    )


@app.route("/admin/requests/<int:request_id>/<action>", methods=["POST"])
@admin_required
def admin_request_action(request_id, action):
    if action not in {"read", "unread", "delete"}:
        abort(404)

    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT id FROM contact_requests WHERE id=?", (request_id,)).fetchone()
        if not row:
            c.rollback()
            abort(404)
        if action == "delete":
            c.execute("DELETE FROM contact_requests WHERE id=?", (request_id,))
            message = "Request deleted."
        elif action == "read":
            c.execute(
                "UPDATE contact_requests SET is_read=1,read_at=? WHERE id=?",
                (utcnow(), request_id),
            )
            message = "Request marked read."
        else:
            c.execute(
                "UPDATE contact_requests SET is_read=0,read_at=NULL WHERE id=?",
                (request_id,),
            )
            message = "Request marked unread."
        c.commit()

    flash(message)
    return redirect(_safe_next(request.form.get("next"), url_for("admin_requests")))


# B8: reviewed Payhip product imports. No remote scripts or remote images execute.
PAYHIP_IMPORT_LIMIT = 2 * 1024 * 1024


def _payhip_import_key(value):
    safe = _validate_payhip_url(value, allow_blank=False)
    parts = urlsplit(safe)
    match = re.fullmatch(r"/b/([A-Za-z0-9_-]{1,80})/?", parts.path)
    if match:
        return match.group(1)
    if parts.path == "/buy":
        from urllib.parse import parse_qs
        keys = parse_qs(parts.query).get("link", [])
        if len(keys) == 1 and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", keys[0]):
            return keys[0]
    raise ValueError("Use a Payhip /b/PRODUCT_KEY or /buy?link=PRODUCT_KEY URL.")


class _PayhipPageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta = {}
        self.canonical = ""
        self.blocks = []
        self.current = None
        self.description_sections = []
        self.description_parts = []
        self.description_depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        void_tags = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
        if self.description_depth:
            self.description_parts.append(self.get_starttag_text())
            if tag not in void_tags:
                self.description_depth += 1
        elif tag == "div" and {"product-description", "font-section-product-description"}.issubset(set(attrs.get("class", "").split())):
            self.description_depth = 1
            self.description_parts = []
        if tag == "meta":
            key = (attrs.get("property") or attrs.get("name") or "").lower()
            if key and key not in self.meta:
                self.meta[key] = attrs.get("content", "")
        elif tag == "link" and "canonical" in attrs.get("rel", "").lower().split():
            self.canonical = attrs.get("href", "")
        elif tag == "script" and attrs.get("type", "").lower() == "application/ld+json":
            self.current = []

    def handle_data(self, value):
        if self.current is not None:
            self.current.append(value)
        if self.description_depth:
            # Re-escape decoded entity text so it cannot become a tag during sanitizing.
            from html import escape
            self.description_parts.append(escape(value))

    def handle_endtag(self, tag):
        if tag in {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}:
            return
        if self.description_depth:
            self.description_depth -= 1
            if self.description_depth:
                self.description_parts.append("</" + tag + ">")
            else:
                self.description_sections.append("".join(self.description_parts))
                self.description_parts = []
        if tag == "script" and self.current is not None:
            self.blocks.append("".join(self.current))
            self.current = None


def _payhip_plain_text(value, limit):
    # Turn descriptive markup into text; never store executable source markup.
    class TextParser(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.values = []
            self.skip = 0
        def handle_starttag(self, tag, attrs):
            if tag in {"script", "style"}:
                self.skip += 1
            elif tag in {"p", "br", "li", "div", "h2", "h3"}:
                self.values.append("\n")
        def handle_endtag(self, tag):
            if tag in {"script", "style"} and self.skip:
                self.skip -= 1
            elif tag in {"p", "li", "div"}:
                self.values.append("\n")
        def handle_data(self, data):
            if not self.skip:
                self.values.append(data)
    parser = TextParser()
    parser.feed(str(value or ""))
    text = "\n".join(" ".join(line.split()) for line in "".join(parser.values).splitlines())
    return re.sub(r"\n{3,}", "\n\n", text).strip()[:limit]


def _parse_payhip_import(html, key):
    parser = _PayhipPageParser()
    parser.feed(html)
    products = []
    def visit(value, depth=0):
        if depth > 16:
            return
        if isinstance(value, list):
            for item in value:
                visit(item, depth + 1)
        elif isinstance(value, dict):
            types = value.get("@type", [])
            if isinstance(types, str):
                types = [types]
            if not isinstance(types, list):
                types = []
            if "Product" in types:
                products.append(value)
            visit(value.get("@graph", []), depth + 1)
    for block in parser.blocks:
        try:
            visit(json.loads(block))
        except (ValueError, RecursionError):
            continue
    if len(products) > 1:
        raise ValueError("Multiple products found. Use the individual Payhip product page.")
    product = products[0] if products else {}
    identities = [parser.canonical, parser.meta.get("og:url", ""), product.get("url", "")]
    matched = False
    for identity in identities:
        if not identity:
            continue
        try:
            other = _payhip_import_key(str(identity))
        except ValueError:
            continue
        if other != key:
            raise ValueError("This page belongs to a different Payhip product key.")
        matched = True
    if not matched:
        raise ValueError("This page has no matching Payhip product URL. Save the individual product page, not checkout or a sign-in page.")
    title = _payhip_plain_text(product.get("name") or parser.meta.get("og:title"), 160)
    if not title or title.lower() in {"payhip", "access denied", "just a moment...", "403 forbidden"}:
        raise ValueError("No usable product title found. The page may be blocked or unavailable.")
    description = _payhip_plain_text(product.get("description") or parser.meta.get("og:description") or parser.meta.get("description"), 5000)
    full_sections = [_payhip_plain_text(section, PAYHIP_IMPORT_LIMIT) for section in parser.description_sections if "{{" not in section]
    full_description = max(full_sections, key=len, default="")
    description_source = "metadata"
    if full_description:
        description = full_description[:5000]
        description_source = "full product page"
    offers = product.get("offers", {})
    if isinstance(offers, list):
        offers = offers[0] if len(offers) == 1 else {}
    if not isinstance(offers, dict) or offers.get("@type") == "AggregateOffer":
        offers = {}
    currency = str(offers.get("priceCurrency") or parser.meta.get("product:price:currency") or "").upper()
    raw_price = offers.get("price", parser.meta.get("product:price:amount", ""))
    price = ""
    if currency == "USD" and raw_price != "":
        try:
            cents = _parse_price_cents(str(raw_price))
            if cents <= 10000000:
                price = f"{cents // 100}.{cents % 100:02d}"
        except ValueError:
            pass
    warnings = []
    if description_source == "metadata":
        warnings.append("Only page metadata was available; the description may be shortened. Review it before saving.")
    elif len(full_description) > 5000:
        warnings.append("The full description exceeds 5,000 characters and was shortened to fit the store limit.")
    if not price:
        warnings.append("A single USD price was not verified. Enter and confirm the USD listing price manually.")
    if len(str(product.get("name") or parser.meta.get("og:title", ""))) > 160:
        warnings.append("The title was shortened to fit the store limit.")
    image = product.get("image") or parser.meta.get("og:image", "")
    if isinstance(image, list):
        image = image[0] if image else ""
    if isinstance(image, dict):
        image = image.get("url", "")
    return {"key": key, "title": title, "description": description, "price": price,
            "currency": currency, "image_source": str(image)[:1000], "description_source": description_source, "warnings": warnings}


PAYHIP_IMPORT_COVER_DIR = DATA / "staging" / "payhip-import-covers"
PAYHIP_COVER_LIMIT = 10 * 1024 * 1024
# R1.5 operational note: Payhip currently exposes cover originals from this fixed
# S3 hostname. Keeping the allowlist narrow is part of the SSRF defense. If Payhip
# changes image storage, automatic cover import should fail closed and the admin
# can upload the original cover manually until this allowlist is deliberately
# reviewed and updated. Do not broaden this to arbitrary S3/CDN hosts.
PAYHIP_COVER_HOSTS = frozenset({"pe56d.s3.amazonaws.com"})


def _payhip_import_opener():
    from urllib.request import build_opener, HTTPRedirectHandler
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None
    return build_opener(NoRedirect())


def _fetch_payhip_import(key, source_url=""):
    from urllib.request import Request
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", key):
        raise ValueError("Invalid Payhip product key.")
    # Only these fixed hosts are fetched, regardless of the submitted URL.
    hosts = ["shop.laifudreams.com", "payhip.com"]
    if source_url and urlsplit(source_url).hostname in {"payhip.com", "www.payhip.com"}:
        hosts.reverse()
    opener = _payhip_import_opener()
    for host in hosts:
        try:
            req = Request("https://" + host + "/b/" + key,
                          headers={"User-Agent": "LaifuDreams-Product-Import/1.1", "Accept": "text/html"})
            with opener.open(req, timeout=6) as response:
                if response.headers.get_content_type() != "text/html":
                    continue
                data = response.read(PAYHIP_IMPORT_LIMIT + 1)
                if len(data) > PAYHIP_IMPORT_LIMIT:
                    continue
                return data.decode("utf-8", errors="replace")
        except Exception:
            continue
    raise ValueError("Payhip could not be read automatically from either the branded shop or payhip.com. Save the product page as HTML and upload it below.")


def _payhip_cover_url(value):
    raw = str(value or "").strip()
    if len(raw) > 1500 or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise ValueError("Unrecognized Payhip cover URL.")
    # Payhip's CDN wrapper refers to the original public image-storage URL.
    # Unwrap only that specific shape; never pass an arbitrary inner URL to a CDN.
    parts = urlsplit(raw)
    if parts.hostname in {"payhip.com", "www.payhip.com", "shop.laifudreams.com"}:
        match = re.fullmatch(r"/cdn-cgi/image/[^/]+/(https://.+)", parts.path)
        if not match or parts.query or parts.fragment or parts.username or parts.password or parts.port not in (None, 443) or parts.scheme != "https":
            raise ValueError("Unrecognized Payhip cover URL.")
        raw = match.group(1)
        parts = urlsplit(raw)
    if (parts.scheme != "https" or parts.hostname not in PAYHIP_COVER_HOSTS
            or parts.username is not None or parts.password is not None
            or parts.port not in (None, 443) or parts.query or parts.fragment
            or not re.fullmatch(r"/o_[A-Za-z0-9_-]+\.(?:jpe?g|png|webp)", parts.path, re.I)):
        raise ValueError("This cover is not on a supported Payhip image-storage host. Upload your cover manually.")
    return "https://" + parts.hostname + parts.path


def _stage_payhip_cover(value):
    from io import BytesIO
    from urllib.request import Request
    from werkzeug.datastructures import FileStorage
    import warnings
    url = _payhip_cover_url(value)
    try:
        request_image = Request(url, headers={"User-Agent": "LaifuDreams-Product-Import/1.1", "Accept": "image/jpeg,image/png,image/webp"})
        with _payhip_import_opener().open(request_image, timeout=8) as response:
            if response.headers.get_content_type() not in {"image/jpeg", "image/png", "image/webp", "application/octet-stream", "binary/octet-stream"}:
                raise ValueError("The cover download was not an image.")
            length = response.headers.get("Content-Length")
            if length and int(length) > PAYHIP_COVER_LIMIT:
                raise ValueError("Payhip cover exceeds the 10 MB limit.")
            data = response.read(PAYHIP_COVER_LIMIT + 1)
            if len(data) > PAYHIP_COVER_LIMIT:
                raise ValueError("Payhip cover exceeds the 10 MB limit.")
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as check:
                if check.format not in {"JPEG", "PNG", "WEBP"} or check.width * check.height > 25000000:
                    raise ValueError("The cover format or dimensions are unsupported.")
                check.verify()
            temporary = _stage_preview(FileStorage(stream=BytesIO(data), filename=Path(urlsplit(url).path).name))
        try:
            _ensure_private_dir(PAYHIP_IMPORT_COVER_DIR)
            cached = PAYHIP_IMPORT_COVER_DIR / temporary.name
            os.replace(temporary, cached)
            return cached.name
        finally:
            _discard_file(temporary)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("The Payhip cover could not be downloaded. Upload your original cover manually.") from exc


def _payhip_cached_cover(name):
    if not re.fullmatch(r"[0-9a-f]{32}\.webp", str(name or "")):
        return None
    path = PAYHIP_IMPORT_COVER_DIR / name
    try:
        if path.is_symlink() or not path.is_file():
            return None
        if time.time() - path.stat().st_mtime > 1800:
            _discard_file(path)
            return None
        return path
    except OSError:
        return None


def _stage_reviewed_payhip_cover(imported, upload, use_cover):
    if upload and upload.filename:
        return _stage_preview(upload)
    if not use_cover:
        return None
    cached = _payhip_cached_cover(imported.get("cover_filename", ""))
    if not cached:
        raise ValueError("The Payhip cover preview expired. Load the page again or upload a replacement cover.")
    _ensure_private_dir(PRODUCT_STAGING_DIR)
    staged = PRODUCT_STAGING_DIR / f"{secrets.token_hex(16)}.webp"
    try:
        shutil.copy2(cached, staged)
        return staged
    except Exception:
        _discard_file(staged)
        raise


def _cleanup_payhip_covers():
    if not PAYHIP_IMPORT_COVER_DIR.is_dir():
        return
    cutoff = time.time() - 1800
    # Bounded sweep; never touch other upload staging folders.
    from itertools import islice
    for path in islice(PAYHIP_IMPORT_COVER_DIR.iterdir(), 200):
        if re.fullmatch(r"[0-9a-f]{32}\.webp", path.name):
            try:
                if path.stat().st_mtime < cutoff:
                    _discard_file(path)
            except OSError:
                continue


@app.route("/admin/payhip/import/cover")
@admin_required
def admin_payhip_import_cover():
    from itsdangerous import URLSafeTimedSerializer, BadSignature
    token = request.args.get("token", "")
    if len(token) > 20000:
        abort(404)
    try:
        imported = URLSafeTimedSerializer(_purpose_secret("payhip-import-cover"), salt="payhip-import-cover-b82").loads(token, max_age=1800)
    except BadSignature:
        abort(404)
    if imported.get("owner") != session.get("csrf_token"):
        abort(404)
    path = _payhip_cached_cover(imported.get("cover_filename", ""))
    if not path:
        abort(404)
    return send_from_directory(PAYHIP_IMPORT_COVER_DIR, path.name, mimetype="image/webp", max_age=0)


def _payhip_existing_revision(product):
    return hashlib.sha256(json.dumps(dict(product), sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _payhip_import_duplicate(c, key):
    for row in c.execute("SELECT * FROM products"):
        try:
            if _payhip_import_key(row["payhip_url"]) == key:
                return dict(row)
        except ValueError:
            continue
    return None


@app.route("/admin/payhip/import", methods=["GET", "POST"])
@admin_required
def admin_payhip_import():
    from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
    signer = URLSafeTimedSerializer(_purpose_secret("payhip-import"), salt="payhip-import-b8")
    _cleanup_payhip_covers()
    imported = None
    token = ""
    duplicate = None
    existing_review = None
    proposed = {}
    staged_preview = installed_preview = None
    with db() as c:
        categories = c.execute("SELECT * FROM categories ORDER BY sort_order,name").fetchall()
        try:
            if request.method == "POST":
                action = request.form.get("action", "load")
                if action == "load":
                    key = _payhip_import_key(request.form.get("payhip_url", ""))
                    duplicate = _payhip_import_duplicate(c, key)
                    if duplicate:
                        flash("This Payhip product already exists. Review selected fields below before updating it.")
                    saved = request.files.get("saved_page")
                    if saved and saved.filename:
                        data = saved.stream.read(PAYHIP_IMPORT_LIMIT + 1)
                        if len(data) > PAYHIP_IMPORT_LIMIT:
                            raise ValueError("Saved pages must be 2 MB or smaller.")
                        html = data.decode("utf-8", errors="replace")
                    else:
                        html = _fetch_payhip_import(key, request.form.get("payhip_url", ""))
                    imported = _parse_payhip_import(html, key)
                    imported["existing_id"] = duplicate["id"] if duplicate else None
                    imported["existing_revision"] = _payhip_existing_revision(duplicate) if duplicate else None
                    imported["owner"] = session.get("csrf_token")
                    imported["cover_filename"] = ""
                    if imported.get("image_source"):
                        try:
                            imported["cover_filename"] = _stage_payhip_cover(imported["image_source"])
                        except ValueError as exc:
                            imported["warnings"].append(str(exc))
                    token = signer.dumps(imported)
                    proposed = dict(imported)
                    proposed["category_id"] = next((row["id"] for row in categories if row["name"].lower() == "dog wallpapers" and any(word in imported["title"].lower() for word in ("dog", "beagle", "husky", "dachshund", "frenchie", "chihuahua", "shiba", "corgi", "retriever", "shepherd", "mastiff", "corso", "pomeranian"))), None)
                elif action == "save":
                    token = request.form.get("import_token", "")
                    if len(token) > 20000:
                        raise ValueError("Invalid import preview. Load the page again.")
                    try:
                        imported = signer.loads(token, max_age=1800)
                    except (BadSignature, SignatureExpired) as exc:
                        raise ValueError("Import preview expired or changed. Load the page again.") from exc
                    if imported.get("owner") != session.get("csrf_token"):
                        imported = None
                        raise ValueError("Load a new import preview in this session.")
                    proposed = dict(request.form)
                    if not request.form.get("confirm_details"):
                        raise ValueError("Confirm the product details and USD price before importing.")
                    if imported.get("existing_id"):
                        proposed["title"] = imported["title"]
                        staged_preview = _stage_reviewed_payhip_cover(
                            imported, request.files.get("preview"), bool(request.form.get("use_payhip_cover"))
                        )
                        c.execute("BEGIN IMMEDIATE")
                        current = c.execute("SELECT * FROM products WHERE id=?", (imported["existing_id"],)).fetchone()
                        if not current or _payhip_import_key(current["payhip_url"]) != imported["key"]:
                            raise ValueError("The existing product or its Payhip link changed. Load a fresh preview.")
                        existing_review = dict(current)
                        if _payhip_existing_revision(current) != imported.get("existing_revision"):
                            raise ValueError("This listing changed after the import preview was loaded. Load a fresh preview before updating it.")
                        if not request.form.get("refresh_description") and not request.form.get("refresh_price") and not staged_preview:
                            raise ValueError("Choose a description, price or cover update before saving.")
                        description = current["description"]
                        if request.form.get("refresh_description"):
                            description = _bounded_product_text(request.form, "description", "Description", PRODUCT_DESCRIPTION_MAX)
                        price = current["price_cents"]
                        if request.form.get("refresh_price"):
                            price = _parse_price_cents(request.form.get("price", ""))
                        preview = current["preview_filename"]
                        previous_preview = PRODUCTS_DIR / preview if preview else None
                        if staged_preview:
                            preview, installed_preview = _install_staged_preview(staged_preview, current["slug"])
                            staged_preview = None
                        c.execute("UPDATE products SET description=?,price_cents=?,preview_filename=?,updated_at=? WHERE id=?",
                                  (description, price, preview, utcnow(), current["id"]))
                        c.commit()
                        if installed_preview and previous_preview and previous_preview != installed_preview:
                            _discard_file(previous_preview)
                        _discard_file(_payhip_cached_cover(imported.get("cover_filename", "")))
                        flash("Selected Payhip fields updated. Review the listing preview.")
                        return redirect(url_for("admin_product_edit", product_id=current["id"]))
                    form = dict(request.form)
                    form.pop("published", None)
                    form.pop("featured", None)
                    form["payhip_url"] = "https://payhip.com/b/" + imported["key"]
                    if request.form.get("wallpaper_defaults"):
                        form["formats"] = STANDARD_WALLPAPER_PACK_FORMATS
                        form["includes_text"] = STANDARD_WALLPAPER_PACK_INCLUDES_TEXT
                    values = _product_form_values(form)
                    upload = request.files.get("preview")
                    staged_preview = _stage_reviewed_payhip_cover(imported, upload, bool(request.form.get("use_payhip_cover")))
                    c.execute("BEGIN IMMEDIATE")
                    duplicate = _payhip_import_duplicate(c, imported["key"])
                    if duplicate:
                        raise ValueError("This Payhip product already exists. Open it below.")
                    _validate_product_category(c, values["category_id"])
                    if c.execute("SELECT 1 FROM products WHERE lower(trim(title))=lower(trim(?))", (values["title"],)).fetchone():
                        if not request.form.get("confirm_similar_title"):
                            raise ValueError("A product has the same title. Review your catalog, or confirm that this is a separate pack.")
                    slug = _unique_slug(c, values["title"])
                    preview = ""
                    if staged_preview:
                        preview, installed_preview = _install_staged_preview(staged_preview, slug)
                        staged_preview = None
                    now = utcnow()
                    cursor = c.execute("INSERT INTO products(slug,title,description,category_id,price_cents,preview_filename,payhip_url,formats,includes_text,featured,published,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,0,0,?,?)",
                        (slug, values["title"], values["description"], values["category_id"], values["price_cents"], preview, values["payhip_url"], values["formats"], values["includes_text"], now, now))
                    c.commit()
                    _discard_file(_payhip_cached_cover(imported.get("cover_filename", "")))
                    flash("Payhip product imported as a draft. Review its preview and included files before publishing.")
                    return redirect(url_for("admin_product_edit", product_id=cursor.lastrowid))
                else:
                    raise ValueError("Choose a valid import action.")
        except (ValueError, sqlite3.IntegrityError) as exc:
            c.rollback()
            _discard_file(installed_preview)
            flash(str(exc) if isinstance(exc, ValueError) else "Import conflicts with catalog data. Review and try again.")
        except Exception:
            c.rollback()
            _discard_file(installed_preview)
            raise
        finally:
            _discard_file(staged_preview)
    return render_template("admin_product_form.html", import_mode=True, imported=imported,
                           import_token=token,
                           cover_token=URLSafeTimedSerializer(_purpose_secret("payhip-import-cover"), salt="payhip-import-cover-b82").dumps({"owner": imported.get("owner"), "cover_filename": imported.get("cover_filename")}) if imported and imported.get("cover_filename") else "",
                           proposed=proposed, duplicate=duplicate, existing_product=existing_review or duplicate,
                           categories=categories, proposed_slug=slugify(proposed.get("title", "")),
                           meta_title="Import Payhip Product | LaifuDreams",
                           robots_content="noindex,nofollow")


# LaifuDreams A1.4: one guided working-pack workflow, sharing the completed tools.
def _create_pack_draft(c, *, title, description, price_cents, category_id,
                       payhip_url="", selected_bundle_ids=(), staged_preview=None, kind=None):
    installed_preview = None
    try:
        if kind not in {None, "pack", "bundle"}:
            raise ValueError("Choose an individual pack or bundle.")
        c.execute("BEGIN IMMEDIATE")
        _validate_product_category(c, category_id)
        category = c.execute("SELECT slug FROM categories WHERE id=?", (category_id,)).fetchone()
        if not category:
            raise ValueError("Choose an existing category.")
        if kind is not None and (kind == "bundle") != (category["slug"] == "bundles"):
            raise ValueError("Use the Bundles category for bundles and another category for individual packs.")
        if kind == "bundle" and selected_bundle_ids:
            raise ValueError("A bundle cannot itself be added to another bundle.")
        if c.execute(
            "SELECT 1 FROM products WHERE lower(trim(title))=lower(trim(?))", (title,)
        ).fetchone():
            raise ValueError("A product already has this generated title. Change the subject or volume, or open the existing product.")
    
        valid_bundle_ids = {
            int(row[0]) for row in c.execute(
                """SELECT DISTINCT p.id
                   FROM products p LEFT JOIN categories cat ON cat.id=p.category_id
                   WHERE cat.slug='bundles'
                      OR EXISTS(SELECT 1 FROM bundle_members bm WHERE bm.bundle_product_id=p.id)"""
            ).fetchall()
        }
        if any(bundle_id not in valid_bundle_ids for bundle_id in selected_bundle_ids):
            raise ValueError("One of the selected bundles is no longer available. Reload the assistant and try again.")
    
        slug = _unique_slug(c, title)
        preview = ""
        if staged_preview:
            preview, installed_preview = _install_staged_preview(staged_preview, slug)
            staged_preview = None
    
        now = utcnow()
        cursor = c.execute(
            """
            INSERT INTO products(slug,title,description,category_id,price_cents,preview_filename,payhip_url,formats,includes_text,featured,published,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,0,0,?,?)
            """,
            (slug, title, description, category_id, price_cents, preview, payhip_url,
             STANDARD_WALLPAPER_PACK_FORMATS,
             STANDARD_WALLPAPER_PACK_INCLUDES_TEXT if kind != "bundle" else "Configure bundle contents before publishing.", now, now),
        )
        product_id = int(cursor.lastrowid)
        for bundle_id in sorted(selected_bundle_ids):
            next_order = int(c.execute(
                "SELECT COALESCE(MAX(sort_order),0)+1 FROM bundle_members WHERE bundle_product_id=?",
                (bundle_id,),
            ).fetchone()[0])
            c.execute(
                "INSERT INTO bundle_members(bundle_product_id,member_product_id,sort_order,label) VALUES(?,?,?,?)",
                (bundle_id, product_id, next_order, ""),
            )
        c.commit()
        return product_id, installed_preview
    except Exception:
        c.rollback()
        _discard_file(installed_preview)
        raise


def _pack_remember(product_id):
    session["working_pack_product_id"] = int(product_id)


def _pack_selected_id():
    # POST must be pinned to the form's product, never the session's last tab.
    raw = request.form.get("product_id", "") if request.method == "POST" else request.args.get(
        "product_id", str(session.get("working_pack_product_id", "")))
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _pack_url(step, product_id=None, **kwargs):
    return url_for("admin_pack_workflow", step=step, product_id=product_id, **kwargs)


def _pack_latest_build(product_id):
    if not WALLPAPER_BUILD_ROOT.exists():
        return None
    candidates = []
    for path in WALLPAPER_BUILD_ROOT.iterdir():
        if path.is_symlink() or not path.is_dir() or not re.fullmatch(r"[0-9a-f]{32}", path.name):
            continue
        try:
            if path.stat().st_mtime < time.time() - WALLPAPER_BUILD_RETENTION_SECONDS:
                continue
            manifest = _wallpaper_read_manifest(path.name)
            if int(manifest.get("product_id", 0)) == product_id:
                candidates.append((path.stat().st_mtime_ns, manifest))
        except (ValueError, TypeError, OSError):
            continue
    return max(candidates, key=lambda row: (row[0], row[1]["token"]))[1] if candidates else None


def _pack_verified_build(manifest):
    # The workflow checks its exact selected/latest build, not an older successful
    # build of the same product. Also prove ZIP contents equal the reviewed files.
    if not manifest or not manifest.get("complete"):
        return None
    try:
        build_dir = _wallpaper_build_dir(manifest["token"])
        if build_dir.stat().st_mtime < time.time() - WALLPAPER_BUILD_RETENTION_SECONDS:
            return None
        expected = _wallpaper_expected_outputs(manifest)
        outputs = manifest.get("outputs", [])
        if len(outputs) != 5 or {row["key"] for row in outputs} != set(expected):
            return None
        zip_name = manifest["zip_name"]
        zip_path = build_dir / zip_name
        if Path(zip_name).name != zip_name or zip_path.is_symlink() or not zip_path.is_file():
            return None
        with zipfile.ZipFile(zip_path) as archive:
            if archive.testzip():
                return None
            names = archive.namelist()
            if len(names) != len(set(names)):
                return None
            for row in outputs:
                filename = row["filename"]
                if Path(filename).name != filename:
                    return None
                target = build_dir / "outputs" / filename
                if target.is_symlink() or not target.resolve().is_relative_to(build_dir.resolve()):
                    return None
                _wallpaper_verify_output(target, *expected[row["key"]])
                if archive.read(filename) != target.read_bytes():
                    return None
        return manifest
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, zipfile.BadZipFile):
        return None


def _pack_review_fingerprint(connection, product, manifest):
    """Bind the publish form to the listing, bundle members, cover and exact ZIP."""
    fields = ("id", "slug", "title", "description", "category_id", "price_cents",
              "preview_filename", "wallpaper_set_preview", "payhip_url", "formats", "includes_text", "published")
    payload = {key: product[key] for key in fields}
    payload["members"] = [list(row) for row in connection.execute(
        """SELECT bm.member_product_id,bm.sort_order,bm.label,p.price_cents,p.published
           FROM bundle_members bm JOIN products p ON p.id=bm.member_product_id
           WHERE bm.bundle_product_id=? ORDER BY bm.member_product_id""", (product["id"],)
    ).fetchall()]
    payload["build"] = manifest
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode())
    paths = []
    if product["preview_filename"] and Path(product["preview_filename"]).name == product["preview_filename"]:
        paths.append(PRODUCTS_DIR / product["preview_filename"])
    if product["wallpaper_set_preview"]:
        paths.append(PRODUCTS_DIR / product["wallpaper_set_preview"])
    if manifest:
        zip_name = str(manifest.get("zip_name", ""))
        if Path(zip_name).name == zip_name:
            paths.append(_wallpaper_build_dir(manifest["token"]) / zip_name)
    for path in paths:
        if path.is_symlink() or not path.is_file():
            digest.update(b"missing")
            continue
        with path.open("rb") as file:
            for chunk in iter(lambda: file.read(1024 * 1024), b""):
                digest.update(chunk)
    return digest.hexdigest()


@app.context_processor
def _inject_working_pack():
    endpoints = {"admin", "admin_product_assistant", "admin_wallpaper_builder", "admin_product_edit",
                 "admin_product_quality", "admin_pack_workflow"}
    if not session.get("laifudreams_admin") or request.endpoint not in endpoints:
        return {"working_pack": None, "pack_workflow": False}
    product_id = getattr(g, "pack_product_id", None) or session.get("working_pack_product_id")
    try:
        with db() as c:
            product = c.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone() if product_id else None
    except sqlite3.Error:
        # An admin error page must still render if the catalog is unavailable.
        return {"working_pack": None, "pack_workflow": False}
    return {"working_pack": product, "pack_workflow": bool(getattr(g, "pack_workflow", False)),
            "pack_step": getattr(g, "pack_step", "start"), "pack_url": _pack_url,
            "workflow_build": getattr(g, "pack_build", None)}


@app.route("/admin/pack-workflow", methods=["GET", "POST"])
@admin_required
def admin_pack_workflow():
    step = request.args.get("step", "").strip() or ("assets" if _pack_selected_id() else "start")
    if step not in {"start", "assets", "content", "quality"}:
        abort(400)
    g.pack_workflow = True
    g.pack_step = step
    product_id = _pack_selected_id()
    with db() as c:
        product = c.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone() if product_id else None
        if step == "start":
            categories = c.execute("SELECT * FROM categories ORDER BY sort_order,name").fetchall()
            products = c.execute("SELECT id,title,published FROM products ORDER BY published,title COLLATE NOCASE,id").fetchall()
            bundles = c.execute("SELECT p.id,p.title FROM products p JOIN categories cat ON cat.id=p.category_id WHERE cat.slug='bundles' ORDER BY p.title").fetchall()
            if request.method == "POST":
                try:
                    action = request.form.get("action")
                    if action == "select":
                        if not product:
                            raise ValueError("Choose an existing product.")
                        _pack_remember(product_id)
                        return redirect(_pack_url("assets", product_id))
                    if action != "create":
                        abort(400)
                    title = _bounded_product_text(request.form, "title", "Product name", PRODUCT_TITLE_MAX, required=True)
                    subject = _bounded_product_text(request.form, "subject", "Breed / theme", 120)
                    description = _wallpaper_assistant_description(subject or title, request.form.get("description", ""))
                    category_raw = request.form.get("category_id", "")
                    try:
                        category_id = int(category_raw)
                        memberships = {int(raw) for raw in request.form.getlist("bundle_id")}
                    except ValueError as exc:
                        raise ValueError("Choose a valid category and bundle memberships.") from exc
                    kind = request.form.get("product_kind", "pack")
                    product_id, _ = _create_pack_draft(
                        c, title=title, description=description, price_cents=_parse_price_cents(request.form.get("price", "")),
                        category_id=category_id, selected_bundle_ids=memberships, kind=kind,
                    )
                    _pack_remember(product_id)
                    flash("Product draft created. Continue with your master artwork." if kind == "pack" else "Bundle draft created. Configure its member packs before publishing.")
                    return redirect(_pack_url("assets" if kind == "pack" else "content", product_id))
                except (ValueError, sqlite3.IntegrityError) as exc:
                    c.rollback()
                    flash(str(exc) if isinstance(exc, ValueError) else "The draft conflicts with existing catalog data.")
            return render_template("admin_product_form.html", pack_start_mode=True, products=products,
                                   categories=categories, bundles=bundles, meta_title="Create Wallpaper Pack | LaifuDreams",
                                   robots_content="noindex,nofollow")
        if not product:
            # A deleted/stale selection must not silently fall back to another pack.
            if request.method == "POST":
                abort(404)
            flash("Choose a product to start or resume your wallpaper pack.")
            return redirect(_pack_url("start"))
    if request.method == "POST" and request.args.get("product_id") not in (None, str(product_id)):
        abort(400)
    _pack_remember(product_id)
    g.pack_product_id = product_id
    requested_build = request.args.get("build", "").strip()
    if requested_build:
        try:
            g.pack_build = _wallpaper_read_manifest(_wallpaper_build_token(requested_build))
            if int(g.pack_build.get("product_id", 0)) != product_id:
                abort(404)
        except (ValueError, TypeError):
            abort(404)
    else:
        g.pack_build = _pack_latest_build(product_id)
    if step == "assets":
        return admin_wallpaper_builder()
    if step == "content":
        return admin_product_edit(product_id)
    return admin_product_quality(product_id)


@app.route("/admin/wallpaper-builder", methods=["GET", "POST"])
@admin_required
def admin_wallpaper_builder():
    """A1.2: prepare private review assets/ZIPs; never publish or update Payhip."""
    _ensure_private_dir(WALLPAPER_BUILD_ROOT)
    _cleanup_wallpaper_builds()
    selected_product_id = str(_pack_selected_id() or "")
    build = None

    with db() as c:
        products = c.execute(
            "SELECT id,title,slug,published,formats,includes_text FROM products ORDER BY published,title COLLATE NOCASE,id"
        ).fetchall()
        selected_product = None
        if selected_product_id:
            try:
                product_id = int(selected_product_id)
            except ValueError:
                product_id = 0
            if product_id > 0:
                selected_product = c.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()

        if selected_product:
            _pack_remember(selected_product["id"])
        if request.method == "POST":
            try:
                if not selected_product:
                    raise ValueError("Choose a LaifuDreams product before preparing wallpaper assets.")
                manifest = _wallpaper_build_assets(
                    selected_product,
                    request.files.get("artwork_master"),
                    request.files.get("seamless_master"),
                    use_artwork_for_seamless=bool(request.form.get("use_artwork_for_seamless")),
                    confirm_seamless_source=bool(request.form.get("confirm_seamless_source")),
                    crop_focus=request.form.get("crop_focus", "center").strip().lower(),
                )
                flash(
                    "Wallpaper files prepared for review. "
                    + ("All five standard outputs are present." if manifest["complete"] else "This build is incomplete; review the generated files.")
                )
                if getattr(g, "pack_workflow", False):
                    return redirect(_pack_url("assets", int(selected_product["id"]), build=manifest["token"]))
                return redirect(url_for(
                    "admin_wallpaper_builder", product_id=int(selected_product["id"]), build=manifest["token"]
                ))
            except ValueError as exc:
                flash(str(exc))
            except (OSError, RuntimeError, Image.DecompressionBombError, zipfile.BadZipFile) as exc:
                app.logger.exception("A1.2 wallpaper build failed")
                flash("The wallpaper build could not be completed safely. No catalog or Payhip data was changed.")

    build_token = request.args.get("build", "").strip()
    if build_token:
        try:
            build = _wallpaper_read_manifest(_wallpaper_build_token(build_token))
            if not selected_product or int(build.get("product_id", 0)) != int(selected_product["id"]):
                build = None
                raise ValueError("That build belongs to a different product. Choose its product first.")
        except ValueError as exc:
            flash(str(exc))

    if not build_token and selected_product:
        build = getattr(g, "pack_build", None) if getattr(g, "pack_workflow", False) else _pack_latest_build(int(selected_product["id"]))
    try:
        selected_product_id_int = int(selected_product_id) if selected_product_id else None
    except ValueError:
        selected_product_id_int = None
    return render_template(
        "admin_product_form.html",
        asset_builder_mode=True,
        products=products,
        selected_product_id=selected_product_id_int,
        asset_build=build,
        crop_focus=request.form.get("crop_focus", "center") if request.method == "POST" else "center",
        meta_title="Wallpaper Asset Builder | LaifuDreams",
        robots_content="noindex,nofollow",
    )


@app.route("/admin/wallpaper-builder/build/<token>/preview/<filename>")
@admin_required
def admin_wallpaper_build_preview(token, filename):
    token = _wallpaper_build_token(token)
    manifest = _wallpaper_read_manifest(token)
    allowed = {
        str(row.get(field, ""))
        for row in manifest.get("outputs", [])
        for field in ("preview", "tiling_preview")
        if row.get(field)
    }
    if filename not in allowed or Path(filename).name != filename:
        abort(404)
    path = _wallpaper_build_dir(token) / "previews" / filename
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(_wallpaper_build_dir(token).resolve()):
        abort(404)
    return send_file(path, mimetype="image/webp", conditional=True, max_age=0)


@app.route("/admin/wallpaper-builder/build/<token>/download")
@admin_required
def admin_wallpaper_build_download(token):
    token = _wallpaper_build_token(token)
    manifest = _wallpaper_read_manifest(token)
    zip_name = str(manifest.get("zip_name", ""))
    if Path(zip_name).name != zip_name or not zip_name.endswith(".zip"):
        abort(404)
    path = _wallpaper_build_dir(token) / zip_name
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(_wallpaper_build_dir(token).resolve()):
        abort(404)
    return send_file(path, mimetype="application/zip", as_attachment=True, download_name=zip_name, max_age=0)


@app.route("/admin/product-assistant", methods=["GET", "POST"])
@admin_required
def admin_product_assistant():
    """Create a safe draft using LaifuDreams' standard five-size wallpaper pack contract."""
    selected_bundle_ids: set[int] = set()
    with db() as c:
        categories = c.execute("SELECT * FROM categories ORDER BY sort_order,name").fetchall()
        bundles = c.execute(
            """SELECT DISTINCT p.id,p.title,p.slug,p.published
               FROM products p LEFT JOIN categories cat ON cat.id=p.category_id
               WHERE cat.slug='bundles'
                  OR EXISTS(SELECT 1 FROM bundle_members bm WHERE bm.bundle_product_id=p.id)
               ORDER BY p.title COLLATE NOCASE"""
        ).fetchall()
        default_category = next((int(row["id"]) for row in categories if row["slug"] == "animals"), None)

        if request.method == "POST":
            staged_preview = None
            installed_preview = None
            try:
                subject = re.sub(r"\s+", " ", request.form.get("subject", "").strip())
                title = _wallpaper_assistant_title(subject, request.form.get("volume", ""))
                description = _wallpaper_assistant_description(subject, request.form.get("description", ""))
                price_cents = _parse_price_cents(request.form.get("price", ""))
                if not request.form.get("standard_pack_confirm"):
                    raise ValueError("Confirm that the Payhip download uses the standard five-size wallpaper pack before creating the draft.")

                category_raw = request.form.get("category_id", "").strip()
                if not category_raw:
                    raise ValueError("Choose a category for this wallpaper pack.")
                try:
                    category_id = int(category_raw)
                except ValueError as exc:
                    raise ValueError("Please choose a valid category.") from exc
                if category_id <= 0:
                    raise ValueError("Please choose a valid category.")

                payhip_url = _validate_payhip_url(request.form.get("payhip_url", ""), allow_blank=True)
                for raw in request.form.getlist("bundle_id"):
                    try:
                        bundle_id = int(raw)
                    except ValueError as exc:
                        raise ValueError("Choose valid bundle memberships.") from exc
                    if bundle_id <= 0:
                        raise ValueError("Choose valid bundle memberships.")
                    selected_bundle_ids.add(bundle_id)

                upload = request.files.get("preview")
                if upload and upload.filename:
                    staged_preview = _stage_preview(upload)

                product_id, installed_preview = _create_pack_draft(
                    c, title=title, description=description, price_cents=price_cents,
                    category_id=category_id, payhip_url=payhip_url,
                    selected_bundle_ids=selected_bundle_ids, staged_preview=staged_preview,
                )
                staged_preview = None
                _pack_remember(product_id)

                created = c.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
                issues = _product_readiness_issues(created) if created else ("Draft verification",)
                if issues:
                    flash("Draft created with standard wallpaper pack details. Before publishing, review: " + ", ".join(issues) + ".")
                else:
                    flash("Draft created with standard wallpaper pack details. Final review is ready before publishing.")
                return redirect(url_for("admin_product_edit", product_id=product_id))
            except sqlite3.IntegrityError:
                c.rollback()
                _discard_file(installed_preview)
                flash("The assistant could not create that draft because it conflicts with existing catalog data.")
            except ValueError as exc:
                c.rollback()
                _discard_file(installed_preview)
                flash(str(exc))
            except Exception:
                c.rollback()
                _discard_file(installed_preview)
                raise
            finally:
                _discard_file(staged_preview)

    requested_category = request.form.get("category_id", "").strip() if request.method == "POST" else ""
    try:
        assistant_category_id = int(requested_category) if requested_category else default_category
    except ValueError:
        assistant_category_id = default_category
    return render_template(
        "admin_product_form.html", assistant_mode=True, categories=categories, bundles=bundles,
        assistant_category_id=assistant_category_id, assistant_selected_bundles=selected_bundle_ids,
        standard_wallpaper_includes=STANDARD_WALLPAPER_PACK_INCLUDES,
        meta_title="Wallpaper Pack Assistant | LaifuDreams", robots_content="noindex,nofollow",
    )


@app.route("/admin/product/new", methods=["GET", "POST"])
@admin_required
def admin_product_new():
    with db() as c:
        categories = c.execute("SELECT * FROM categories ORDER BY sort_order,name").fetchall()
        if request.method == "POST":
            staged_preview = None
            installed_preview = None
            staged_set = installed_set = None
            try:
                values = _product_form_values(request.form)
                upload = request.files.get("preview")
                if upload and upload.filename:
                    staged_preview = _stage_preview(upload)
                staged_set = _stage_wallpaper_set_preview()

                _require_publish_readiness(
                    values, "__pending_preview__" if staged_preview else "", request.form
                )
                _require_publish_quality(
                    c, None, values, "__pending_preview__" if staged_preview else "", request.form
                )
                c.execute("BEGIN IMMEDIATE")
                _validate_product_category(c, values["category_id"])
                slug = _unique_slug(c, values["title"])
                preview = ""

                if staged_preview:
                    preview, installed_preview = _install_staged_preview(staged_preview, slug)
                    staged_preview = None

                set_preview = None
                if staged_set:
                    set_preview, installed_set = _install_staged_preview(staged_set, slug + "-wallpaper-set")

                now = utcnow()
                c.execute(
                    """
                    INSERT INTO products(slug,title,description,category_id,price_cents,preview_filename,wallpaper_set_preview,payhip_url,formats,includes_text,featured,published,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (slug, values["title"], values["description"], values["category_id"], values["price_cents"], preview, set_preview,
                     values["payhip_url"], values["formats"], values["includes_text"], values["featured"], values["published"], now, now),
                )
                c.commit()
                flash("Product created.")
                return redirect(url_for("admin"))
            except sqlite3.IntegrityError:
                c.rollback()
                _discard_file(installed_preview)
                _discard_file(installed_set)
                flash("That product conflicts with existing catalog data. Check the title and category, then try again.")
            except ValueError as exc:
                c.rollback()
                _discard_file(installed_preview)
                _discard_file(installed_set)
                flash(str(exc))
            except Exception:
                c.rollback()
                _discard_file(installed_preview)
                _discard_file(installed_set)
                raise
            finally:
                _discard_file(staged_preview)
                _discard_file(staged_set)

    return render_template(
        "admin_product_form.html", p=None, categories=categories, readiness_issues=(), payhip_label="Missing",
        meta_title="New Product | LaifuDreams", robots_content="noindex,nofollow",
    )


@app.route("/admin/product/<int:product_id>/edit", methods=["GET", "POST"])
@admin_required
def admin_product_edit(product_id):
    with db() as c:
        p = c.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
        if not p:
            abort(404)
        categories = c.execute("SELECT * FROM categories ORDER BY sort_order,name").fetchall()
        _pack_remember(product_id)

        if request.method == "POST":
            staged_preview = None
            installed_preview = None
            staged_set = installed_set = None
            old_preview_path = old_set_path = None

            try:
                values = _product_form_values(request.form)
                if getattr(g, "pack_workflow", False):
                    values["published"] = int(p["published"])
                upload = request.files.get("preview")
                if upload and upload.filename:
                    staged_preview = _stage_preview(upload)
                staged_set = _stage_wallpaper_set_preview()

                if values["published"] and not int(p["published"]):
                    publish_preview = "__pending_preview__" if staged_preview else str(p["preview_filename"] or "")
                    _require_publish_readiness(values, publish_preview, request.form)
                    _require_publish_quality(c, p, values, publish_preview, request.form)
                c.execute("BEGIN IMMEDIATE")
                _validate_product_category(c, values["category_id"])
                p = c.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
                if not p:
                    c.rollback()
                    abort(404)

                old_slug = str(p["slug"])
                slug = _unique_slug(c, values["title"], product_id)
                preview = p["preview_filename"]

                if staged_preview:
                    preview, installed_preview = _install_staged_preview(staged_preview, slug)
                    staged_preview = None
                    if p["preview_filename"]:
                        old_preview_path = PRODUCTS_DIR / p["preview_filename"]

                set_preview = p["wallpaper_set_preview"]
                if staged_set or request.form.get("remove_wallpaper_set_preview"):
                    if set_preview:
                        old_set_path = PRODUCTS_DIR / set_preview
                    set_preview = ""
                    if staged_set:
                        set_preview, installed_set = _install_staged_preview(staged_set, slug + "-wallpaper-set")

                if slug != old_slug:
                    c.execute(
                        "INSERT INTO product_slug_history(old_slug,product_id,created_at) VALUES(?,?,?)",
                        (old_slug, product_id, utcnow()),
                    )

                c.execute(
                    """
                    UPDATE products SET slug=?,title=?,description=?,category_id=?,price_cents=?,preview_filename=?,wallpaper_set_preview=?,payhip_url=?,formats=?,includes_text=?,featured=?,published=?,updated_at=?
                    WHERE id=?
                    """,
                    (slug, values["title"], values["description"], values["category_id"], values["price_cents"], preview, set_preview,
                     values["payhip_url"], values["formats"], values["includes_text"], values["featured"], values["published"], utcnow(), product_id),
                )
                c.commit()

                # Only retire the old preview after the DB commit has succeeded.
                if old_preview_path and old_preview_path != installed_preview:
                    _discard_file(old_preview_path)

                _discard_file(old_set_path)

                flash("Product updated.")
                if getattr(g, "pack_workflow", False):
                    return redirect(_pack_url("quality", product_id))
                return redirect(url_for("admin"))
            except sqlite3.IntegrityError:
                c.rollback()
                _discard_file(installed_preview)
                _discard_file(installed_set)
                flash("That product conflicts with existing catalog data. Check the title and category, then try again.")
            except ValueError as exc:
                c.rollback()
                _discard_file(installed_preview)
                _discard_file(installed_set)
                flash(str(exc))
            except Exception:
                c.rollback()
                _discard_file(installed_preview)
                _discard_file(installed_set)
                raise
            finally:
                _discard_file(staged_preview)
                _discard_file(staged_set)

            p = c.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()

    if getattr(g, "pack_workflow", False) and request.method == "POST":
        p = dict(p)
        for field in ("title", "description", "formats", "includes_text", "payhip_url"):
            p[field] = request.form.get(field, p[field])
    with db() as quality_connection:
        quality_report = _product_quality_report(quality_connection, p)
    return render_template(
        "admin_product_form.html", p=p, categories=categories,
        readiness_issues=_product_readiness_issues(p), payhip_label=_product_payhip_label(p["payhip_url"]),
        quality_report=quality_report,
        meta_title="Edit Product | LaifuDreams", robots_content="noindex,nofollow",
    )


@app.route("/admin/product/<int:product_id>/quality", methods=["GET", "POST"])
@admin_required
def admin_product_quality(product_id):
    """A1.3 explicit pre-publish checklist; no emergency override is offered here."""
    with db() as c:
        p = c.execute(
            """SELECT p.*, cat.name AS category_name, cat.slug AS category_slug, cat.visible AS category_visible
               FROM products p LEFT JOIN categories cat ON cat.id=p.category_id WHERE p.id=?""",
            (product_id,),
        ).fetchone()
        if not p:
            abort(404)
        _pack_remember(product_id)
        report = _product_quality_report(c, p)

        if request.method == "POST":
            if request.form.get("action") != "publish":
                abort(400)
            if int(p["published"]):
                flash("This product is already published.")
                return redirect(_pack_url("quality", product_id) if getattr(g, "pack_workflow", False) else url_for("admin_product_quality", product_id=product_id))
            if report["blockers"]:
                flash("Quality Gate is not ready. Fix: " + ", ".join(report["blockers"]) + ".")
            elif report["requires_customer_file_confirmation"] and not request.form.get("confirm_customer_files"):
                flash("Confirm the final Payhip customer download files before publishing.")
            else:
                c.execute("BEGIN IMMEDIATE")
                fresh = c.execute(
                    """SELECT p.*, cat.name AS category_name, cat.slug AS category_slug, cat.visible AS category_visible
                       FROM products p LEFT JOIN categories cat ON cat.id=p.category_id WHERE p.id=?""",
                    (product_id,),
                ).fetchone()
                if not fresh:
                    c.rollback()
                    abort(404)
                if getattr(g, "pack_workflow", False):
                    g.pack_build = _pack_latest_build(product_id)
                fresh_report = _product_quality_report(c, fresh)
                current_token = (getattr(g, "pack_build", None) or {}).get("token", "")
                review_changed = getattr(g, "pack_workflow", False) and (
                    request.form.get("build_token", "") != current_token or
                    request.form.get("review_fingerprint", "") != _pack_review_fingerprint(c, fresh, getattr(g, "pack_build", None))
                )
                if review_changed:
                    c.rollback()
                    flash("The listing or working build changed. Review the current files and Quality Gate before publishing.")
                elif fresh_report["blockers"]:
                    c.rollback()
                    flash("Quality Gate changed before publishing. Fix: " + ", ".join(fresh_report["blockers"]) + ".")
                elif fresh_report["requires_customer_file_confirmation"] and not request.form.get("confirm_customer_files"):
                    c.rollback()
                    flash("Confirm the final Payhip customer download files before publishing.")
                else:
                    c.execute("UPDATE products SET published=1,updated_at=? WHERE id=? AND published=0", (utcnow(), product_id))
                    c.commit()
                    flash("Product published after A1.3 Quality Gate review.")
                    if getattr(g, "pack_workflow", False):
                        return redirect(_pack_url("quality", product_id))
                    return redirect(url_for("admin"))
            p = c.execute(
                """SELECT p.*, cat.name AS category_name, cat.slug AS category_slug, cat.visible AS category_visible
                   FROM products p LEFT JOIN categories cat ON cat.id=p.category_id WHERE p.id=?""",
                (product_id,),
            ).fetchone()
            report = _product_quality_report(c, p)
        review_fingerprint = _pack_review_fingerprint(c, p, getattr(g, "pack_build", None)) if getattr(g, "pack_workflow", False) else ""

    return render_template(
        "admin_product_form.html", quality_gate_mode=True, p=p, quality_report=report,
        review_fingerprint=review_fingerprint,
        meta_title="Product Quality Gate | LaifuDreams", robots_content="noindex,nofollow",
    )


@app.route("/admin/product/<int:product_id>/preview")
@admin_required
def admin_product_preview(product_id):
    with db() as c:
        p = c.execute(
            """
            SELECT p.*, c.name AS category_name, c.slug AS category_slug, c.visible AS category_visible
            FROM products p LEFT JOIN categories c ON c.id=p.category_id
            WHERE p.id=?
            """,
            (product_id,),
        ).fetchone()
        if not p:
            abort(404)
        related = c.execute(
            """
            SELECT p.*, c.name AS category_name, c.slug AS category_slug, c.visible AS category_visible
            FROM products p LEFT JOIN categories c ON c.id=p.category_id
            WHERE p.published=1 AND p.id<>?
            ORDER BY
                CASE WHEN ? IS NOT NULL AND p.category_id=? THEN 0 ELSE 1 END,
                p.featured DESC, p.created_at DESC
            LIMIT 4
            """,
            (product_id, p["category_id"], p["category_id"]),
        ).fetchall()
        bundle_connections = _bundle_connections(c, int(p["id"]))
    includes = [line.strip() for line in (p["includes_text"] or "").splitlines() if line.strip()]
    description_blocks = _product_description_blocks(p["description"])
    image_url = public_url(url_for("static", filename=f"products/{p['preview_filename']}")) if p["preview_filename"] else None
    safe_payhip_url = _safe_payhip_url(p["payhip_url"])
    payhip_outbound_url = (
        _payhip_product_outbound_url(int(p["id"]), safe_payhip_url) if safe_payhip_url else ""
    )
    return render_template(
        "product.html", p=p, includes=includes, description_blocks=description_blocks, related=related, bundle_connections=bundle_connections, payhip_outbound_url=payhip_outbound_url,
        admin_preview=True, meta_title=f"Preview: {p['title']} | LaifuDreams",
        meta_description=_product_meta_summary(p["title"]), og_type="product", product_price="%.2f" % (p["price_cents"] / 100), product_available=bool(payhip_outbound_url),
        canonical_url=public_url(f"/product/{p['slug']}"), meta_image=image_url,
        robots_content="noindex,nofollow",
    )


@app.route("/admin/product/<int:product_id>/unpublish", methods=["POST"])
@admin_required
def admin_product_unpublish(product_id):
    with db() as c:
        try:
            c.execute("BEGIN IMMEDIATE")
            p = c.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
            if not p:
                c.rollback()
                abort(404)
            if p["published"]:
                c.execute(
                    "UPDATE products SET published=0,updated_at=? WHERE id=?",
                    (utcnow(), product_id),
                )
            c.commit()
        except Exception:
            c.rollback()
            raise

    flash("Product unpublished. It is no longer visible on the storefront.")
    return redirect(url_for("admin"))


@app.route("/admin/product/<int:product_id>/delete", methods=["GET", "POST"])
@admin_required
def admin_product_delete(product_id):
    recovery_bundle = None
    preview_path = set_preview_path = None

    with db() as c:
        p = c.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
        if not p:
            abort(404)

        if request.method == "GET":
            return render_template(
                "admin_product_delete.html",
                p=p,
                meta_title="Delete Product | LaifuDreams",
                robots_content="noindex,nofollow",
            )

        if p["published"]:
            flash("Unpublish this product before permanent deletion.")
            return redirect(url_for("admin"))

        confirm_title = (request.form.get("confirm_title") or "").strip()
        confirmed = request.form.get("confirm_delete") == "yes"
        if confirm_title != p["title"] or not confirmed:
            flash("Permanent delete was not confirmed. Type the exact product title and check the confirmation box.")
            return render_template(
                "admin_product_delete.html",
                p=p,
                meta_title="Delete Product | LaifuDreams",
                robots_content="noindex,nofollow",
            ), 400

        try:
            c.execute("BEGIN IMMEDIATE")
            # Re-read inside the write transaction so confirmation cannot race an edit.
            p = c.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
            if not p:
                c.rollback()
                abort(404)
            if p["published"]:
                c.rollback()
                flash("Unpublish this product before permanent deletion.")
                return redirect(url_for("admin"))
            if confirm_title != p["title"]:
                c.rollback()
                flash("The product title changed. Permanent delete was cancelled.")
                return redirect(url_for("admin_product_delete", product_id=product_id))

            slug_history = c.execute(
                "SELECT old_slug,created_at FROM product_slug_history WHERE product_id=? ORDER BY created_at, old_slug",
                (product_id,),
            ).fetchall()

            # A recoverable delete is mandatory: if the bundle cannot be created,
            # do not remove either the DB row, slug history, or its live preview.
            recovery_bundle = _create_product_delete_recovery(p, slug_history)
            if p["preview_filename"]:
                preview_path = PRODUCTS_DIR / p["preview_filename"]
            if p["wallpaper_set_preview"]:
                set_preview_path = PRODUCTS_DIR / p["wallpaper_set_preview"]

            c.execute("DELETE FROM products WHERE id=?", (product_id,))
            c.commit()
        except RuntimeError as exc:
            c.rollback()
            flash(str(exc))
            return redirect(url_for("admin"))
        except Exception:
            c.rollback()
            raise

    # The database no longer references the preview, so live-file cleanup is now safe.
    _discard_file(preview_path)
    _discard_file(set_preview_path)

    flash(f"Product permanently deleted. Recovery bundle: {recovery_bundle.name}")
    return redirect(url_for("admin"))


@app.route("/health")
def health():
    return {"ok": True, "service": "LaifuDreams"}, 200


@app.errorhandler(400)
def bad_request(_error):
    return render_template("error.html", code=400, message="That request could not be processed safely."), 400


@app.errorhandler(429)
def too_many_requests(_error):
    return render_template("error.html", code=429, message="Too many attempts. Please try again later."), 429


@app.errorhandler(sqlite3.DatabaseError)
def database_failure(error):
    app.logger.error(
        "LaifuDreams database failure request_id=%s",
        getattr(g, "request_id", "-"),
        exc_info=(type(error), error, error.__traceback__),
    )
    return render_template("error.html", code=500, message="The store hit a temporary problem. Please try again."), 500


@app.errorhandler(500)
def server_failure(error):
    original = getattr(error, "original_exception", None) or error
    app.logger.error(
        "LaifuDreams server failure request_id=%s",
        getattr(g, "request_id", "-"),
        exc_info=(type(original), original, original.__traceback__),
    )
    return render_template("error.html", code=500, message="The store hit a temporary problem. Please try again."), 500


@app.errorhandler(404)
def not_found(_error):
    return render_template("error.html", code=404, message="That page drifted out of the dream."), 404


@app.errorhandler(413)
def too_large(_error):
    return render_template("error.html", code=413, message="That upload is too large."), 413


_require_current_schema()



# BEGIN LAIFUDREAMS_JOURNAL_V1
from laifudreams_blog.blog_blueprint import blog_bp as _laifu_journal_bp
app.register_blueprint(_laifu_journal_bp)
# END LAIFUDREAMS_JOURNAL_V1



# LaifuDreams Journal integrated editorial dashboard (admin login + global CSRF)

# LAIFUDREAMS JOURNAL STUDIO 3.0 PHASE 1
@app.route('/admin/journal/new', methods=['GET', 'POST'])
@admin_required
def journal_studio_new():
    from journal_studio_v3 import save
    from flask import request, redirect, url_for, render_template
    error = None
    post = {}
    if request.method == 'POST':
        post = request.form.to_dict()
        try:
            slug = save(request.form)
            flash('Draft created successfully.')
            return redirect(url_for('journal_studio_edit', slug=slug))
        except (ValueError, OSError) as exc:
            error = str(exc)[:220]
    return render_template('admin_journal_studio_editor.html', post=post,
        body=post.get('body',''), editing=False, error=error,
        meta_title='New Journal Article | LaifuDreams', robots_content='noindex,nofollow')

@app.route('/admin/journal/edit/<slug>', methods=['GET', 'POST'])
@admin_required
def journal_studio_edit(slug):
    from journal_studio_v3 import read_draft, save, to_markdown
    from laifudreams_blog.core import SLUG
    from flask import abort, request, redirect, url_for, render_template
    if not SLUG.fullmatch(slug): abort(404)
    try:
        post = read_draft(slug)
    except (ValueError, OSError, KeyError):
        abort(404)
    body = to_markdown(post.get('blocks', []))
    error = None
    if request.method == 'POST':
        try:
            save(request.form, original=slug)
            flash('Draft saved. Previous revision backed up.')
            return redirect(url_for('journal_studio_edit', slug=slug))
        except (ValueError, OSError) as exc:
            error = str(exc)[:220]
            post = request.form.to_dict()
            body = post.get('body','')
    return render_template('admin_journal_studio_editor.html', post=post,
        body=body, editing=True, error=error,
        meta_title='Edit Journal Article | LaifuDreams', robots_content='noindex,nofollow')
# END LAIFUDREAMS JOURNAL STUDIO 3.0 PHASE 1

# JOURNAL STUDIO 3.1 ARCHIVE ROUTES
@app.route('/admin/journal/archive/<slug>', methods=['POST'])
@admin_required
def journal_studio_archive(slug):
    from flask import request, redirect, url_for, flash, abort
    from journal_archive_v31 import archive, checked
    try: checked(slug)
    except ValueError: abort(404)
    if request.form.get('confirmation') != 'ARCHIVE':
        flash('Type ARCHIVE to confirm. Nothing changed.')
        return redirect(url_for('journal_admin'))
    try:
        archive(slug)
        flash('Draft safely archived. You can restore it below.')
    except (ValueError, OSError, TypeError) as exc:
        flash('Could not archive draft: ' + str(exc)[:180])
    return redirect(url_for('journal_admin'))

@app.route('/admin/journal/restore/<archive_id>', methods=['POST'])
@admin_required
def journal_studio_restore(archive_id):
    from flask import request, redirect, url_for, flash
    from journal_archive_v31 import restore
    if request.form.get('confirmation') != 'RESTORE':
        flash('Type RESTORE to confirm. Nothing changed.')
        return redirect(url_for('journal_admin'))
    try:
        restore(archive_id)
        flash('Draft restored successfully.')
    except (ValueError, OSError, TypeError) as exc:
        flash('Could not restore draft: ' + str(exc)[:180])
    return redirect(url_for('journal_admin'))
# END JOURNAL STUDIO 3.1 ARCHIVE ROUTES

@app.route('/admin/journal')
@admin_required
def journal_admin():
    from laifudreams_blog.core import BASE, read_post
    drafts=[]; approved=[]
    for folder, target in ((BASE/'drafts',drafts),(BASE/'published',approved)):
        for path in sorted(folder.glob('*.json')):
            try: target.append(read_post(path,need_approval=folder.name=='published'))
            except (ValueError,KeyError,TypeError): continue
    return render_template('admin_journal.html', rows=__import__('journal_studio_v3').listing(), archived_rows=__import__('journal_archive_v31').archived(), duplicate_check=__import__('journal_archive_v31').duplicate_status, drafts=drafts, approved=approved,
                           meta_title='Journal | LaifuDreams Admin',robots_content='noindex,nofollow')

@app.route('/admin/journal/preview/<slug>')
@admin_required
def journal_admin_preview(slug):
    from laifudreams_blog.core import BASE, SLUG, read_post
    from flask import abort
    if not SLUG.fullmatch(slug): abort(404)
    try: post=read_post(BASE/'drafts'/(slug+'.json'))
    except (OSError,ValueError,KeyError,TypeError): abort(404)
    return render_template('admin_journal_preview.html',post=post,
                           meta_title='Draft preview | LaifuDreams Admin',robots_content='noindex,nofollow')

@app.route('/admin/journal/approve/<slug>',methods=['POST'])
@admin_required
def journal_admin_approve(slug):
    from laifudreams_blog.core import SLUG
    from laifudreams_blog.manage import approve
    from flask import abort
    if not SLUG.fullmatch(slug): abort(404)
    if request.form.get('confirmation') != 'APPROVE':
        flash('Type APPROVE to confirm publication.'); return redirect(url_for('journal_admin'))
    try:
        from datetime import datetime
        from laifudreams_blog.core import TZ
        action = request.form.get('publish_action')
        today = datetime.now(TZ).date()
        if action == 'now':
            publish_date = today.isoformat()
            message = 'Article published now.'
        elif action == 'schedule':
            raw = request.form.get('publish_on') or ''
            from datetime import date
            chosen = date.fromisoformat(raw)
            if chosen <= today:
                raise ValueError('Scheduled date must be later than today. Use Publish now instead.')
            publish_date = chosen.isoformat()
            message = 'Article scheduled for '+publish_date+'.'
        else:
            raise ValueError('Choose Publish now or Schedule explicitly.')
        approve(slug,reviewer='LaifuDreams admin',pub_date=publish_date)
        flash(message)
    except (ValueError,FileExistsError,OSError,KeyError) as exc:
        flash('Could not approve article: '+str(exc)[:180])
    return redirect(url_for('journal_admin'))


# JOURNAL STUDIO 3.3 MEDIA UPLOAD
@app.route('/admin/journal/media/<slug>', methods=['POST'])
@admin_required
def journal33_media_upload(slug):
    from flask import jsonify, request
    from pathlib import Path
    from uuid import uuid4
    from io import BytesIO
    from laifudreams_blog.core import BASE, SLUG
    from journal_studio_v3 import read_draft
    if not SLUG.fullmatch(slug): return jsonify(error='Invalid article slug'), 400
    try: read_draft(slug)
    except (ValueError, OSError, KeyError): return jsonify(error='Save the draft before uploading'), 404
    uploaded=request.files.get('file')
    if not uploaded: return jsonify(error='Choose an image'), 400
    if request.content_length and request.content_length > 9*1024*1024: return jsonify(error='Upload exceeds 8 MB'), 413
    content=uploaded.stream.read(8*1024*1024+1)
    if len(content)>8*1024*1024: return jsonify(error='Upload exceeds 8 MB'), 413
    try:
        from PIL import Image, UnidentifiedImageError
        with Image.open(BytesIO(content)) as im:
            if im.format not in ('JPEG','PNG','WEBP'): raise ValueError('Use JPG, PNG, or WebP')
            if im.width*im.height>30000000: raise ValueError('Image dimensions too large')
            im.verify()
        with Image.open(BytesIO(content)) as im:
            im.load()
            if im.width*im.height>30000000: raise ValueError('Image dimensions too large')
    except (ValueError, OSError, UnidentifiedImageError) as exc:
        return jsonify(error='Invalid image: '+str(exc)[:120]), 400
    ext={'JPEG':'.jpg','PNG':'.png','WEBP':'.webp'}[im.format]
    directory=BASE/'static'/'articles'/slug
    directory.mkdir(parents=True,exist_ok=True)
    name='journal33-'+uuid4().hex+ext
    dest=directory/name
    with dest.open('xb') as f: f.write(content)
    return jsonify(url='/blog-assets/articles/'+slug+'/'+name)
# END JOURNAL STUDIO 3.3 MEDIA UPLOAD


# JOURNAL STUDIO 3.3.1 PUBLISH ACTIONS
@app.route('/admin/journal/publish-scheduled-now/<slug>', methods=['POST'])
@admin_required
def journal_admin_publish_scheduled_now(slug):
    from laifudreams_blog.core import BASE, SLUG, TZ, read_post
    from datetime import datetime
    import json
    from flask import abort
    if not SLUG.fullmatch(slug): abort(404)
    if request.form.get('confirmation') != 'PUBLISH NOW':
        flash('Type PUBLISH NOW to confirm.'); return redirect(url_for('journal_admin'))
    target = BASE/'published'/(slug+'.json')
    try:
        post = read_post(target, need_approval=True)
        today = datetime.now(TZ).date().isoformat()
        if post['publish_on'] <= today:
            flash('Article is already published.')
        else:
            post['publish_on'] = today
            from laifudreams_blog.core import validate
            validate(post, need_approval=True)
            from tempfile import NamedTemporaryFile
            import os
            with NamedTemporaryFile('w', encoding='utf-8', dir=str(target.parent), prefix='.publish-', suffix='.tmp', delete=False) as tmp:
                temp_path=tmp.name
                json.dump(post,tmp,ensure_ascii=False,indent=2)
                tmp.write('\n')
            try: os.replace(temp_path,target)
            finally:
                if os.path.exists(temp_path): os.unlink(temp_path)
            flash('Article published immediately (New York date).')
    except (OSError, ValueError, KeyError, TypeError) as exc:
        flash('Unable to publish scheduled article: '+str(exc)[:180])
    return redirect(url_for('journal_admin'))

# LAIFUDREAMS-VIDEO-HUB-V1
from video_hub import bp as _video_hub_bp
app.register_blueprint(_video_hub_bp)
# LAIFUDREAMS-CHRISTMAS-COLLECTION-V1
from christmas_collection import install_christmas_collection as _ld_install_christmas, add_video_sitemap as _ld_add_christmas_sitemap
_ld_install_christmas(app, public_url)
# LAIFUDREAMS-VIDEO-EDITOR-REGISTRATION-V1
from video_admin import bp as _video_admin_bp
app.register_blueprint(_video_admin_bp)

from wallpaper_library import UPLOAD_LIMIT as _wallpaper_library_upload_limit, WallpaperLibrary
_wallpaper_library = WallpaperLibrary(
    app, db, DATA, admin_required, _purpose_secret, _payhip_import_key, public_url,
)

from pet_photo_intake import register_pet_photos
_pet_photo_intake_limits = register_pet_photos(app, public_url)
from custom_orders import register as register_custom_orders
register_custom_orders(app, admin_required)

# laifudreams-breed-discovery-v1
from laifu_breed_discovery import install_breed_discovery
install_breed_discovery(app, db, public_url)

from laifu_growth_v3 import register_growth_pages

cat_wallpaper_packs = register_growth_pages(
    app, db, public_url, responsive_preview, wallpaper_pack_preview,
    _preview_source, _safe_payhip_url,
)


# LaifuDreams Daily Paw Drop
from daily_paw_drop import (GUIDE as _paw_guide, GUIDE_SLUG as _paw_guide_slug,
    register as _register_daily_paw, register_print_guide_sitemap as _register_paw_sitemap)
GUIDE_PAGES[_paw_guide_slug] = _paw_guide
_daily_paw_drop = _register_daily_paw(app, db, admin_required, _safe_payhip_url, public_url)

_register_paw_sitemap(app, public_url)

# LD-STOREFRONT-V1: explicit curated catalog selection, with safe fallback.
@app.template_global('storefront_home_cards')
def _ld_storefront_home_cards(original):
    order = ('dog-dreams-ultimate-wallpaper-bundle-volume-2',
             'ragdoll-dreams-fluffy-edition', 'poodle-dreams-wallpaper-pack',
             'pigeon-dreams-wallpaper-pack', 'shiba-inu-dreams-wallpaper-pack',
             'cavalier-dreams-wallpaper-pack')
    with db() as c:
        rows = c.execute("""SELECT p.*, c.name AS category_name,
            c.slug AS category_slug, c.visible AS category_visible
            FROM products p LEFT JOIN categories c ON c.id=p.category_id
            WHERE p.published=1 AND p.payhip_url IS NOT NULL AND p.payhip_url != ''
            AND p.preview_filename IS NOT NULL AND p.preview_filename != ''
            AND p.slug IN (?,?,?,?,?,?)""", order).fetchall()
    by_slug = {p['slug']: p for p in rows}
    if all(slug in by_slug for slug in order):
        return [by_slug[slug] for slug in order]
    return original

@app.template_global('storefront_spec_lines')
def _ld_storefront_spec_lines(text):
    import math
    import re
    result = []
    for line in (text or '').splitlines():
        line = line.strip()
        if not line:
            continue
        match = re.search(r"([0-9]{2,5})\s*[×xX]\s*([0-9]{2,5})", line)
        if match:
            w, h = map(int, match.groups())
            if w and h:
                divisor = math.gcd(w, h)
                line += f" ({w//divisor}:{h//divisor})"
        result.append(line)
    return result



# LaifuDreams puppy-heart icon aliases
from flask import send_from_directory as _send_brand_icon

def _register_puppy_icon_alias(route, filename, mimetype):
    if any(rule.rule == route and "GET" in rule.methods for rule in app.url_map.iter_rules()):
        return

    def serve_icon():
        return _send_brand_icon(
            app.static_folder, "brand/puppy-heart-v1/" + filename,
            mimetype=mimetype, max_age=3600,
        )

    app.add_url_rule(route, "_puppy_heart_" + route[1:], serve_icon)

_register_puppy_icon_alias("/favicon.ico", "favicon.ico", "image/x-icon")
_register_puppy_icon_alias("/apple-touch-icon.png", "apple-touch-icon.png", "image/png")
_register_puppy_icon_alias("/apple-touch-icon-precomposed.png", "apple-touch-icon.png", "image/png")
_register_puppy_icon_alias("/safari-pinned-tab.svg", "safari-pinned-tab.svg", "image/svg+xml")


from laifu_public_link_updates import register as _register_public_link_updates
_register_public_link_updates(app)

# laifu-final-audit-20261206
@app.before_request
def _redirect_old_before_you_order_link():
    if (request.method in ("GET", "HEAD") and request.path == "/your-pet-dreams"
            and request.args.to_dict(flat=False) == {"from": ["before-you-order"]}):
        return redirect("/your-pet-dreams#pocket-star", code=301)


# Free wallpaper sample downloads
_PUBLIC_FREE_SAMPLE_FILES = ('Bernie/Bernie-Landscape-720x405.webp', 'Bernie/Bernie-Phone-324x720.webp', 'Bernie/Bernie-Phone-332x720.webp', 'Bernie/Bernie-Portrait-Square-1254x1254.jpg', 'Bernie/Bernie-Tablet-540x720.webp', 'Jean-Pierre/Jean-Pierre-Landscape-720x405.webp', 'Jean-Pierre/Jean-Pierre-Multi-Pose-Square-1254x1254.jpg', 'Jean-Pierre/Jean-Pierre-Phone-324x720.webp', 'Jean-Pierre/Jean-Pierre-Portrait-Square-1254x1254.jpg', 'Jean-Pierre/Jean-Pierre-Tablet-540x720.webp')

@app.route("/free-wallpapers/download/<group>/<filename>")
def public_free_wallpaper_download(group, filename):
    sample = group + "/" + filename
    if sample not in _PUBLIC_FREE_SAMPLE_FILES:
        abort(404)
    return send_from_directory(
        Path(app.static_folder) / "free-wallpapers", sample,
        as_attachment=True, download_name=filename,
    )


# LaifuDreams keyword-gap release
from keyword_gap_pages import PUBLIC_PATHS as _keyword_gap_paths, register as _register_keyword_gap
_register_keyword_gap(app, public_url)


# LD-GROWTH-V3-4B
from my_pet_dream_v34b import register as _register_my_pet_dream_v34b
_register_my_pet_dream_v34b(app, DB)

# LD-GROWTH-V3-4C1
from my_pet_dream_admin_v34c1 import register as _register_my_pet_dream_admin_v34c1
_register_my_pet_dream_admin_v34c1(app, DB, admin_required)

# LD-GROWTH-V3-4C2
from my_pet_dream_preview_v34c2 import register as _register_my_pet_dream_preview_v34c2
_register_my_pet_dream_preview_v34c2(app, DB, admin_required)

# LD-GROWTH-V3-5A
from my_pet_dream_feedback_v35a import register as _register_my_pet_dream_feedback_v35a
_register_my_pet_dream_feedback_v35a(app, DB, admin_required)

# LD-GROWTH-V3-4E1
from my_pet_dream_notices_v34e1 import register as _register_my_pet_dream_notices_v34e1
_register_my_pet_dream_notices_v34e1(app, DB)

# LD-GROWTH-V3-4E3
from my_pet_dream_invites_v34e3 import register as _register_my_pet_dream_invites_v34e3, webhook as _portal_invite_webhook
_register_my_pet_dream_invites_v34e3(app, DB)

# LD-GROWTH-V3-7A
from preview_studio_v37a import register as _register_preview_studio_v37a, limits as _preview_studio_v37a_limits
_register_preview_studio_v37a(app, admin_required)

# LD-GROWTH-V3-7C
from preview_studio_beta_v37c import register as _register_preview_beta, limits as _preview_beta_limits
_register_preview_beta(app, admin_required)

from laifudreams_es.registration import register as _register_spanish_pilot
_register_spanish_pilot(
    app, db, _safe_payhip_url, _payhip_checkout_destination, _payhip_product_outbound_url,
    pack_preview=wallpaper_pack_preview, custom_checkout=_your_pet_checkout_destination,
    contact_view=contact,
)

if __name__ == "__main__":
    from waitress import serve
    port = int(os.environ.get("LAIFUDREAMS_PORT", "5071"))
    serve(app, host="127.0.0.1", port=port, threads=6)

# Corgi article display title aligned in the Journal source.
