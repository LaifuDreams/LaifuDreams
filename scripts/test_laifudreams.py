#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ast
import hashlib
import http.client
import importlib.util
import json
import os
import py_compile
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path

from jinja2 import Environment, FileSystemLoader
from PIL import Image
from werkzeug.security import generate_password_hash

EXPECTED_SCHEMA = (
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
EXPECTED_HEADERS = {
    "x-content-type-options": "nosniff",
    "strict-transport-security": "max-age=31536000",
    "x-frame-options": "DENY",
    "referrer-policy": "strict-origin-when-cross-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
}
EXPECTED_CSP_DIRECTIVES = (
    "default-src 'self'",
    "base-uri 'self'",
    "form-action 'self' https://812f3ac9.sibforms.com",
    "frame-ancestors 'none'",
    "object-src 'none'",
    "script-src 'self' https://sibforms.com https://www.google.com/recaptcha/ https://www.gstatic.com/recaptcha/ https://connect.facebook.net",
    "script-src-attr 'none'",
    "style-src 'self'",
    "style-src-attr 'none'",
    "img-src 'self' data: https://www.facebook.com",
    "font-src 'self'",
    "connect-src 'self' https://812f3ac9.sibforms.com https://sibforms.com https://www.google.com/recaptcha/ https://www.facebook.com",
    "frame-src https://www.google.com/recaptcha/ https://recaptcha.google.com/recaptcha/",
    "manifest-src 'self'",
    "media-src 'self'",
    "worker-src 'self'",
)
INLINE_TEMPLATE_PATTERNS = {
    "inline script": re.compile(r"<script\b(?![^>]*\bsrc\s*=)(?![^>]*\btype\s*=\s*[\"\']application/ld\+json[\"\'])[^>]*>", re.I),
    "inline style block": re.compile(r"<style\b[^>]*>", re.I),
    "style attribute": re.compile(r"\bstyle\s*=", re.I),
    "inline event handler": re.compile(r"\bon[a-z]+\s*=", re.I),
    "javascript URL": re.compile(r"javascript\s*:", re.I),
}

# S1.1: application/ld+json is a non-executable structured-data block.
# Keep executable inline scripts forbidden while permitting JSON-LD SEO data.
assert INLINE_TEMPLATE_PATTERNS["inline script"].search("<script>alert(1)</script>")
assert INLINE_TEMPLATE_PATTERNS["inline script"].search("<script type=\"text/javascript\">alert(1)</script>")
assert not INLINE_TEMPLATE_PATTERNS["inline script"].search("<script type=\"application/ld+json\">{}</script>")
PUBLIC_PATHS = (
    "/", "/shop", "/about", "/faq", "/license", "/privacy", "/terms", "/contact",
    "/admin/login", "/health", "/sitemap.xml", "/robots.txt",
)


def say(msg: str = "") -> None:
    print(msg, flush=True)


def fail(msg: str) -> None:
    raise RuntimeError(msg)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sqlite_backup(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=10)
    target = sqlite3.connect(dst, timeout=10)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()


def db_integrity(path: Path) -> str:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    try:
        return str(con.execute("PRAGMA integrity_check").fetchone()[0])
    finally:
        con.close()


def schema_rows(path: Path) -> tuple[tuple[int, str], ...]:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    try:
        rows = con.execute(
            "SELECT version,name FROM schema_migrations ORDER BY version"
        ).fetchall()
        return tuple((int(v), str(n)) for v, n in rows)
    finally:
        con.close()


class S1HeadParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.metas = []
        self.links = []
        self.jsonld = []
        self._in_jsonld = False
        self._jsonld_parts = []

    def handle_starttag(self, tag, attrs):
        data = {str(k).lower(): (v or "") for k, v in attrs}
        if tag.lower() == "meta":
            self.metas.append(data)
        elif tag.lower() == "link":
            self.links.append(data)
        elif tag.lower() == "script" and data.get("type", "").lower() == "application/ld+json":
            self._in_jsonld = True
            self._jsonld_parts = []

    def handle_data(self, data):
        if self._in_jsonld:
            self._jsonld_parts.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "script" and self._in_jsonld:
            self.jsonld.append("".join(self._jsonld_parts).strip())
            self._in_jsonld = False
            self._jsonld_parts = []


def validate_s1_rendered_html(body: str) -> None:
    parser = S1HeadParser()
    parser.feed(body)

    def meta_value(key: str, value: str):
        for item in parser.metas:
            if item.get(key) == value:
                return item.get("content")
        return None

    if meta_value("property", "og:site_name") != "LaifuDreams":
        fail("S1 rendered og:site_name is missing or incorrect")
    for name in ("twitter:title", "twitter:description", "twitter:image"):
        if not meta_value("name", name):
            fail(f"S1 rendered {name} is missing or empty")
    if meta_value("name", "twitter:card") != "summary_large_image":
        fail("S1 rendered twitter:card is missing or incorrect")
    og_image = meta_value("property", "og:image")
    twitter_image = meta_value("name", "twitter:image")
    if not og_image or og_image != twitter_image:
        fail("S1 rendered OG/Twitter image defaults disagree")
    if not og_image.startswith("https://"):
        fail("S1 rendered share image is not an absolute HTTPS URL")

    canonical = next((x.get("href") for x in parser.links if "canonical" in x.get("rel", "").split()), None)
    if not canonical or not canonical.startswith("https://laifudreams.com"):
        fail("S1 rendered canonical is missing or not on laifudreams.com")
    if not any("manifest" in x.get("rel", "").split() and x.get("href") for x in parser.links):
        fail("S1 rendered manifest link is missing")
    if not any("apple-touch-icon" in x.get("rel", "").split() and x.get("href") for x in parser.links):
        fail("S1 rendered Apple touch icon link is missing")

    if len(parser.jsonld) != 1:
        fail(f"S1 expected exactly one rendered JSON-LD block; found {len(parser.jsonld)}")
    try:
        data = json.loads(parser.jsonld[0])
    except Exception as exc:
        fail(f"S1 rendered JSON-LD is not valid JSON: {exc}")
    graph = data.get("@graph") if isinstance(data, dict) else None
    if not isinstance(graph, list):
        fail("S1 rendered JSON-LD @graph is missing")
    by_type = {item.get("@type"): item for item in graph if isinstance(item, dict)}
    website = by_type.get("WebSite")
    org = by_type.get("Organization")
    if not website or website.get("name") != "LaifuDreams" or website.get("url") != "https://laifudreams.com/":
        fail("S1 rendered WebSite JSON-LD values are incorrect")
    if not org or org.get("name") != "LaifuDreams" or org.get("url") != "https://laifudreams.com/":
        fail("S1 rendered Organization JSON-LD values are incorrect")
    same_as = org.get("sameAs")
    if same_as != ['https://www.facebook.com/LaifuDreams', 'https://payhip.com/LaifuDreams', 'https://www.instagram.com/laifudreams/', 'https://x.com/LaifuDreams', 'https://www.tiktok.com/@laifudreams', 'https://www.pinterest.com/laifudreams/', 'https://www.youtube.com/@laifudreams']:
        fail(f"S1 rendered Organization sameAs is incorrect: {same_as!r}")


def s1_verifier_self_test() -> None:
    good = """<html><head>
    <link rel="canonical" href="https://laifudreams.com/">
    <link rel="manifest" href="/static/brand/site.webmanifest">
    <link rel="apple-touch-icon" href="/static/brand/apple-touch-icon.png">
    <meta property="og:site_name" content="LaifuDreams">
    <meta property="og:image" content="https://laifudreams.com/static/brand/laifudreams-social-preview.png">
    <meta name="twitter:card" content="summary_large_image">
    <meta name="twitter:title" content="LaifuDreams">
    <meta name="twitter:description" content="Art">
    <meta name="twitter:image" content="https://laifudreams.com/static/brand/laifudreams-social-preview.png">
    <script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"WebSite","name":"LaifuDreams","url":"https://laifudreams.com/"},{"@type":"Organization","name":"LaifuDreams","url":"https://laifudreams.com/","sameAs":["https://www.facebook.com/LaifuDreams","https://payhip.com/LaifuDreams","https://www.instagram.com/laifudreams/","https://x.com/LaifuDreams","https://www.tiktok.com/@laifudreams","https://www.pinterest.com/laifudreams/","https://www.youtube.com/@laifudreams"]}]}</script>
    </head></html>"""
    validate_s1_rendered_html(good)
    bad = good.replace('"@type":"WebSite"', '"@type":"MissingWebSite"')
    try:
        validate_s1_rendered_html(bad)
    except RuntimeError:
        pass
    else:
        fail("S1 rendered verifier self-test failed to reject missing WebSite")



def _jsonld_items(body: str):
    parser = S1HeadParser()
    parser.feed(body)
    items = []
    for raw in parser.jsonld:
        try:
            data = json.loads(raw)
        except Exception as exc:
            fail(f"Rendered JSON-LD is not valid JSON: {exc}")
        if isinstance(data, dict) and isinstance(data.get("@graph"), list):
            items.extend(x for x in data["@graph"] if isinstance(x, dict))
        elif isinstance(data, dict):
            items.append(data)
    return items


def validate_s2_category_html(body: str, expected_name: str, expected_url: str) -> None:
    items = _jsonld_items(body)
    crumbs = [x for x in items if x.get("@type") == "BreadcrumbList"]
    if len(crumbs) != 1:
        fail(f"S2 category expected one BreadcrumbList; found {len(crumbs)}")
    entries = crumbs[0].get("itemListElement")
    if not isinstance(entries, list) or len(entries) != 3:
        fail("S2 category BreadcrumbList should contain Home, Shop, and category")
    names = [x.get("name") for x in entries if isinstance(x, dict)]
    if names != ["Home", "Shop", expected_name]:
        fail(f"S2 category breadcrumb names incorrect: {names!r}")
    if entries[-1].get("item") != expected_url:
        fail("S2 category BreadcrumbList canonical URL is incorrect")
    if 'class="breadcrumbs"' not in body or 'aria-label="Breadcrumb"' not in body:
        fail("S2 visible category breadcrumb is missing")


def validate_s2_product_html(body: str, expected_title: str, expected_url: str, expected_price: str, require_offer: bool) -> None:
    items = _jsonld_items(body)
    products = [x for x in items if x.get("@type") == "Product"]
    crumbs = [x for x in items if x.get("@type") == "BreadcrumbList"]
    if len(products) != 1:
        fail(f"S2 product expected one Product JSON-LD object; found {len(products)}")
    if len(crumbs) != 1:
        fail(f"S2 product expected one BreadcrumbList; found {len(crumbs)}")
    product = products[0]
    if product.get("name") != expected_title or product.get("url") != expected_url:
        fail("S2 Product name/canonical URL is incorrect")
    brand = product.get("brand")
    if not isinstance(brand, dict) or brand.get("@id") != "https://laifudreams.com/#organization":
        fail("S2 Product brand does not reference the LaifuDreams Organization")
    if require_offer:
        offer = product.get("offers")
        if not isinstance(offer, dict) or offer.get("@type") != "Offer":
            fail("S2 available product is missing Offer structured data")
        if offer.get("url") != expected_url or offer.get("priceCurrency") != "USD" or offer.get("price") != expected_price:
            fail(f"S2 Offer URL/currency/price incorrect: {offer!r}")
        if offer.get("availability") != "https://schema.org/InStock":
            fail("S2 Offer availability should be InStock for a validated Payhip product")
        seller = offer.get("seller")
        if not isinstance(seller, dict) or seller.get("@id") != "https://laifudreams.com/#organization":
            fail("S2 Offer seller does not reference the LaifuDreams Organization")
    elif product.get("offers") is not None:
        fail("S2 coming-soon product must not publish an Offer")
    if 'class="breadcrumbs"' not in body or 'aria-label="Breadcrumb"' not in body:
        fail("S2 visible product breadcrumb is missing")


def s2_verifier_self_test() -> None:
    good = """<html><head>
    <script type="application/ld+json">{"@context":"https://schema.org","@type":"Product","name":"Test Pack","url":"https://laifudreams.com/product/test-pack","brand":{"@id":"https://laifudreams.com/#organization"},"offers":{"@type":"Offer","url":"https://laifudreams.com/product/test-pack","priceCurrency":"USD","price":"4.99","availability":"https://schema.org/InStock","seller":{"@id":"https://laifudreams.com/#organization"}}}</script>
    <script type="application/ld+json">{"@context":"https://schema.org","@type":"BreadcrumbList","itemListElement":[{"@type":"ListItem","position":1,"name":"Home","item":"https://laifudreams.com/"},{"@type":"ListItem","position":2,"name":"Shop","item":"https://laifudreams.com/shop"},{"@type":"ListItem","position":3,"name":"Test Pack","item":"https://laifudreams.com/product/test-pack"}]}</script>
    </head><body><nav class="breadcrumbs" aria-label="Breadcrumb"></nav></body></html>"""
    validate_s2_product_html(good, "Test Pack", "https://laifudreams.com/product/test-pack", "4.99", True)
    bad = good.replace('"@type":"Offer"', '"@type":"NotOffer"')
    try:
        validate_s2_product_html(bad, "Test Pack", "https://laifudreams.com/product/test-pack", "4.99", True)
    except RuntimeError:
        pass
    else:
        fail("S2 verifier self-test failed to reject a missing Offer")

S3_FIXED_PATHS = ("/", "/shop", "/about", "/faq", "/contact", "/license", "/privacy", "/terms", "/your-pet-dreams")
S3_BASE_URL = "https://laifudreams.com"
S3_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


def _s3_lastmod_from_db(value) -> str:
    raw = str(value or "").strip()
    if len(raw) < 10:
        fail(f"S3 product updated_at is missing/invalid: {raw!r}")
    try:
        return date.fromisoformat(raw[:10]).isoformat()
    except ValueError as exc:
        fail(f"S3 product updated_at has invalid date: {raw!r}: {exc}")


def validate_s3_sitemap(body, db_path: Path, fixed_paths=S3_FIXED_PATHS) -> int:
    try:
        root = ET.fromstring(body)
    except Exception as exc:
        fail(f"S3 sitemap XML parse failed: {exc}")
    if root.tag != S3_NS + "urlset":
        fail(f"S3 sitemap root unexpected: {root.tag!r}")

    nodes = root.findall(S3_NS + "url")
    if not nodes:
        fail("S3 sitemap contains no URL entries")
    loc_to_lastmod = {}
    for node in nodes:
        locs = node.findall(S3_NS + "loc")
        if len(locs) != 1 or not (locs[0].text or "").strip():
            fail("S3 sitemap entry must contain exactly one non-empty <loc>")
        loc = (locs[0].text or "").strip()
        if loc in loc_to_lastmod:
            fail(f"S3 sitemap contains duplicate URL: {loc}")
        parts = urllib.parse.urlsplit(loc)
        if parts.scheme != "https" or parts.netloc.lower() != "laifudreams.com":
            fail(f"S3 sitemap URL is not canonical HTTPS LaifuDreams: {loc}")
        if parts.query or parts.fragment:
            fail(f"S3 sitemap URL contains query/fragment: {loc}")
        if "//" in parts.path or (parts.path != "/" and parts.path.endswith("/")):
            fail(f"S3 sitemap URL path is not clean canonical form: {loc}")
        mods = node.findall(S3_NS + "lastmod")
        if len(mods) > 1:
            fail(f"S3 sitemap URL has duplicate lastmod: {loc}")
        loc_to_lastmod[loc] = (mods[0].text or "").strip() if mods else ""

    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
    try:
        categories = [
            str(r[0]) for r in con.execute(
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
        ]
        products = [
            (str(r[0]), r[1]) for r in con.execute(
                "SELECT slug,updated_at FROM products WHERE published=1 ORDER BY id"
            ).fetchall()
        ]
        old_slugs = [str(r[0]) for r in con.execute("SELECT old_slug FROM product_slug_history").fetchall()]
    finally:
        con.close()

    expected_fixed = {S3_BASE_URL + ("/" if p == "/" else p) for p in fixed_paths}
    expected_categories = {S3_BASE_URL + "/category/" + slug for slug in categories}
    expected_products = {S3_BASE_URL + "/product/" + slug for slug, _ in products}
    expected_all = expected_fixed | expected_categories | expected_products
    actual = set(loc_to_lastmod)
    if actual != expected_all:
        missing = sorted(expected_all - actual)
        extra = sorted(actual - expected_all)
        fail(f"S3 sitemap coverage mismatch; missing={missing!r} extra={extra!r}")

    for slug, updated_at in products:
        loc = S3_BASE_URL + "/product/" + slug
        expected_lastmod = _s3_lastmod_from_db(updated_at)
        if loc_to_lastmod.get(loc) != expected_lastmod:
            fail(
                f"S3 product lastmod mismatch for {slug!r}: "
                f"{loc_to_lastmod.get(loc)!r} != {expected_lastmod!r}"
            )

    historical_urls = {S3_BASE_URL + "/product/" + slug for slug in old_slugs}
    leaked_history = sorted(actual & historical_urls)
    if leaked_history:
        fail(f"S3 historical product slug leaked into sitemap: {leaked_history!r}")
    return len(nodes)


def s3_verifier_self_test() -> None:
    with tempfile.TemporaryDirectory(prefix="laifu-s3-verifier-") as td:
        db_path = Path(td) / "s3.db"
        con = sqlite3.connect(db_path)
        try:
            con.executescript(
                """
                CREATE TABLE categories(id INTEGER PRIMARY KEY, slug TEXT, name TEXT, sort_order INTEGER, visible INTEGER);
                CREATE TABLE products(id INTEGER PRIMARY KEY, slug TEXT, category_id INTEGER, published INTEGER, updated_at TEXT);
                CREATE TABLE product_slug_history(old_slug TEXT, product_id INTEGER, created_at TEXT);
                """
            )
            con.executemany(
                "INSERT INTO categories(id,slug,name,sort_order,visible) VALUES(?,?,?,?,?)",
                [(1,"animals","Animals",10,1),(2,"empty","Empty",20,1),(3,"hidden","Hidden",30,0)],
            )
            con.executemany(
                "INSERT INTO products(id,slug,category_id,published,updated_at) VALUES(?,?,?,?,?)",
                [(1,"dog-pack",1,1,"2026-09-27T12:00:00+00:00"),(2,"hidden-cat-product",3,1,"2026-09-26T12:00:00+00:00")],
            )
            con.execute(
                "INSERT INTO product_slug_history(old_slug,product_id,created_at) VALUES(?,?,?)",
                ("dog-pack-old",1,"2026-09-27T00:00:00+00:00"),
            )
            con.commit()
        finally:
            con.close()

        root = ET.Element("urlset", {"xmlns":"http://www.sitemaps.org/schemas/sitemap/0.9"})
        entries = [(S3_BASE_URL + ("/" if p == "/" else p), "") for p in S3_FIXED_PATHS]
        entries += [(S3_BASE_URL + "/category/animals", "")]
        entries += [
            (S3_BASE_URL + "/product/dog-pack", "2026-09-27"),
            (S3_BASE_URL + "/product/hidden-cat-product", "2026-09-26"),
        ]
        for loc,lastmod in entries:
            u=ET.SubElement(root,"url"); ET.SubElement(u,"loc").text=loc
            if lastmod: ET.SubElement(u,"lastmod").text=lastmod
        good = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        validate_s3_sitemap(good, db_path)

        bad_root = ET.fromstring(good)
        for node in bad_root.findall(S3_NS + "url"):
            loc = node.find(S3_NS + "loc")
            if loc is not None and loc.text == S3_BASE_URL + "/product/dog-pack":
                lm = node.find(S3_NS + "lastmod")
                if lm is not None:
                    node.remove(lm)
                break
        try:
            validate_s3_sitemap(ET.tostring(bad_root, encoding="utf-8", xml_declaration=True), db_path)
        except RuntimeError:
            pass
        else:
            fail("S3 verifier self-test failed to reject missing product lastmod")

def static_checks(app_root: Path) -> None:
    say("=== STATIC CHECKS ===")
    s1_verifier_self_test()
    s2_verifier_self_test()
    s3_verifier_self_test()
    pyfiles = [app_root / "app.py"] + sorted((app_root / "scripts").glob("*.py"))
    pyfiles = [p for p in pyfiles if p.is_file()]
    for path in pyfiles:
        py_compile.compile(str(path), doraise=True)
    say(f"Python syntax: PASSED ({len(pyfiles)} file(s))")

    tdir = app_root / "templates"
    templates = sorted(tdir.rglob("*.html"))
    env = Environment()
    for path in templates:
        source = path.read_text(encoding="utf-8")
        env.parse(source)
        for label, pattern in INLINE_TEMPLATE_PATTERNS.items():
            match = pattern.search(source)
            if match:
                line = source.count("\n", 0, match.start()) + 1
                fail(f"{path.relative_to(tdir)} contains forbidden {label} at line {line}")
    say(f"Jinja parse + CSP inline-content gate: PASSED ({len(templates)} template(s))")

    # U5: mobile product pages must surface purchase context before the tall preview
    # without changing the desktop two-column composition. This is a static layout
    # contract; product-route rendering is covered later in the isolated suite.
    product_template = (tdir / "product.html").read_text(encoding="utf-8")
    store_css = (app_root / "static" / "css" / "store.css").read_text(encoding="utf-8")
    for marker in (
        'class="product-summary"',
        'class="detail-price"',
        'class="button primary buy-button"',
        'class="product-preview"',
        'class="product-body"',
        'Secure checkout and instant file delivery are handled by Payhip.',
    ):
        if marker not in product_template:
            fail(f"U5 product template marker missing: {marker}")
    for marker in (
        'grid-template-areas:"preview summary" "preview body"',
        'grid-template-areas:"summary" "preview" "body"',
        '.product-summary{grid-area:summary',
        '.product-preview{grid-area:preview',
        '.product-body{grid-area:body',
        '@media(max-width:850px)',
    ):
        if marker not in store_css:
            fail(f"U5 responsive layout marker missing: {marker}")
    if product_template.index('class="button primary buy-button"') > product_template.index('class="product-preview"'):
        fail("U5 purchase CTA is not before the preview in document order")
    say("U5 mobile purchase-priority product layout: PASSED")

    # U6: custom offer precedes real founder transformation proof.
    home_template = (tdir / "home.html").read_text(encoding="utf-8")
    for marker in ('class="hero-copy"', 'class="hero-actions"', 'class="custom-pet-proof"',
                   'Create Your Pet →', 'Browse ready-made wallpapers', 'fetchpriority="high"',
                   "url_for('your_pet_dreams')", "url_for('shop')", 'Solo Star · $29.99',
                   'One portrait pose.', 'one consolidated minor revision round', 'demonstration examples'):
        if marker not in home_template:
            fail(f"U6 custom-pet home template marker missing: {marker}")
    if home_template.index('class="hero-copy"') > home_template.index('class="custom-pet-proof"'):
        fail("U6 homepage copy must precede the transformation proof")
    actions = home_template.split('class="hero-actions"', 1)[1].split('</div>', 1)[0]
    if actions.index("url_for('your_pet_dreams')") > actions.index("url_for('shop')"):
        fail("U6 custom-pet CTA must precede ready-made browsing")
    for name in ('bernie-photo.webp', 'jean-photo.webp', 'bernie-phone-crop.webp', 'jean-phone-crop.webp'):
        relative = 'your-pet-dreams/' + name
        if relative not in home_template or not (tdir.parent / 'static' / relative).is_file():
            fail(f"U6 real transformation asset missing: {relative}")
    for marker in ('.custom-pet-proof img{', 'object-fit:contain',
                   '.custom-pet-home{grid-template-columns:1fr}',
                   '.custom-pet-proof{order:2;',
                   '.custom-pet-home .hero-actions{flex-direction:column;align-items:stretch}'):
        if marker not in store_css:
            fail(f"U6 responsive transformation layout missing: {marker}")
    say("U6 custom-pet homepage CTA + real transformations + mobile contract: PASSED")

    # U7: navigation exposes an accessible current-page state and the footer
    # contains only real, intentionally configured destinations.
    base_template = (tdir / "base.html").read_text(encoding="utf-8")
    for marker in (
        '<!-- LaifuDreams U7 footer + current navigation -->',
        'aria-current="page"',
        "url_for('contact')",
        "url_for('payhip_store_outbound')",
        'https://www.facebook.com/LaifuDreams',
        'aria-label="Store and social links"',
    ):
        if marker not in base_template:
            fail(f"U7 base template marker missing: {marker}")
    # S1.2: count only visible Facebook anchors. S1 legitimately repeats the
    # same official URL inside Organization.sameAs JSON-LD.
    facebook_anchors = re.findall(
        r"<a\b[^>]*\bhref=['\"]https://www\.facebook\.com/LaifuDreams['\"][^>]*>",
        base_template,
        re.I,
    )
    if len(facebook_anchors) != 1:
        fail(f"U7 visible Facebook destination should appear exactly once in base.html; found {len(facebook_anchors)}")
    # B8.2: the owner supplied these actual social profiles.
    for label, destination in [('Instagram', 'https://www.instagram.com/laifudreams/'), ('X', 'https://x.com/LaifuDreams'), ('TikTok', 'https://www.tiktok.com/@laifudreams'), ('Pinterest', 'https://www.pinterest.com/laifudreams/'), ('YouTube', 'https://www.youtube.com/@laifudreams')]:
        expected = '<a href="' + destination + '" target="_blank" rel="noopener">' + label + '</a>'
        if base_template.count(expected) != 1:
            fail(f"U7 configured social link missing/duplicated: {label}")
    for marker in (
        '/* LaifuDreams U7 footer + current-navigation override */',
        '.desktop-nav a.is-current',
        '.mobile-nav a.is-current',
        '.site-footer a.is-current',
        '.footer-link-groups',
        '.footer-social',
    ):
        if marker not in store_css:
            fail(f"U7 navigation/footer CSS marker missing: {marker}")
    say("U7 footer links + accessible current-navigation state: PASSED")

    # U8: bounded server-side pagination for shop/category catalogs.
    app_text = (app_root / "app.py").read_text(encoding="utf-8")
    shop_text = (app_root / "templates" / "shop.html").read_text(encoding="utf-8")
    cat_text = (app_root / "templates" / "category.html").read_text(encoding="utf-8")
    if app_text.count("per_page = 12") < 2 or app_text.count("LIMIT ? OFFSET ?") < 2:
        fail("U8 server-side pagination query contract missing")
    for label, body in (("shop", shop_text), ("category", cat_text)):
        for marker in ('class="pagination"', 'rel="prev"', 'rel="next"', 'Page {{page}} of {{pages}}'):
            if marker not in body:
                fail(f"U8 {label} pagination marker missing: {marker}")
    say("U8 catalog pagination contract: PASSED")

    # S1 site identity + social SEO source contract. Rendered JSON-LD is
    # validated later by parsing the actual home response; do not confuse
    # Jinja/Python dict source syntax with rendered JSON quote/spacing.
    base_text = (app_root / "templates" / "base.html").read_text(encoding="utf-8")
    s1_required = (
        '<!-- LaifuDreams S1 SEO identity -->',
        'property="og:site_name" content="LaifuDreams"',
        'name="twitter:title"',
        'name="twitter:description"',
        'name="twitter:image"',
        'rel="manifest"',
        'rel="apple-touch-icon"',
        'https://www.facebook.com/LaifuDreams',
        'https://payhip.com/LaifuDreams',
    )
    for marker in s1_required:
        if marker not in base_text:
            fail(f"S1 metadata marker missing: {marker}")
    for schema_type in ("WebSite", "Organization"):
        pattern = re.compile(r"['\"]@type['\"]\s*:\s*['\"]" + re.escape(schema_type) + r"['\"]")
        if not pattern.search(base_text):
            fail(f"S1 JSON-LD source type missing: {schema_type}")
        # Non-vacuous verifier self-test: the matcher must reject a missing or changed type.
        if pattern.search("{'@type':'Not" + schema_type + "'}") or pattern.search("{'name':'LaifuDreams'}"):
            fail(f"S1 JSON-LD source verifier self-test failed: {schema_type}")
    for rel in (
        "static/brand/laifudreams-social-preview.png",
        "static/brand/favicon-32x32.png",
        "static/brand/favicon-16x16.png",
        "static/brand/apple-touch-icon.png",
        "static/brand/site.webmanifest",
    ):
        assert (app_root / rel).is_file(), f"S1 brand asset missing: {rel}"
    say("S1 site identity + social metadata contract: PASSED")

    # S2: store-native Product/Offer + BreadcrumbList structured data and
    # matching visible breadcrumbs. Offer is conditional on a validated Payhip link.
    product_text = (tdir / "product.html").read_text(encoding="utf-8")
    category_text = (tdir / "category.html").read_text(encoding="utf-8")
    for marker in (
        '<!-- LaifuDreams S2 product + breadcrumb structured data -->',
        "'@type':'Product'", "'@type':'Offer'", "'priceCurrency':'USD'",
        "'availability':'https://schema.org/InStock'", "'@type':'BreadcrumbList'",
        'class="breadcrumbs"', 'aria-label="Breadcrumb"',
        'Secure checkout and instant file delivery are handled by Payhip.',
    ):
        if marker not in product_text:
            fail(f"S2 product template marker missing: {marker}")
    for marker in (
        '<!-- LaifuDreams S2 category breadcrumb structured data -->',
        "'@type':'BreadcrumbList'", 'class="breadcrumbs"', 'aria-label="Breadcrumb"',
    ):
        if marker not in category_text:
            fail(f"S2 category template marker missing: {marker}")
    if product_text.count("'@type':'Offer'") != 1:
        fail("S2 product template should define exactly one conditional Offer")
    if 'if payhip_outbound_url' not in product_text:
        fail("S2 Offer is not guarded by validated Payhip availability")
    if '/* LaifuDreams S2 breadcrumbs */' not in store_css:
        fail("S2 breadcrumb CSS marker missing")
    say("S2 Product/Offer + breadcrumb source contract: PASSED")

    app_text = (app_root / "app.py").read_text(encoding="utf-8")
    for marker in (
        "# LaifuDreams S3 sitemap correctness",
        "import xml.etree.ElementTree as ET",
        'ET.Element("urlset"',
        'ET.SubElement(url_node, "loc").text = loc',
        'ET.SubElement(url_node, "lastmod").text = lastmod',
        'public_url("/license")',
        'public_url("/privacy")',
        'public_url("/terms")',
        "AND EXISTS (",
        "SELECT slug,updated_at FROM products WHERE published=1 ORDER BY id",
    ):
        if marker not in app_text:
            fail(f"S3 sitemap source marker missing: {marker}")
    app_tree = ast.parse(app_text)
    sitemap_nodes = [n for n in app_tree.body if isinstance(n, ast.FunctionDef) and n.name == "sitemap"]
    if len(sitemap_nodes) != 1:
        fail(f"S3 expected exactly one sitemap function, found {len(sitemap_nodes)}")
    sitemap_segment = ast.get_source_segment(app_text, sitemap_nodes[0]) or ""
    if "product_slug_history" in sitemap_segment:
        fail("S3 sitemap must not source historical product slugs")
    if 'items = "".join' in sitemap_segment or '<url><loc>' in sitemap_segment:
        fail("S3 sitemap reverted to manual XML string concatenation")
    say("S3 sitemap source contract: PASSED")

    # S4: filtered shop variants and empty categories are noindex,follow while
    # clean catalog/category pages retain their self-canonical indexable state.
    for marker in (
        'filtered_variant = any(key in request.args for key in ("category", "q", "sort"))',
        'robots_content="noindex,follow" if filtered_variant else "index,follow"',
        'robots_content="noindex,follow" if total == 0 else "index,follow"',
        'canonical_url=public_url("/shop")',
        'canonical_url=public_url(f"/category/{slug}")',
    ):
        if marker not in app_text:
            fail(f"S4 indexing-control source marker missing: {marker}")
    say("S4 indexing-control source contract: PASSED")

    # B2 Payhip/shop integration contract.
    assert "shop.laifudreams.com" in app_text, "B2 branded Payhip host readiness missing"
    assert app_text.count("AND EXISTS (") >= 2, "B2 empty-category public filtering missing"
    product_text = (tdir / "product.html").read_text(encoding="utf-8")
    admin_product_text = (tdir / "admin_product_form.html").read_text(encoding="utf-8")
    assert "Buy Now — {{p['price_cents']|money}}" in product_text, "B7 priced Buy Now CTA missing"
    assert "Secure checkout and instant file delivery are handled by Payhip." in product_text, "B2 checkout disclosure missing"
    assert "payhip.com/buy?link=PRODUCT_KEY" in admin_product_text, "B2 direct-checkout admin guidance missing"
    say("B2 Payhip/shop integration source contract: PASSED")

    # B3 merchandising: featured support already existed before this release; B3
    # adds automatic New badges and related-product discovery without schema churn.
    cards_text = (tdir / "_product_cards.html").read_text(encoding="utf-8")
    home_text = (tdir / "home.html").read_text(encoding="utf-8")
    admin_text = (tdir / "admin.html").read_text(encoding="utf-8")
    for marker in (
        "NEW_PRODUCT_DAYS = 30",
        'app.jinja_env.globals["is_new_product"] = is_new_product',
        "# LaifuDreams B3: prioritize published products from the same collection",
        "LIMIT 4",
        "related=related",
    ):
        if marker not in app_text:
            fail(f"B3 app merchandising marker missing: {marker}")
    for marker in (
        'class="new-badge">New</span>',
        "is_new_product(p['created_at'])",
    ):
        if marker not in cards_text:
            fail(f"B3 product-card marker missing: {marker}")
    for marker in (
        "from '_product_cards.html' import product_cards",
        'class="section-block related-products"',
        "You may also like",
        "product_cards(related)",
    ):
        if marker not in product_text:
            fail(f"B3 product merchandising marker missing: {marker}")
    if "Featured favorites" not in home_text or "New in the shop" not in home_text:
        fail("B3 lost existing homepage featured/new merchandising sections")
    legacy_b3_status = "· New" in admin_text and "· Featured" in admin_text
    b5_status_badges = (
        'class="admin-status is-new">New</span>' in admin_text
        and 'class="admin-status is-featured">Featured</span>' in admin_text
    )
    if not (legacy_b3_status or b5_status_badges):
        fail("B3 admin product status merchandising markers missing")
    if "The New badge is automatic for the first 30 days" not in admin_product_text:
        fail("B3 admin automatic-New guidance missing")
    for marker in (
        "/* LaifuDreams B3 merchandising */",
        ".new-badge",
        ".related-products .product-grid",
    ):
        if marker not in store_css:
            fail(f"B3 merchandising CSS marker missing: {marker}")
    say("B3 storefront merchandising source contract: PASSED")

    # B4 storefront discovery: bounded search, server-side sorting, query-preserving
    # filters/pagination, useful empty state, and noindex on derived shop variants.
    shop_text = (tdir / "shop.html").read_text(encoding="utf-8")
    base_text = (tdir / "base.html").read_text(encoding="utf-8")
    for marker in (
        '# LaifuDreams B4: catalog search + sorting.',
        'search_query = re.sub(r"\\s+", " ", request.args.get("q", "").strip())[:100]',
        '"newest": "p.created_at DESC, p.id DESC"',
        '"az": "p.title COLLATE NOCASE ASC, p.id ASC"',
        'for term in search_query.split()[:8]:',
        'ESCAPE',
        'filtered_variant = any(key in request.args for key in ("category", "q", "sort"))',
    ):
        if marker not in app_text:
            fail(f"B4 app search/discovery marker missing: {marker}")
    for marker in (
        'class="catalog-tools"',
        'type="search" name="q"',
        'name="sort"',
        'Featured &amp; newest',
        'Newest',
        'A–Z',
        'No matching dreams yet.',
        'q=search_query or None',
        "sort=sort_key if sort_key != 'featured' else None",
    ):
        if marker not in shop_text:
            fail(f"B4 shop template marker missing: {marker}")
    for marker in (
        '/* LaifuDreams B4 catalog search + discovery */',
        '.catalog-tools',
        '.catalog-search-row',
        '.catalog-summary',
        '.catalog-empty',
    ):
        if marker not in store_css:
            fail(f"B4 discovery CSS marker missing: {marker}")
    if not re.search(r"filename='css/store[.]css',v='[^']+'", base_text):
        fail("B4/B5 stylesheet cache-bust marker missing")
    say("B4 catalog search + sorting source contract: PASSED")

    # B5 admin product workflow: bounded admin search/filtering, readiness
    # guidance, protected previews, and explicit incomplete-publish override.
    for marker in (
        "# LaifuDreams B5: admin product workflow.",
        "ADMIN_PRODUCT_SEARCH_MAX = 100",
        "def _product_readiness_issues",
        "def _product_payhip_label",
        'request.args.get("readiness", "all")',
        '@app.route("/admin/product/<int:product_id>/preview")',
        'form.get("confirm_incomplete_publish")',
    ):
        if marker not in app_text:
            fail(f"B5 app workflow marker missing: {marker}")
    for marker in (
        'class="admin-product-summary"',
        'class="admin-catalog-tools"',
        'name="status"',
        'name="readiness"',
        'Needs attention',
        "admin_product_preview",
    ):
        if marker not in admin_text:
            fail(f"B5 admin catalog marker missing: {marker}")
    for marker in (
        "New products start as a draft",
        'name="confirm_incomplete_publish"',
        "Preview listing",
        "shop.laifudreams.com",
    ):
        if marker not in admin_product_text:
            fail(f"B5 product-form marker missing: {marker}")
    if 'class="admin-preview-banner"' not in product_text:
        fail("B5 admin preview banner missing")
    for marker in (
        "/* LaifuDreams B5 admin product workflow */",
        ".admin-catalog-tools",
        ".admin-product-summary",
        ".product-readiness-panel",
        ".admin-preview-banner",
    ):
        if marker not in store_css:
            fail(f"B5 admin workflow CSS marker missing: {marker}")
    say("B5 admin product workflow source contract: PASSED")

    # A1.1: guided standard wallpaper-pack setup creates drafts only, centralizes
    # the five-size contract, and can attach the new draft to existing bundles.
    for marker in (
        "# LaifuDreams A1.1: wallpaper pack setup assistant.",
        "STANDARD_WALLPAPER_PACK_FORMATS = \"JPG / PNG\"",
        "STANDARD_WALLPAPER_PACK_INCLUDES = (",
        "def _wallpaper_assistant_title",
        "def _wallpaper_assistant_description",
        '@app.route("/admin/product-assistant", methods=["GET", "POST"])',
        "Draft created with standard wallpaper pack details.",
        "VALUES(?,?,?,?,?,?,?,?,?,0,0,?,?)",
    ):
        if marker not in app_text:
            fail(f"A1.1 app assistant marker missing: {marker}")
    for marker in (
        "Wallpaper Pack Setup Assistant",
        "A1.1 Product Setup Assistant",
        'name="subject"',
        'name="standard_pack_confirm"',
        'name="bundle_id"',
        "All assistant-created products stay drafts",
        "Create wallpaper draft",
    ):
        if marker not in admin_product_text:
            fail(f"A1.1 assistant template marker missing: {marker}")
    if "admin_product_assistant" not in admin_text or "Pack Assistant" not in admin_text:
        fail("A1.1 admin navigation entry missing")
    say("A1.1 Product Setup Assistant source contract: PASSED")

    # A1.2: private asset preparation must stay admin-only, generate exact standard
    # dimensions, preserve a separate review step, and never publish/update Payhip.
    for marker in (
        "# LaifuDreams A1.2: private wallpaper asset builder.",
        "WALLPAPER_DEVICE_TARGETS = (",
        "WALLPAPER_SEAMLESS_TARGET =",
        "def _wallpaper_build_assets",
        '@app.route("/admin/wallpaper-builder", methods=["GET", "POST"])',
        '@app.route("/admin/wallpaper-builder/build/<token>/preview/<filename>")',
        '@app.route("/admin/wallpaper-builder/build/<token>/download")',
        "A1.2 does not update Payhip or replace any customer download automatically.",
    ):
        if marker not in app_text:
            fail(f"A1.2 asset-builder app marker missing: {marker}")
    for marker in (
        "Wallpaper Asset Builder",
        "A1.2 Wallpaper Asset Automation",
        'name="artwork_master"',
        'name="seamless_master"',
        'name="crop_focus"',
        "Prepare wallpaper files for review",
        "Download {{'customer ZIP' if asset_build['complete'] else 'draft ZIP'}}",
    ):
        if marker not in admin_product_text:
            fail(f"A1.2 asset-builder template marker missing: {marker}")
    if "admin_wallpaper_builder" not in admin_text or "Asset Builder" not in admin_text:
        fail("A1.2 admin navigation entry missing")
    say("A1.2 Wallpaper Asset Builder source contract: PASSED")

    # A1.3: a dedicated quality page must evaluate real media/catalog/build state,
    # remain admin-only, and publish only after blocker-free explicit review.
    for marker in (
        "# LaifuDreams A1.3: product quality and publish gate.",
        "def _product_quality_report",
        "def _quality_latest_complete_wallpaper_build",
        "def _require_publish_quality",
        '@app.route("/admin/product/<int:product_id>/quality", methods=["GET", "POST"])',
        "Product published after A1.3 Quality Gate review.",
    ):
        if marker not in app_text:
            fail(f"A1.3 quality-gate app marker missing: {marker}")
    for marker in (
        "Product Quality &amp; Publish Gate",
        "Generated SEO preview",
        'name="confirm_customer_files"',
        "The dedicated A1.3 gate has no “publish anyway” shortcut.",
        "Run A1.3 Quality Gate",
    ):
        if marker not in admin_product_text:
            fail(f"A1.3 quality-gate template marker missing: {marker}")
    if "admin_product_quality" not in admin_text or ">Quality<" not in admin_text:
        fail("A1.3 admin product quality link missing")
    say("A1.3 Product Quality & Publish Gate source contract: PASSED")

    text = (app_root / "app.py").read_text(encoding="utf-8")
    tree = ast.parse(text)
    top_init = []
    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            f = node.value.func
            if isinstance(f, ast.Name) and f.id == "init_db":
                top_init.append(node.lineno)
    if top_init:
        fail(f"Top-level init_db() call returned at line(s) {top_init}")
    if "_require_current_schema()" not in text:
        fail("Schema readiness call is missing from app.py")
    say("Startup schema gate/static migration shape: PASSED")


def readiness_checks(app_root: Path) -> None:
    say("=== READINESS CHECKS ===")
    db = app_root / "data" / "laifudreams.db"
    products = app_root / "static" / "products"
    required = {
        "database exists": db.is_file(),
        "database readable": os.access(db, os.R_OK),
        "data directory writable": os.access(app_root / "data", os.W_OK),
        "products directory exists": products.is_dir(),
        "products directory writable": os.access(products, os.W_OK),
        "templates directory exists": (app_root / "templates").is_dir(),
    }
    bad = [name for name, ok in required.items() if not ok]
    if bad:
        fail("Readiness failed: " + ", ".join(bad))
    if db_integrity(db) != "ok":
        fail("Live DB integrity_check failed")
    if schema_rows(db) != EXPECTED_SCHEMA:
        fail(f"Live schema history mismatch: {schema_rows(db)!r}")
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
    try:
        required_analytics = {"analytics_events", "analytics_daily", "analytics_product_daily", "analytics_referrer_daily"}
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        indexes = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        if not required_analytics.issubset(tables):
            fail("A1 analytics tables are incomplete")
        if "contact_requests" not in tables:
            fail("U1 contact_requests table is missing")
        category_cols = {r[1].lower() for r in con.execute("PRAGMA table_info(categories)")}
        if "visible" not in category_cols:
            fail("U3 categories.visible column is missing")
        if "idx_categories_visibility_order" not in indexes:
            fail("U3 category visibility/order index is missing")
        if con.execute("SELECT 1 FROM categories WHERE visible NOT IN (0,1) LIMIT 1").fetchone():
            fail("U3 category visibility data is invalid")
        if "product_slug_history" not in tables:
            fail("U2 product_slug_history table is missing")
        slug_history_cols = {
            r[1].lower() for r in con.execute("PRAGMA table_info(product_slug_history)")
        }
        if not {"old_slug", "product_id", "created_at"}.issubset(slug_history_cols):
            fail("U2 product_slug_history schema is incomplete")
        if con.execute(
            "SELECT 1 FROM product_slug_history h JOIN products p ON p.slug=h.old_slug LIMIT 1"
        ).fetchone():
            fail("U2 historical slug overlaps a current product slug")
        contact_cols = {r[1].lower() for r in con.execute("PRAGMA table_info(contact_requests)")}
        if {"ip", "ip_address", "remote_addr", "user_agent"} & contact_cols:
            fail("U1 contact schema stores a forbidden raw client identifier")
        if not {"client_key", "request_type", "is_read", "created_at"}.issubset(contact_cols):
            fail("U1 contact schema is incomplete")
        cols = {r[1].lower() for r in con.execute("PRAGMA table_info(analytics_events)")}
        forbidden = {"ip", "ip_address", "remote_addr", "user_agent", "raw_referrer"}
        if cols & forbidden:
            fail(f"A1 privacy schema contains forbidden raw identifier columns: {sorted(cols & forbidden)}")
        if "visitor_day_key" not in cols or "referrer_host" not in cols:
            fail("A1 privacy schema is missing visitor_day_key/referrer_host")
        for table in ("analytics_daily", "analytics_product_daily"):
            rollup_cols = {
                r[1].lower() for r in con.execute(f"PRAGMA table_info({table})")
            }
            if "payhip_clicks" not in rollup_cols:
                fail(f"A3 click rollup is missing {table}.payhip_clicks")
        app_text = (app_root / "app.py").read_text(encoding="utf-8")
        for required in ("ANALYTICS_RECORDING_ENABLED = True", "ANALYTICS_RAW_RETENTION_DAYS = 14", "ANALYTICS_REFERRER_RETENTION_DAYS = 90", "ANALYTICS_RESPECT_DNT = True", "ANALYTICS_RESPECT_GPC = True"):
            if required not in app_text:
                fail(f"A1 policy marker missing: {required}")
        maintenance = app_root / "scripts" / "analytics_maintenance.py"
        if not maintenance.is_file():
            fail("A5 analytics maintenance script is missing")
        maintenance_text = maintenance.read_text(encoding="utf-8")
        for marker in (
            "RAW_RETENTION_DAYS = 14",
            "REFERRER_RETENTION_DAYS = 90",
            "LOCK_RETRIES = 5",
            "MINIMUM_ANALYTICS_SCHEMA_VERSION = 5",
            "def verify_rollups",
            "def append_log",
        ):
            if marker not in maintenance_text:
                fail(f"A5 maintenance marker missing: {marker}")
        say("A1/A2 analytics privacy foundation: PASSED (recording enabled only for qualified public views; DNT/GPC policy present)")
        say("A5 analytics maintenance policy: PASSED (14/90-day retention; lock retries; structured log)")
        if con.execute("SELECT 1").fetchone()[0] != 1:
            fail("Live DB SELECT 1 readiness failed")
    finally:
        con.close()
    say("Filesystem + SQLite readiness: PASSED")
    say("Schema version/history: PASSED (v11)")


def http_get(base_url: str, path: str):
    base = urllib.parse.urlsplit(base_url)
    if base.scheme not in {"http", "https"} or not base.hostname:
        fail(f"Unsupported live URL: {base_url}")
    port = base.port or (443 if base.scheme == "https" else 80)
    cls = http.client.HTTPSConnection if base.scheme == "https" else http.client.HTTPConnection
    conn = cls(base.hostname, port, timeout=10)
    try:
        prefix = base.path.rstrip("/")
        target = prefix + (path if path.startswith("/") else "/" + path)
        conn.request("GET", target)
        resp = conn.getresponse()
        body = resp.read()
        headers = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, headers, body
    finally:
        conn.close()


def live_smoke(app_root: Path, live_url: str) -> None:
    say("=== LIVE NON-MUTATING HTTP SMOKE ===")
    for path in PUBLIC_PATHS:
        status, _, _ = http_get(live_url, path)
        if status != 200:
            fail(f"Live GET {path}: got {status}, expected 200")
    say(f"Public routes: PASSED ({len(PUBLIC_PATHS)} routes)")
    live_metadata = []
    for path in S6_INFORMATIONAL_PATHS:
        status, _, body = http_get(live_url, path)
        if status != 200:
            fail(f"S6 live route failed: {path}")
        live_metadata.append(validate_s6_metadata(body.decode("utf-8"), path))
    if len({p[0] for p in live_metadata}) != 6 or len({p[1] for p in live_metadata}) != 6:
        fail("S6 live metadata is not unique")
    say("S6 live informational metadata/canonical/OG/Twitter checks: PASSED")

    for path in ("/admin", "/admin/categories", "/admin/bundles", "/admin/analytics", "/admin/sales", "/admin/seo", "/admin/requests", "/admin/product/new"):
        status, headers, _ = http_get(live_url, path)
        if status != 302:
            fail(f"Unauthorized {path}: got {status}, expected 302")
        location = headers.get("location", "")
        if not location.startswith("/admin/login?next="):
            fail(f"Unauthorized {path}: unsafe/unexpected Location {location!r}")
    say("Admin authorization redirects: PASSED")

    status, headers, _ = http_get(live_url, "/")
    for name, expected in EXPECTED_HEADERS.items():
        actual = headers.get(name)
        if actual is None or expected.lower() not in actual.lower():
            fail(f"Home security header {name}: {actual!r} != {expected!r}")
    rid = headers.get("x-request-id", "")
    if not re.fullmatch(r"[0-9a-f]{24}", rid):
        fail(f"X-Request-ID format invalid: {rid!r}")
    csp = headers.get("content-security-policy", "")
    for directive in EXPECTED_CSP_DIRECTIVES:
        if directive.lower() not in csp.lower():
            fail(f"Home CSP missing directive {directive!r}: {csp!r}")
    if "'unsafe-inline'" in csp.lower() or "'unsafe-eval'" in csp.lower():
        fail(f"Home CSP contains unsafe script/style exception: {csp!r}")

    status, admin_headers, _ = http_get(live_url, "/admin/login")
    cache = admin_headers.get("cache-control", "")
    if "no-store" not in cache.lower():
        fail(f"Admin Cache-Control lacks no-store: {cache!r}")
    say("Security headers + request IDs + admin no-store: PASSED")

    _, _, health_body = http_get(live_url, "/health")
    try:
        health = json.loads(health_body.decode("utf-8"))
    except Exception as exc:
        fail(f"Health JSON parse failed: {exc}")
    if health.get("ok") is not True or health.get("service") != "LaifuDreams":
        fail(f"Health payload unexpected: {health!r}")
    say("Health endpoint: PASSED")

    status, sitemap_headers, sitemap_body = http_get(live_url, "/sitemap.xml")
    if status != 200:
        fail(f"S3 live sitemap returned {status}")
    if "application/xml" not in sitemap_headers.get("content-type", "").lower():
        fail(f"S3 sitemap Content-Type unexpected: {sitemap_headers.get('content-type')!r}")
    db = app_root / "data" / "laifudreams.db"
    sitemap_count = validate_s3_sitemap(sitemap_body, db)
    say(f"Sitemap XML + S3 coverage/canonical/lastmod semantics: PASSED ({sitemap_count} URL entries)")

    def s4_head(path):
        status, _, body = http_get(live_url, path)
        if status != 200:
            fail(f"S4 live route {path} returned {status}")
        p = S1HeadParser(); p.feed(body.decode("utf-8"))
        robots = next((m.get("content", "") for m in p.metas if m.get("name", "").lower() == "robots"), "")
        canonical = next((x.get("href") for x in p.links if "canonical" in x.get("rel", "").split()), None)
        return robots.lower().replace(" ", ""), canonical
    robots, canonical = s4_head("/shop")
    if robots != "index,follow" or canonical != S3_BASE_URL + "/shop":
        fail(f"S4 clean /shop indexing state incorrect: robots={robots!r} canonical={canonical!r}")
    robots, canonical = s4_head("/shop?category=__s4_filter_probe__")
    if robots != "noindex,follow" or canonical != S3_BASE_URL + "/shop":
        fail(f"S4 filtered /shop indexing state incorrect: robots={robots!r} canonical={canonical!r}")
    for variant in ("/shop?q=__b4_probe__", "/shop?sort=az"):
        robots, canonical = s4_head(variant)
        if robots != "noindex,follow" or canonical != S3_BASE_URL + "/shop":
            fail(f"B4 derived shop variant indexing state incorrect for {variant}: robots={robots!r} canonical={canonical!r}")
    robots, canonical = s4_head("/shop?page=2")
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as con:
        published_count = con.execute("SELECT COUNT(*) FROM products WHERE published=1").fetchone()[0]
    pagination_path = "/shop?page=2" if published_count > 12 else "/shop"
    if robots != "index,follow" or canonical != S3_BASE_URL + pagination_path:
        fail(f"B4 pagination indexing state incorrect: robots={robots!r} canonical={canonical!r}")
    say("S4/B4 live clean-shop vs derived-shop indexing controls: PASSED")

    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
    try:
        cat = con.execute("SELECT slug FROM categories ORDER BY sort_order,name LIMIT 1").fetchone()
        prod = con.execute("SELECT slug FROM products WHERE published=1 ORDER BY id LIMIT 1").fetchone()
    finally:
        con.close()
    if cat:
        status, _, _ = http_get(live_url, f"/category/{urllib.parse.quote(cat[0])}")
        if status != 200:
            fail(f"Live category page returned {status}")
    if prod:
        status, _, _ = http_get(live_url, f"/product/{urllib.parse.quote(prod[0])}")
        if status != 200:
            fail(f"Live product page returned {status}")
    say("Dynamic category/product smoke: PASSED")


def copy_test_root(app_root: Path, dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(app_root / "app.py", dest / "app.py")
    shutil.copytree(app_root / "templates", dest / "templates")
    shutil.copytree(app_root / "static" / "brand", dest / "static" / "brand")
    # Public founder examples are required by the rendered homepage SEO checks.
    shutil.copytree(app_root / "static" / "your-pet-dreams", dest / "static" / "your-pet-dreams")
    (dest / "scripts").mkdir(parents=True, exist_ok=True)
    shutil.copy2(
        app_root / "scripts" / "analytics_maintenance.py",
        dest / "scripts" / "analytics_maintenance.py",
    )
    (dest / "static" / "products").mkdir(parents=True, exist_ok=True)
    (dest / "data").mkdir(parents=True, exist_ok=True)
    sqlite_backup(app_root / "data" / "laifudreams.db", dest / "data" / "laifudreams.db")
    return dest


def import_app(root: Path, module_tag: str):
    os.environ["LAIFUDREAMS_SECRET_KEY"] = "i5-isolated-secret-key-not-production"
    os.environ["LAIFUDREAMS_SECURE_COOKIES"] = "0"
    os.environ["LAIFUDREAMS_PAYHIP_STORE_URL"] = "https://payhip.com/LaifuDreams"
    os.environ["LAIFUDREAMS_PAYHIP_ALLOWED_HOSTS"] = "payhip.com,www.payhip.com,shop.laifudreams.com"
    path = root / "app.py"
    name = f"laifudreams_i5_{module_tag}_{uuid.uuid4().hex}"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        fail("Could not create isolated app import spec")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    # Flask can otherwise retain template-resolution context from the synthetic
    # import module name. Bind Jinja explicitly to the copied app root so error
    # handlers and every route render the isolated templates, never the live tree.
    template_root = root / "templates"
    module.app.jinja_loader = FileSystemLoader(str(template_root))
    try:
        module.app.jinja_env.get_template("error.html")
        module.app.jinja_env.get_template("admin_login.html")
    except Exception as exc:
        fail(f"Isolated Flask template loader binding failed: {exc}")
    return module


def get_csrf(client, path="/admin/login") -> str:
    response = client.get(path)
    if response.status_code != 200:
        fail(f"Could not obtain CSRF session from {path}: {response.status_code}")
    with client.session_transaction() as sess:
        token = sess.get("csrf_token")
    if not token:
        fail("CSRF token missing from isolated test session")
    return str(token)


def isolated_suite(app_root: Path) -> None:
    say("=== ISOLATED MUTATING SECURITY/ROUTE SUITE ===")
    with tempfile.TemporaryDirectory(prefix="laifudreams-i5-") as td:
        root = copy_test_root(app_root, Path(td) / "app")
        db = root / "data" / "laifudreams.db"
        password = "I5-Temporary-Admin-Password-Only"
        (root / "data" / "admin_password_hash.txt").write_text(
            generate_password_hash(password) + "\n", encoding="utf-8"
        )

        before_import_hash = sha256(db)
        mod = import_app(root, "normal")
        after_import_hash = sha256(db)
        if before_import_hash != after_import_hash:
            fail("Normal web-app import mutated isolated DB bytes")
        say("Normal web import DB mutation: NONE")

        if getattr(mod, "ADMIN_LOGIN_MAX_FAILURES", None) != 5:
            fail("Login throttle max is not 5")
        if getattr(mod, "ADMIN_LOGIN_WINDOW_SECONDS", None) != 900:
            fail(
                f"Login throttle window is {getattr(mod, 'ADMIN_LOGIN_WINDOW_SECONDS', None)!r}, expected 900"
            )
        say("Login throttle configuration: PASSED (5 failures / 900 seconds)")

        if mod._safe_next("/admin/product/new") != "/admin/product/new":
            fail("Safe local next path was rejected")
        for unsafe_next in (
            "https://evil.example/path",
            "//evil.example/path",
            "javascript:alert(1)",
            "not-a-path",
        ):
            if mod._safe_next(unsafe_next) != "/admin":
                fail(f"Unsafe next value was accepted: {unsafe_next!r}")
        say("Safe-next helper: PASSED")

        expected_routes = {
            "/": {"GET"},
            "/shop": {"GET"},
            "/category/<slug>": {"GET"},
            "/product/<slug>": {"GET"},
            "/go/payhip/store": {"GET"},
            "/go/payhip/product/<int:product_id>": {"GET"},
            "/contact": {"GET", "POST"},
            "/admin/login": {"GET", "POST"},
            "/admin/logout": {"POST"},
            "/admin": {"GET"},
            "/admin/analytics": {"GET"},
            "/admin/seo": {"GET"},
            "/admin/sales": {"GET"},
            "/api/payhip/webhook": {"POST"},
            "/admin/requests": {"GET"},
            "/admin/requests/<int:request_id>/<action>": {"POST"},
            "/admin/product/new": {"GET", "POST"},
            "/admin/product/<int:product_id>/edit": {"GET", "POST"},
            "/admin/product/<int:product_id>/preview": {"GET"},
            "/admin/product/<int:product_id>/unpublish": {"POST"},
            "/admin/product/<int:product_id>/delete": {"GET", "POST"},
            "/health": {"GET"},
            "/sitemap.xml": {"GET"},
        }
        rules = {r.rule: set(r.methods or ()) for r in mod.app.url_map.iter_rules()}
        for route, methods in expected_routes.items():
            if route not in rules or not methods.issubset(rules[route]):
                fail(f"Route/method drift: {route} expected {methods}, got {rules.get(route)}")
        say("Route/method map: PASSED")

        client = mod.app.test_client()
        for protected_path in ("/admin", "/admin/analytics", "/admin/sales", "/admin/seo", "/admin/requests", "/admin/product/1/preview"):
            r = client.get(protected_path, follow_redirects=False)
            expected_location = f"/admin/login?next={protected_path}"
            if r.status_code != 302 or expected_location not in r.headers.get("Location", ""):
                fail(f"Isolated unauthorized redirect failed: {protected_path}")
        say("Route authorization: PASSED")

        csp_resp = client.get("/")
        csp = csp_resp.headers.get("Content-Security-Policy", "")
        for directive in EXPECTED_CSP_DIRECTIVES:
            if directive.lower() not in csp.lower():
                fail(f"Isolated CSP missing directive {directive!r}: {csp!r}")
        if "'unsafe-inline'" in csp.lower() or "'unsafe-eval'" in csp.lower():
            fail(f"Isolated CSP contains unsafe exception: {csp!r}")
        say("Strict CSP response policy: PASSED")

        r = client.post("/admin/login", data={"password": "wrong"})
        if r.status_code != 400:
            fail(f"Missing-CSRF login returned {r.status_code}, expected 400")
        say("CSRF rejection: PASSED")

        con = sqlite3.connect(db)
        try:
            con.execute("DELETE FROM admin_login_failures")
            con.commit()
        finally:
            con.close()

        throttle_client = mod.app.test_client()
        token = get_csrf(throttle_client)
        statuses = []
        for _ in range(5):
            resp = throttle_client.post(
                "/admin/login",
                data={"password": "definitely-wrong", "csrf_token": token},
                follow_redirects=False,
            )
            statuses.append(resp.status_code)
        if statuses != [200, 200, 200, 200, 429]:
            fail(f"Throttle status sequence unexpected: {statuses}")
        con = sqlite3.connect(db)
        try:
            rows = con.execute(
                "SELECT client_key FROM admin_login_failures ORDER BY created_at"
            ).fetchall()
        finally:
            con.close()
        if len(rows) != 5:
            fail(f"Throttle recorded {len(rows)} rows, expected 5")
        if any(not re.fullmatch(r"[0-9a-f]{64}", str(row[0])) for row in rows):
            fail("Throttle durable client identifier is not SHA/HMAC-shaped")
        if any(str(row[0]) in {"127.0.0.1", "::1"} for row in rows):
            fail("Throttle stored a raw client address")
        say("Login throttle + hashed client storage: PASSED")

        con = sqlite3.connect(db)
        try:
            con.execute("DELETE FROM admin_login_failures")
            con.commit()
        finally:
            con.close()


        if getattr(mod, "CONTACT_RATE_LIMIT_MAX_SUBMISSIONS", None) != 5:
            fail("U1 contact rate limit max is not 5")
        if getattr(mod, "CONTACT_RATE_LIMIT_WINDOW_SECONDS", None) != 3600:
            fail("U1 contact rate limit window is not one hour")
        if getattr(mod, "CONTACT_FORM_MIN_SECONDS", None) != 2:
            fail("U1 minimum fill time is not 2 seconds")

        contact_client = mod.app.test_client()
        contact_csrf = get_csrf(contact_client, "/contact")
        guard = mod._contact_form_guard(int(time.time()) - 3)
        # This database is a disposable copy and can already contain real inbox
        # rows. Verify rejected submissions leave those rows exactly unchanged.
        with sqlite3.connect(db) as contact_baseline_db:
            contact_before_rejections = contact_baseline_db.execute(
                "SELECT * FROM contact_requests ORDER BY id"
            ).fetchall()
        missing_csrf = contact_client.post(
            "/contact",
            data={
                "form_guard": guard, "request_type": "support", "subject": "Test",
                "message": "Missing CSRF should fail.",
            },
        )
        if missing_csrf.status_code != 400:
            fail(f"U1 missing-CSRF contact returned {missing_csrf.status_code}, expected 400")

        honeypot = contact_client.post(
            "/contact",
            data={
                "csrf_token": contact_csrf, "form_guard": guard, "website": "spam.example",
                "request_type": "support", "subject": "Spam", "message": "Do not store me",
            },
            follow_redirects=False,
        )
        if honeypot.status_code != 302:
            fail(f"U1 honeypot did not fail closed/quietly: {honeypot.status_code}")
        con = sqlite3.connect(db)
        try:
            contact_after_rejections = con.execute(
                "SELECT * FROM contact_requests ORDER BY id"
            ).fetchall()
            if contact_after_rejections != contact_before_rejections:
                fail("U1 rejected contact submission changed the inbox")
        finally:
            con.close()

        too_fast = contact_client.post(
            "/contact",
            data={
                "csrf_token": contact_csrf,
                "form_guard": mod._contact_form_guard(int(time.time())),
                "request_type": "support", "subject": "Fast", "message": "Too fast",
            },
        )
        if too_fast.status_code != 400:
            fail(f"U1 minimum-fill-time gate returned {too_fast.status_code}, expected 400")

        valid_guard = mod._contact_form_guard(int(time.time()) - 3)
        valid = contact_client.post(
            "/contact",
            data={
                "csrf_token": contact_csrf, "form_guard": valid_guard,
                "request_type": "support", "name": "Test User", "email": "TEST@example.com",
                "subject": "Download help", "message": "Please help with a download.",
            },
            headers={"CF-Connecting-IP": "203.0.113.201"},
            follow_redirects=False,
        )
        if valid.status_code != 302 or valid.headers.get("Location") != "/contact":
            fail(f"U1 valid contact submission failed: {valid.status_code} {valid.headers.get('Location')!r}")
        con = sqlite3.connect(db)
        try:
            row = con.execute(
                "SELECT request_type,name,email,subject,message,client_key,is_read FROM contact_requests ORDER BY id DESC LIMIT 1"
            ).fetchone()
        finally:
            con.close()
        if not row or tuple(row[:5]) != (
            "support", "Test User", "test@example.com", "Download help", "Please help with a download."
        ):
            fail(f"U1 stored contact data is wrong: {row!r}")
        if not re.fullmatch(r"[0-9a-f]{64}", str(row[5])) or str(row[5]) == "203.0.113.201":
            fail("U1 stored client key is not a one-way HMAC-shaped identifier")
        if int(row[6]) != 0:
            fail("U1 new request did not start unread")

        wallpaper = contact_client.post(
            "/contact",
            data={
                "csrf_token": contact_csrf,
                "form_guard": mod._contact_form_guard(int(time.time()) - 3),
                "request_type": "wallpaper", "subject": "Breed request",
                "breed_theme": "English Mastiff", "message": "Please make this breed.",
            },
            headers={"CF-Connecting-IP": "203.0.113.202"},
            follow_redirects=False,
        )
        if wallpaper.status_code != 302:
            fail(f"U1 wallpaper request submission failed: {wallpaper.status_code}")

        limiter = mod.app.test_client()
        limiter_csrf = get_csrf(limiter, "/contact")
        limit_headers = {"CF-Connecting-IP": "203.0.113.250"}
        limit_statuses = []
        for i in range(6):
            resp = limiter.post(
                "/contact",
                data={
                    "csrf_token": limiter_csrf,
                    "form_guard": mod._contact_form_guard(int(time.time()) - 3),
                    "request_type": "support", "email": "rate-test@example.com", "subject": f"Rate {i}", "message": "Rate-limit test",
                },
                headers=limit_headers,
                follow_redirects=False,
            )
            limit_statuses.append(resp.status_code)
        if limit_statuses != [302, 302, 302, 302, 302, 429]:
            fail(f"U1 contact rate-limit sequence unexpected: {limit_statuses}")
        say("U1 contact CSRF + honeypot + fill-time + hashed rate limit + storage: PASSED")

        unsafe_client = mod.app.test_client()
        token = get_csrf(unsafe_client)
        resp = unsafe_client.post(
            "/admin/login?next=https://evil.example/path",
            data={"password": password, "csrf_token": token},
            follow_redirects=False,
        )
        if resp.status_code != 302 or resp.headers.get("Location") != "/admin":
            fail(f"Unsafe next redirect was not neutralized: {resp.status_code} {resp.headers.get('Location')!r}")

        purpose_labels = (
            "analytics-visitor", "payhip-outbound", "admin-login-client",
            "contact-client", "contact-form", "payhip-import", "payhip-import-cover",
        )
        purpose_keys = [mod._purpose_secret(label) for label in purpose_labels]
        if len(set(purpose_keys)) != len(purpose_keys) or any(len(x) != 64 for x in purpose_keys):
            fail("R1.5 purpose-specific key derivation is not isolated/stable")

        old_public_base = os.environ.get("LAIFUDREAMS_PUBLIC_BASE_URL")
        try:
            os.environ["LAIFUDREAMS_PUBLIC_BASE_URL"] = "https://r15-public.example"
            r15_public = mod.app.test_client().get(
                "/", headers={"DNT": "1", "Sec-GPC": "1", "User-Agent": "R1.5-PublicURL-Test/1.0"}
            )
            r15_body = r15_public.get_data(as_text=True)
            if r15_public.status_code != 200:
                fail(f"R1.5 alternate public-base render failed: {r15_public.status_code}")
            for token in (
                'https://r15-public.example/#website',
                'https://r15-public.example/#organization',
                'https://r15-public.example/static/brand/laifudreams-social-preview.png',
            ):
                if token not in r15_body:
                    fail(f"R1.5 JSON-LD/social URL did not follow public_url(): {token}")
            if 'https://laifudreams.com/#organization' in r15_body:
                fail("R1.5 alternate public-base render leaked the hardcoded Organization URL")
        finally:
            if old_public_base is None:
                os.environ.pop("LAIFUDREAMS_PUBLIC_BASE_URL", None)
            else:
                os.environ["LAIFUDREAMS_PUBLIC_BASE_URL"] = old_public_base

        safe_client = mod.app.test_client()
        token = get_csrf(safe_client)
        resp = safe_client.post(
            "/admin/login?next=/admin/product/new",
            data={"password": password, "csrf_token": token},
            follow_redirects=False,
        )
        if resp.status_code != 302 or resp.headers.get("Location") != "/admin/product/new":
            fail(f"Safe next redirect failed: {resp.status_code} {resp.headers.get('Location')!r}")
        admin_resp = safe_client.get("/admin")
        if admin_resp.status_code != 200:
            fail(f"Authenticated admin render returned {admin_resp.status_code}")
        new_resp = safe_client.get("/admin/product/new")
        if new_resp.status_code != 200:
            fail(f"Admin product form render returned {new_resp.status_code}")
        analytics_resp = safe_client.get("/admin/analytics?range=30")
        analytics_body = analytics_resp.get_data(as_text=True)
        if analytics_resp.status_code != 200:
            fail(f"Authenticated analytics render returned {analytics_resp.status_code}")
        for marker in (
            "Human page views",
            "Payhip click-through rate",
            "Top products",
            "External referrers",
            "Detected bot activity",
            "Data coverage",
        ):
            if marker not in analytics_body:
                fail(f"Analytics dashboard marker missing: {marker!r}")
        if "noindex,nofollow" not in analytics_body:
            fail("Analytics dashboard is missing noindex,nofollow")
        for range_key in ("today", "7", "30", "90", "all", "invalid"):
            ranged = safe_client.get(f"/admin/analytics?range={range_key}")
            if ranged.status_code != 200:
                fail(f"Analytics range {range_key!r} returned {ranged.status_code}")

        inbox = safe_client.get("/admin/requests?status=all")
        inbox_body = inbox.get_data(as_text=True)
        if inbox.status_code != 200 or "Contact & Requests" not in inbox_body:
            fail("U1 authenticated admin inbox did not render")
        if "noindex,nofollow" not in inbox_body:
            fail("U1 admin inbox is missing noindex,nofollow")
        con = sqlite3.connect(db)
        try:
            req = con.execute("SELECT id FROM contact_requests ORDER BY id LIMIT 1").fetchone()
        finally:
            con.close()
        if not req:
            fail("U1 admin action test found no contact request")
        with safe_client.session_transaction() as sess:
            action_token = str(sess.get("csrf_token") or "")
        mark_read = safe_client.post(
            f"/admin/requests/{req[0]}/read",
            data={"csrf_token": action_token, "next": "/admin/requests?status=all"},
            follow_redirects=False,
        )
        if mark_read.status_code != 302:
            fail("U1 mark-read action failed")
        con = sqlite3.connect(db)
        try:
            state = con.execute("SELECT is_read,read_at FROM contact_requests WHERE id=?", (req[0],)).fetchone()
        finally:
            con.close()
        if not state or int(state[0]) != 1 or not state[1]:
            fail("U1 mark-read action did not persist")
        mark_unread = safe_client.post(
            f"/admin/requests/{req[0]}/unread",
            data={"csrf_token": action_token},
            follow_redirects=False,
        )
        if mark_unread.status_code != 302:
            fail("U1 mark-unread action failed")
        say("U1 protected admin inbox + read/unread actions: PASSED")

        # U2: title-driven slug changes must preserve every prior public URL as a
        # one-hop permanent redirect, while historical slugs remain reserved.
        con = sqlite3.connect(db)
        try:
            now = "2026-09-27T21:00:00+00:00"
            cur = con.execute(
                """
                INSERT INTO products(
                    slug,title,description,category_id,price_cents,preview_filename,
                    payhip_url,formats,includes_text,featured,published,created_at,updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    "u2-slug-history-original", "U2 Slug History Original", "U2 redirect test",
                    None, 499, "", "", "PNG", "One wallpaper", 0, 1, now, now,
                ),
            )
            u2_product_id = int(cur.lastrowid)
            con.commit()
        finally:
            con.close()

        if safe_client.get("/product/u2-slug-history-original").status_code != 200:
            fail("U2 baseline product URL did not render before rename")
        with safe_client.session_transaction() as sess:
            u2_csrf = str(sess.get("csrf_token") or "")
        first_edit = safe_client.post(
            f"/admin/product/{u2_product_id}/edit",
            data={
                "csrf_token": u2_csrf,
                "title": "U2 Slug History Renamed",
                "price": "4.99",
                "description": "U2 redirect test",
                "category_id": "",
                "formats": "PNG",
                "includes_text": "One wallpaper",
                "payhip_url": "",
                "published": "on",
            },
            follow_redirects=False,
        )
        if first_edit.status_code != 302:
            fail(f"U2 first title/slug edit failed: {first_edit.status_code}")
        con = sqlite3.connect(db)
        try:
            current_slug = con.execute(
                "SELECT slug FROM products WHERE id=?", (u2_product_id,)
            ).fetchone()[0]
            first_history = con.execute(
                "SELECT product_id FROM product_slug_history WHERE old_slug=?",
                ("u2-slug-history-original",),
            ).fetchone()
        finally:
            con.close()
        if current_slug != "u2-slug-history-renamed" or not first_history or int(first_history[0]) != u2_product_id:
            fail("U2 first slug-history record was not persisted correctly")
        old_redirect = safe_client.get("/product/u2-slug-history-original", follow_redirects=False)
        if old_redirect.status_code != 301 or old_redirect.headers.get("Location") != "/product/u2-slug-history-renamed":
            fail(
                "U2 old product URL did not 301 to the current slug: "
                f"{old_redirect.status_code} {old_redirect.headers.get('Location')!r}"
            )

        second_edit = safe_client.post(
            f"/admin/product/{u2_product_id}/edit",
            data={
                "csrf_token": u2_csrf,
                "title": "U2 Slug History Final",
                "price": "4.99",
                "description": "U2 redirect test",
                "category_id": "",
                "formats": "PNG",
                "includes_text": "One wallpaper",
                "payhip_url": "",
                "published": "on",
            },
            follow_redirects=False,
        )
        if second_edit.status_code != 302:
            fail(f"U2 second title/slug edit failed: {second_edit.status_code}")
        for old_slug in ("u2-slug-history-original", "u2-slug-history-renamed"):
            redirected = safe_client.get(f"/product/{old_slug}", follow_redirects=False)
            if redirected.status_code != 301 or redirected.headers.get("Location") != "/product/u2-slug-history-final":
                fail(f"U2 historical slug {old_slug!r} did not redirect directly to the latest slug")
        if safe_client.get("/product/u2-slug-history-final").status_code != 200:
            fail("U2 latest product URL did not render")

        con = sqlite3.connect(db)
        try:
            if con.execute(
                "SELECT COUNT(*) FROM product_slug_history WHERE product_id=?", (u2_product_id,)
            ).fetchone()[0] != 2:
                fail("U2 did not retain both historical product slugs")
            reserved = mod._unique_slug(con, "U2 Slug History Original")
            if reserved != "u2-slug-history-original-2":
                fail(f"U2 historical slug namespace was reused: {reserved!r}")
            con.execute("UPDATE products SET published=0 WHERE id=?", (u2_product_id,))
            con.commit()
        finally:
            con.close()
        if safe_client.get("/product/u2-slug-history-original", follow_redirects=False).status_code != 404:
            fail("U2 historical slug exposed an unpublished product")
        con = sqlite3.connect(db)
        try:
            con.execute("PRAGMA foreign_keys=ON")
            con.execute("DELETE FROM products WHERE id=?", (u2_product_id,))
            con.commit()
            if con.execute(
                "SELECT COUNT(*) FROM product_slug_history WHERE product_id=?", (u2_product_id,)
            ).fetchone()[0] != 0:
                fail("U2 slug history did not cascade-delete with its product")
        finally:
            con.close()
        say("U2 product slug history + one-hop 301 redirects + reserved old slugs: PASSED")

        # U3: admins can create, rename/order/hide categories; renames keep
        # stable slugs and deletion is blocked while products still reference them.
        with safe_client.session_transaction() as sess:
            u3_csrf = str(sess.get("csrf_token") or "")
        create_category = safe_client.post(
            "/admin/categories",
            data={
                "csrf_token": u3_csrf,
                "name": "U3 Cozy Test",
                "description": "Temporary U3 category",
                "sort_order": "321",
                "visible": "on",
            },
            follow_redirects=False,
        )
        if create_category.status_code != 302:
            fail(f"U3 category create failed: {create_category.status_code}")
        con = sqlite3.connect(db)
        try:
            u3_cat = con.execute(
                "SELECT id,slug,name,sort_order,visible FROM categories WHERE name=?",
                ("U3 Cozy Test",),
            ).fetchone()
            if not u3_cat:
                fail("U3 created category was not stored")
            u3_category_id = int(u3_cat[0])
            u3_slug = str(u3_cat[1])
            if u3_slug != "u3-cozy-test" or int(u3_cat[3]) != 321 or int(u3_cat[4]) != 1:
                fail(f"U3 created category values are incorrect: {u3_cat!r}")
            now = "2026-09-27T22:00:00+00:00"
            cur = con.execute(
                """
                INSERT INTO products(
                    slug,title,description,category_id,price_cents,preview_filename,
                    payhip_url,formats,includes_text,featured,published,created_at,updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    "u3-hidden-category-product", "U3 Hidden Category Product", "U3",
                    u3_category_id, 199, "", "", "PNG", "One wallpaper", 0, 1, now, now,
                ),
            )
            u3_product_id = int(cur.lastrowid)
            con.commit()
        finally:
            con.close()
        if safe_client.get(f"/category/{u3_slug}").status_code != 200:
            fail("U3 visible category route did not render")

        update_category = safe_client.post(
            f"/admin/categories?edit={u3_category_id}",
            data={
                "csrf_token": u3_csrf,
                "category_id": str(u3_category_id),
                "name": "U3 Renamed Cozy Test",
                "description": "Hidden temporary U3 category",
                "sort_order": "7",
            },
            follow_redirects=False,
        )
        if update_category.status_code != 302:
            fail(f"U3 category update/hide failed: {update_category.status_code}")
        con = sqlite3.connect(db)
        try:
            updated = con.execute(
                "SELECT slug,name,sort_order,visible FROM categories WHERE id=?",
                (u3_category_id,),
            ).fetchone()
        finally:
            con.close()
        if not updated or tuple(updated) != (u3_slug, "U3 Renamed Cozy Test", 7, 0):
            fail(f"U3 edit did not preserve slug/order/visibility correctly: {updated!r}")
        if safe_client.get(f"/category/{u3_slug}").status_code != 404:
            fail("U3 hidden category remained publicly reachable")
        home_body = safe_client.get("/").get_data(as_text=True)
        shop_body = safe_client.get("/shop").get_data(as_text=True)
        if "U3 Renamed Cozy Test" in home_body or f"/category/{u3_slug}" in shop_body:
            fail("U3 hidden category remained in public category navigation")
        product_response = safe_client.get("/product/u3-hidden-category-product")
        if product_response.status_code != 200:
            fail("U3 hiding a category incorrectly hid its published product")
        product_body = product_response.get_data(as_text=True)
        if "U3 Renamed Cozy Test" not in product_body or f'href="/category/{u3_slug}"' in product_body:
            fail("U3 hidden-category product did not retain a safe non-link category label")

        blocked_delete = safe_client.post(
            f"/admin/category/{u3_category_id}/delete",
            data={"csrf_token": u3_csrf},
            follow_redirects=False,
        )
        if blocked_delete.status_code != 302:
            fail(f"U3 referenced-category delete did not return safely: {blocked_delete.status_code}")
        con = sqlite3.connect(db)
        try:
            if not con.execute("SELECT 1 FROM categories WHERE id=?", (u3_category_id,)).fetchone():
                fail("U3 deleted a category that was still referenced by a product")
            con.execute("DELETE FROM products WHERE id=?", (u3_product_id,))
            con.commit()
        finally:
            con.close()
        delete_empty = safe_client.post(
            f"/admin/category/{u3_category_id}/delete",
            data={"csrf_token": u3_csrf},
            follow_redirects=False,
        )
        if delete_empty.status_code != 302:
            fail(f"U3 empty-category delete failed: {delete_empty.status_code}")
        con = sqlite3.connect(db)
        try:
            if con.execute("SELECT 1 FROM categories WHERE id=?", (u3_category_id,)).fetchone():
                fail("U3 empty category was not deleted")
        finally:
            con.close()
        if safe_client.get("/admin/categories", follow_redirects=False).status_code != 200:
            fail("U3 authenticated category admin did not render")
        say("U3 category create/edit/order/hide + safe referenced-delete behavior: PASSED")

        # U4: unpublish is the normal removal action. Permanent deletion is
        # available only for drafts, requires typed + checked confirmation,
        # and must create a recovery bundle before catalog removal.
        with safe_client.session_transaction() as sess:
            u4_csrf = str(sess.get("csrf_token") or "")
        con = sqlite3.connect(db)
        try:
            now = "2026-09-27T22:30:00+00:00"
            cur = con.execute(
                """
                INSERT INTO products(
                    slug,title,description,category_id,price_cents,preview_filename,
                    payhip_url,formats,includes_text,featured,published,created_at,updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    "u4-safe-delete-product", "U4 Safe Delete Product", "U4", None,
                    299, "", "", "PNG", "One wallpaper", 1, 1, now, now,
                ),
            )
            u4_product_id = int(cur.lastrowid)
            con.execute(
                "INSERT INTO product_slug_history(old_slug,product_id,created_at) VALUES(?,?,?)",
                ("u4-old-safe-delete-product", u4_product_id, now),
            )
            con.commit()
        finally:
            con.close()

        published_delete_page = safe_client.get(f"/admin/product/{u4_product_id}/delete")
        published_body = published_delete_page.get_data(as_text=True)
        if published_delete_page.status_code != 200 or "still published" not in published_body:
            fail("U4 published product delete screen did not require unpublish first")
        if 'name="confirm_title"' in published_body:
            fail("U4 exposed permanent-delete confirmation controls for a published product")

        blocked_published_delete = safe_client.post(
            f"/admin/product/{u4_product_id}/delete",
            data={
                "csrf_token": u4_csrf,
                "confirm_title": "U4 Safe Delete Product",
                "confirm_delete": "yes",
            },
            follow_redirects=False,
        )
        if blocked_published_delete.status_code != 302:
            fail(f"U4 published delete was not safely blocked: {blocked_published_delete.status_code}")
        con = sqlite3.connect(db)
        try:
            row = con.execute("SELECT published FROM products WHERE id=?", (u4_product_id,)).fetchone()
            if not row or int(row[0]) != 1:
                fail("U4 published-delete guard changed or removed the product")
        finally:
            con.close()

        unpublish = safe_client.post(
            f"/admin/product/{u4_product_id}/unpublish",
            data={"csrf_token": u4_csrf},
            follow_redirects=False,
        )
        if unpublish.status_code != 302:
            fail(f"U4 unpublish action failed: {unpublish.status_code}")
        con = sqlite3.connect(db)
        try:
            row = con.execute("SELECT published FROM products WHERE id=?", (u4_product_id,)).fetchone()
            if not row or int(row[0]) != 0:
                fail("U4 unpublish did not set published=0")
        finally:
            con.close()
        if safe_client.get("/product/u4-safe-delete-product").status_code != 404:
            fail("U4 unpublished product remained publicly reachable")
        if safe_client.get("/product/u4-old-safe-delete-product", follow_redirects=False).status_code != 404:
            fail("U4 old slug exposed an unpublished product")

        draft_delete_page = safe_client.get(f"/admin/product/{u4_product_id}/delete")
        draft_body = draft_delete_page.get_data(as_text=True)
        for marker in ('name="confirm_title"', 'name="confirm_delete"', "Delete permanently"):
            if marker not in draft_body:
                fail(f"U4 draft delete confirmation is missing {marker!r}")

        wrong_title = safe_client.post(
            f"/admin/product/{u4_product_id}/delete",
            data={
                "csrf_token": u4_csrf,
                "confirm_title": "wrong title",
                "confirm_delete": "yes",
            },
            follow_redirects=False,
        )
        if wrong_title.status_code != 400:
            fail(f"U4 wrong-title delete returned {wrong_title.status_code}, expected 400")
        missing_check = safe_client.post(
            f"/admin/product/{u4_product_id}/delete",
            data={
                "csrf_token": u4_csrf,
                "confirm_title": "U4 Safe Delete Product",
            },
            follow_redirects=False,
        )
        if missing_check.status_code != 400:
            fail(f"U4 unchecked delete returned {missing_check.status_code}, expected 400")
        con = sqlite3.connect(db)
        try:
            if not con.execute("SELECT 1 FROM products WHERE id=?", (u4_product_id,)).fetchone():
                fail("U4 failed confirmation deleted the product")
        finally:
            con.close()

        recovery_root = Path(mod.PRODUCT_DELETE_RECOVERY_DIR)
        before_bundles = set(recovery_root.glob("*")) if recovery_root.exists() else set()
        deleted = safe_client.post(
            f"/admin/product/{u4_product_id}/delete",
            data={
                "csrf_token": u4_csrf,
                "confirm_title": "U4 Safe Delete Product",
                "confirm_delete": "yes",
            },
            follow_redirects=False,
        )
        if deleted.status_code != 302:
            fail(f"U4 confirmed permanent delete failed: {deleted.status_code}")
        con = sqlite3.connect(db)
        try:
            if con.execute("SELECT 1 FROM products WHERE id=?", (u4_product_id,)).fetchone():
                fail("U4 confirmed permanent delete left the product row")
            if con.execute("SELECT 1 FROM product_slug_history WHERE product_id=?", (u4_product_id,)).fetchone():
                fail("U4 permanent delete left slug history behind")
        finally:
            con.close()
        after_bundles = set(recovery_root.glob("*")) if recovery_root.exists() else set()
        created_bundles = [x for x in after_bundles - before_bundles if x.is_dir()]
        if len(created_bundles) != 1:
            fail(f"U4 expected one delete recovery bundle, found {len(created_bundles)}")
        bundle = created_bundles[0]
        product_json = json.loads((bundle / "product.json").read_text(encoding="utf-8"))
        history_json = json.loads((bundle / "slug_history.json").read_text(encoding="utf-8"))
        manifest_json = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
        if product_json.get("title") != "U4 Safe Delete Product":
            fail("U4 recovery bundle product record is incorrect")
        if [row.get("old_slug") for row in history_json] != ["u4-old-safe-delete-product"]:
            fail("U4 recovery bundle did not preserve historical slugs")
        if int(manifest_json.get("slug_history_count", -1)) != 1:
            fail("U4 recovery manifest slug-history count is incorrect")

        # R1.5: an already-missing preview must not make an unpublished product
        # impossible to delete. Preserve metadata and record the missing asset.
        con = sqlite3.connect(db)
        try:
            now = "2026-10-03T01:45:00+00:00"
            cur = con.execute(
                """
                INSERT INTO products(
                    slug,title,description,category_id,price_cents,preview_filename,
                    payhip_url,formats,includes_text,featured,published,created_at,updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    "r15-missing-preview-delete", "R1.5 Missing Preview Delete", "R1.5", None,
                    299, "definitely-missing-r15-preview.webp", "", "PNG", "One wallpaper",
                    0, 0, now, now,
                ),
            )
            r15_missing_id = int(cur.lastrowid)
            con.commit()
        finally:
            con.close()
        before_missing_bundles = set(recovery_root.glob("*")) if recovery_root.exists() else set()
        missing_delete = safe_client.post(
            f"/admin/product/{r15_missing_id}/delete",
            data={
                "csrf_token": u4_csrf,
                "confirm_title": "R1.5 Missing Preview Delete",
                "confirm_delete": "yes",
            },
            follow_redirects=False,
        )
        if missing_delete.status_code != 302:
            fail(f"R1.5 missing-preview product delete failed: {missing_delete.status_code}")
        con = sqlite3.connect(db)
        try:
            if con.execute("SELECT 1 FROM products WHERE id=?", (r15_missing_id,)).fetchone():
                fail("R1.5 missing-preview product row was not deleted")
        finally:
            con.close()
        after_missing_bundles = set(recovery_root.glob("*")) if recovery_root.exists() else set()
        missing_bundles = [x for x in after_missing_bundles - before_missing_bundles if x.is_dir()]
        if len(missing_bundles) != 1:
            fail(f"R1.5 expected one missing-preview recovery bundle, found {len(missing_bundles)}")
        missing_manifest = json.loads((missing_bundles[0] / "manifest.json").read_text(encoding="utf-8"))
        if missing_manifest.get("preview_missing") is not True or missing_manifest.get("preview_copied") is not False:
            fail(f"R1.5 missing-preview recovery manifest is incorrect: {missing_manifest!r}")

        say("U4 unpublish-first + typed/checked recoverable delete behavior: PASSED")

        say("Valid CSRF + safe redirect + authenticated admin render: PASSED")

        with safe_client.session_transaction() as sess:
            logout_token = str(sess.get("csrf_token") or "")
        no_csrf = safe_client.post("/admin/logout", data={}, follow_redirects=False)
        if no_csrf.status_code != 400:
            fail(f"Logout without CSRF returned {no_csrf.status_code}, expected 400")
        good_logout = safe_client.post(
            "/admin/logout", data={"csrf_token": logout_token}, follow_redirects=False
        )
        if good_logout.status_code != 302:
            fail(f"Logout with CSRF returned {good_logout.status_code}, expected 302")
        say("CSRF acceptance + protected logout: PASSED")

        accepted = [
            "https://payhip.com/b/test",
            "https://www.payhip.com/b/test",
            "https://payhip.com:443/b/test",
        ]
        rejected = [
            "http://payhip.com/b/test",
            "https://evil.example/b/test",
            "https://payhip.com.evil.example/b/test",
            "https://user:pass@payhip.com/b/test",
            "https://payhip.com:444/b/test",
        ]
        for value in accepted:
            if mod._validate_payhip_url(value, allow_blank=False) != value:
                fail(f"Safe Payhip URL was altered/rejected: {value}")
        for value in rejected:
            try:
                mod._validate_payhip_url(value, allow_blank=False)
            except ValueError:
                pass
            else:
                fail(f"Unsafe Payhip URL was accepted: {value}")
        say("Payhip destination validation: PASSED")

        click_destination = "https://payhip.com/b/a3-test"
        con = sqlite3.connect(db)
        try:
            click_product = con.execute(
                "SELECT id,slug FROM products WHERE published=1 ORDER BY id LIMIT 1"
            ).fetchone()
            if click_product:
                con.execute(
                    "UPDATE products SET payhip_url=? WHERE id=?",
                    (click_destination, click_product[0]),
                )
                con.commit()
        finally:
            con.close()
        if not click_product:
            fail("A3 click test requires one published product")

        product_id, product_slug = int(click_product[0]), str(click_product[1])
        with mod.app.test_request_context("/"):
            product_outbound = mod._payhip_product_outbound_url(
                product_id, click_destination
            )
        product_page = client.get(f"/product/{product_slug}")
        product_body = product_page.get_data(as_text=True)
        if product_page.status_code != 200 or "/go/payhip/product/" not in product_body:
            fail("Product page does not use the signed local Payhip outbound route")

        human_headers = {
            "CF-Connecting-IP": "203.0.113.81",
            "CF-Ray": "a3-human-test",
            "User-Agent": "Mozilla/5.0 Chrome/140.0 Safari/537.36",
            "Referer": f"https://laifudreams.com/product/{product_slug}",
        }
        con = sqlite3.connect(db)
        try:
            before_page_views = con.execute(
                "SELECT COALESCE(SUM(page_views),0) FROM analytics_daily"
            ).fetchone()[0]
            before_product_events = con.execute(
                "SELECT COUNT(*) FROM analytics_events WHERE event_type='payhip_product_click' AND product_id=? AND is_bot=0",
                (product_id,),
            ).fetchone()[0]
            before_store_events = con.execute(
                "SELECT COUNT(*) FROM analytics_events WHERE event_type='payhip_store_click' AND is_bot=0"
            ).fetchone()[0]
            before_daily_clicks = con.execute(
                "SELECT COALESCE(SUM(payhip_clicks),0) FROM analytics_daily"
            ).fetchone()[0]
            before_product_clicks = con.execute(
                "SELECT COALESCE(SUM(payhip_clicks),0) FROM analytics_product_daily WHERE product_id=?",
                (product_id,),
            ).fetchone()[0]
            before_bot_events = con.execute(
                "SELECT COUNT(*) FROM analytics_events WHERE event_type='payhip_product_click' AND is_bot=1"
            ).fetchone()[0]
        finally:
            con.close()

        product_click = client.get(
            product_outbound, headers=human_headers, follow_redirects=False
        )
        if product_click.status_code != 302 or product_click.headers.get("Location") != click_destination:
            fail("Signed product Payhip route did not redirect to its validated destination")
        store_click = client.get(
            "/go/payhip/store", headers=human_headers, follow_redirects=False
        )
        if store_click.status_code != 302 or store_click.headers.get("Location") != mod.PAYHIP_STORE_URL:
            fail("Store Payhip route did not redirect to the configured validated destination")

        con = sqlite3.connect(db)
        try:
            product_events = con.execute(
                "SELECT COUNT(*) FROM analytics_events WHERE event_type='payhip_product_click' AND product_id=? AND is_bot=0",
                (product_id,),
            ).fetchone()[0]
            store_events = con.execute(
                "SELECT COUNT(*) FROM analytics_events WHERE event_type='payhip_store_click' AND is_bot=0"
            ).fetchone()[0]
            daily_clicks = con.execute(
                "SELECT COALESCE(SUM(payhip_clicks),0) FROM analytics_daily"
            ).fetchone()[0]
            product_clicks = con.execute(
                "SELECT COALESCE(SUM(payhip_clicks),0) FROM analytics_product_daily WHERE product_id=?",
                (product_id,),
            ).fetchone()[0]
            after_page_views = con.execute(
                "SELECT COALESCE(SUM(page_views),0) FROM analytics_daily"
            ).fetchone()[0]
        finally:
            con.close()
        expected_click_totals = (
            before_product_events + 1,
            before_store_events + 1,
            before_daily_clicks + 2,
            before_product_clicks + 1,
        )
        if (product_events, store_events, daily_clicks, product_clicks) != expected_click_totals:
            fail(
                "A3 human click event/rollup mismatch: "
                f"{(product_events, store_events, daily_clicks, product_clicks)!r}"
            )
        if after_page_views != before_page_views:
            fail("Payhip clicks incorrectly inflated page views")

        dnt_headers = dict(human_headers)
        dnt_headers["DNT"] = "1"
        dnt_redirect = client.get(
            product_outbound, headers=dnt_headers, follow_redirects=False
        )
        if dnt_redirect.status_code != 302 or dnt_redirect.headers.get("Location") != click_destination:
            fail("DNT opted-out Payhip click was blocked instead of redirected")
        con = sqlite3.connect(db)
        try:
            if con.execute(
                "SELECT COALESCE(SUM(payhip_clicks),0) FROM analytics_daily"
            ).fetchone()[0] != before_daily_clicks + 2:
                fail("DNT opted-out Payhip click was recorded")
        finally:
            con.close()

        bot_headers = dict(human_headers)
        bot_headers["CF-Connecting-IP"] = "203.0.113.82"
        bot_headers["CF-Ray"] = "a3-bot-test"
        bot_headers["User-Agent"] = "ExampleCrawler/1.0 bot"
        bot_redirect = client.get(
            product_outbound, headers=bot_headers, follow_redirects=False
        )
        if bot_redirect.status_code != 302 or bot_redirect.headers.get("Location") != click_destination:
            fail("Bot-classified Payhip click was blocked instead of redirected")
        con = sqlite3.connect(db)
        try:
            bot_rows = con.execute(
                "SELECT COUNT(*) FROM analytics_events WHERE event_type='payhip_product_click' AND is_bot=1"
            ).fetchone()[0]
            if bot_rows != before_bot_events + 1:
                fail("Bot Payhip click was not retained for classification")
            if con.execute(
                "SELECT COALESCE(SUM(payhip_clicks),0) FROM analytics_daily"
            ).fetchone()[0] != before_daily_clicks + 2:
                fail("Bot Payhip click inflated human click totals")
            if con.execute(
                "SELECT COALESCE(SUM(payhip_clicks),0) FROM analytics_product_daily WHERE product_id=?",
                (product_id,),
            ).fetchone()[0] != before_product_clicks + 1:
                fail("Bot Payhip click inflated product click totals")
        finally:
            con.close()

        forged = product_outbound.replace("signature=", "signature=bad")
        if client.get(forged, follow_redirects=False).status_code != 404:
            fail("Forged product Payhip outbound signature was accepted")

        blocker = sqlite3.connect(db, timeout=1, isolation_level=None)
        try:
            blocker.execute("BEGIN EXCLUSIVE")
            started = time.monotonic()
            locked_redirect = client.get(
                product_outbound, headers=human_headers, follow_redirects=False
            )
            elapsed = time.monotonic() - started
        finally:
            blocker.execute("ROLLBACK")
            blocker.close()
        if locked_redirect.status_code != 302 or locked_redirect.headers.get("Location") != click_destination:
            fail("Analytics lock blocked the Payhip redirect")
        if elapsed >= 1.0:
            fail(f"Fail-open Payhip redirect took too long under analytics lock: {elapsed:.3f}s")
        say("A3 Payhip click routes + signed destination + DNT/bot/fail-open behavior: PASSED")

        # R1.1: storefront analytics is optional telemetry and must fail open.
        # First prove an arbitrary analytics exception cannot break any public
        # storefront route that records a page view.
        original_record_analytics_event = mod.record_analytics_event
        def _r11_forced_analytics_failure(*args, **kwargs):
            raise sqlite3.OperationalError("R1.1 forced analytics failure")
        mod.record_analytics_event = _r11_forced_analytics_failure
        try:
            con = sqlite3.connect(db)
            try:
                r11_category = con.execute(
                    "SELECT c.slug FROM categories c "
                    "WHERE c.visible=1 AND EXISTS ("
                    "SELECT 1 FROM products p WHERE p.category_id=c.id AND p.published=1"
                    ") ORDER BY c.id LIMIT 1"
                ).fetchone()
            finally:
                con.close()
            if not r11_category:
                fail("R1.1 requires one visible category with a published product")
            for route in (
                "/",
                "/shop",
                f"/category/{r11_category[0]}",
                f"/product/{product_slug}",
            ):
                response = client.get(route, follow_redirects=False)
                if response.status_code != 200:
                    fail(f"R1.1 analytics exception broke storefront route {route}: {response.status_code}")
        finally:
            mod.record_analytics_event = original_record_analytics_event

        # Then prove the wrapper itself abandons a locked analytics write quickly.
        blocker = sqlite3.connect(db, timeout=1, isolation_level=None)
        try:
            blocker.execute("BEGIN EXCLUSIVE")
            with mod.app.test_request_context(
                "/",
                headers={
                    "CF-Connecting-IP": "203.0.113.91",
                    "CF-Ray": "r11-lock-test",
                    "User-Agent": "Mozilla/5.0 Chrome/140.0 Safari/537.36",
                },
            ):
                started = time.monotonic()
                recorded = mod._record_page_view_fail_open("home_view")
                elapsed = time.monotonic() - started
        finally:
            blocker.execute("ROLLBACK")
            blocker.close()
        if recorded is not False:
            fail("R1.1 locked analytics write unexpectedly reported success")
        if elapsed >= 1.0:
            fail(f"R1.1 fail-open page analytics took too long under lock: {elapsed:.3f}s")
        say("R1.1 storefront page analytics fail-open + short lock timeout: PASSED")

        con = sqlite3.connect(db)
        try:
            before_human_views = con.execute(
                "SELECT COALESCE(SUM(page_views),0) FROM analytics_daily"
            ).fetchone()[0]
            before_bot_events = con.execute(
                "SELECT COALESCE(SUM(bot_views),0) FROM analytics_daily"
            ).fetchone()[0]
        finally:
            con.close()
        with mod.app.test_request_context(
            "/shop",
            method="GET",
            headers={
                "CF-Connecting-IP": "203.0.113.91",
                "CF-Ray": "a4-bot-page",
                "User-Agent": "DashboardCrawler/1.0 bot",
            },
        ):
            if mod.record_analytics_event("shop_view") is not True:
                fail("A4 bot page event was not retained for classification")
        with mod.app.test_request_context(
            "/shop",
            method="GET",
            headers={
                "CF-Connecting-IP": "203.0.113.92",
                "CF-Ray": "a4-human-page",
                "User-Agent": "Mozilla/5.0 Chrome/140.0 Safari/537.36",
            },
        ):
            if mod.record_analytics_event("shop_view") is not True:
                fail("A4 human page event was not recorded")
        con = sqlite3.connect(db)
        con.row_factory = sqlite3.Row
        try:
            after_human_views = con.execute(
                "SELECT COALESCE(SUM(page_views),0) FROM analytics_daily"
            ).fetchone()[0]
            after_bot_events = con.execute(
                "SELECT COALESCE(SUM(bot_views),0) FROM analytics_daily"
            ).fetchone()[0]
            dashboard = mod._analytics_dashboard_data(con, "all")
        finally:
            con.close()
        if after_human_views != before_human_views + 1:
            fail("Bot page event inflated A4 human page-view totals")
        if after_bot_events != before_bot_events + 1:
            fail("A4 bot event total did not increment separately")
        if dashboard["summary"]["page_views"] != after_human_views:
            fail("A4 dashboard human view summary disagrees with daily rollup")
        if dashboard["summary"]["bot_views"] != after_bot_events:
            fail("A4 dashboard bot summary disagrees with daily rollup")
        say("A4 human/bot rollup separation + dashboard query model: PASSED")

        maintenance_path = root / "scripts" / "analytics_maintenance.py"
        maintenance_spec = importlib.util.spec_from_file_location(
            f"laifudreams_maintenance_{uuid.uuid4().hex}", maintenance_path
        )
        if maintenance_spec is None or maintenance_spec.loader is None:
            fail("Could not import A5 analytics maintenance module")
        maintenance_mod = importlib.util.module_from_spec(maintenance_spec)
        maintenance_spec.loader.exec_module(maintenance_mod)

        old_day = "2000-01-01"
        con = sqlite3.connect(db)
        try:
            product_id = int(con.execute("SELECT id FROM products ORDER BY id LIMIT 1").fetchone()[0])
            con.execute(
                "INSERT INTO analytics_events(occurred_at,event_day,event_type,visitor_day_key,path,product_id,referrer_host,is_bot) "
                "VALUES(?,?,?,?,?,?,?,?)",
                ("2000-01-01T12:00:00+00:00", old_day, "product_view", "a" * 64,
                 "/product/a5-test", product_id, "example.com", 0),
            )
            con.execute(
                "INSERT OR REPLACE INTO analytics_daily(day,page_views,product_views,visitor_days,bot_views,payhip_clicks) "
                "VALUES(?,?,?,?,?,?)",
                (old_day, 1, 1, 1, 0, 0),
            )
            con.execute(
                "INSERT OR REPLACE INTO analytics_product_daily(day,product_id,views,visitor_days,payhip_clicks) "
                "VALUES(?,?,?,?,?)",
                (old_day, product_id, 1, 1, 0),
            )
            con.execute(
                "INSERT OR REPLACE INTO analytics_referrer_daily(day,referrer_host,views,visitor_days) "
                "VALUES(?,?,?,?)",
                (old_day, "example.com", 1, 1),
            )
            con.commit()
        finally:
            con.close()

        blocker = sqlite3.connect(db, timeout=1, isolation_level=None, check_same_thread=False)
        blocker.execute("BEGIN IMMEDIATE")
        import threading
        releaser = threading.Thread(
            target=lambda: (time.sleep(0.12), blocker.execute("ROLLBACK"), blocker.close()),
            daemon=True,
        )
        releaser.start()
        maintenance_result = maintenance_mod.run_maintenance(
            db,
            today=date(2026, 9, 27),
            lock_retries=5,
            retry_delay=0.05,
        )
        releaser.join(timeout=2)
        if maintenance_result["attempts"] < 2:
            fail("A5 maintenance did not retry a transient SQLite lock")
        con = sqlite3.connect(db)
        try:
            if con.execute("SELECT COUNT(*) FROM analytics_events WHERE event_day=?", (old_day,)).fetchone()[0] != 0:
                fail("A5 raw-event retention did not remove expired data")
            if con.execute("SELECT COUNT(*) FROM analytics_referrer_daily WHERE day=?", (old_day,)).fetchone()[0] != 0:
                fail("A5 referrer retention did not remove expired detail")
            if con.execute("SELECT COUNT(*) FROM analytics_daily WHERE day=?", (old_day,)).fetchone()[0] != 1:
                fail("A5 removed long-term anonymous daily totals")
            if con.execute("SELECT COUNT(*) FROM analytics_product_daily WHERE day=?", (old_day,)).fetchone()[0] != 1:
                fail("A5 removed long-term product daily totals")
        finally:
            con.close()

        log_path = root / "data" / "a5-maintenance-test.jsonl"
        cp = subprocess.run(
            [
                sys.executable,
                str(maintenance_path),
                "--database", str(db),
                "--log-file", str(log_path),
                "--verify-only",
                "--today", "2026-09-27",
            ],
            text=True,
            capture_output=True,
        )
        if cp.returncode != 0:
            fail("A5 verify-only CLI failed: " + (cp.stdout + cp.stderr).strip())
        log_record = json.loads(log_path.read_text(encoding="utf-8").splitlines()[-1])
        if log_record.get("status") != "success" or not log_record.get("verify_only"):
            fail(f"A5 structured completion log is invalid: {log_record!r}")
        say("A5 retry-on-lock + rollup verification + retention + structured log: PASSED")

        con = sqlite3.connect(db)
        try:
            row = con.execute(
                "SELECT id,slug FROM products WHERE published=1 ORDER BY id LIMIT 1"
            ).fetchone()
            if row:
                con.execute(
                    "UPDATE products SET payhip_url=? WHERE id=?",
                    ("https://evil.example/not-payhip", row[0]),
                )
                con.commit()
        finally:
            con.close()
        if row:
            prod = mod.app.test_client().get(f"/product/{row[1]}")
            body = prod.get_data(as_text=True)
            if prod.status_code != 200 or "evil.example" in body or "Coming soon" not in body:
                fail("Unsafe legacy Payhip link did not fail closed at render time")
        say("Runtime unsafe-link fail-closed behavior: PASSED")

        # S3: prove XML escaping, empty-category exclusion, current-slug-only
        # coverage, and product lastmod behavior against the isolated database.
        con = sqlite3.connect(db)
        try:
            probe_product = con.execute(
                "SELECT id,category_id FROM products WHERE published=1 ORDER BY id LIMIT 1"
            ).fetchone()
            if not probe_product:
                fail("S3 isolated sitemap test requires at least one published product")
            product_id, original_category_id = int(probe_product[0]), probe_product[1]
            con.execute("DELETE FROM product_slug_history WHERE old_slug='s3-old-product-probe'")
            con.execute("DELETE FROM categories WHERE slug IN ('s3-&-escape','s3-empty-probe')")
            con.execute(
                "INSERT INTO categories(slug,name,description,sort_order,visible) VALUES(?,?,?,?,?)",
                ("s3-&-escape","S3 Escape Probe","",9997,1),
            )
            escape_category_id = con.execute(
                "SELECT id FROM categories WHERE slug='s3-&-escape'"
            ).fetchone()[0]
            con.execute(
                "INSERT INTO categories(slug,name,description,sort_order,visible) VALUES(?,?,?,?,?)",
                ("s3-empty-probe","S3 Empty Probe","",9998,1),
            )
            con.execute("UPDATE products SET category_id=? WHERE id=?", (escape_category_id, product_id))
            con.execute(
                "INSERT INTO product_slug_history(old_slug,product_id,created_at) VALUES(?,?,?)",
                ("s3-old-product-probe", product_id, "2026-09-27T00:00:00+00:00"),
            )
            con.commit()
        finally:
            con.close()
        try:
            s3_resp = mod.app.test_client().get("/sitemap.xml")
            if s3_resp.status_code != 200:
                fail(f"S3 isolated sitemap returned {s3_resp.status_code}")
            raw_s3 = s3_resp.get_data()
            if b"s3-&amp;-escape" not in raw_s3:
                fail("S3 sitemap did not XML-escape an ampersand in a URL")
            if b"s3-empty-probe" in raw_s3:
                fail("S3 sitemap included a visible but empty category")
            if b"s3-old-product-probe" in raw_s3:
                fail("S3 sitemap included a historical product slug")
            validate_s3_sitemap(
                raw_s3,
                db,
                fixed_paths=tuple(
                    p for p in S3_FIXED_PATHS if p != "/your-pet-dreams"
                ),
            )
        finally:
            con = sqlite3.connect(db)
            try:
                con.execute("DELETE FROM product_slug_history WHERE old_slug='s3-old-product-probe'")
                con.execute("UPDATE products SET category_id=? WHERE id=?", (original_category_id, product_id))
                con.execute("DELETE FROM categories WHERE slug IN ('s3-&-escape','s3-empty-probe')")
                con.commit()
            finally:
                con.close()
        say("S3 XML escaping + nonempty categories + current slugs + product lastmod: PASSED")

        # S4: prove clean/filtered shop and nonempty/empty category indexing semantics.
        s4_client = mod.app.test_client()
        def s4_parse(resp):
            if resp.status_code != 200:
                fail(f"S4 isolated route returned {resp.status_code}")
            p=S1HeadParser(); p.feed(resp.get_data(as_text=True))
            robots=next((m.get("content", "") for m in p.metas if m.get("name", "").lower()=="robots"), "").lower().replace(" ", "")
            canonical=next((x.get("href") for x in p.links if "canonical" in x.get("rel", "").split()), None)
            return robots,canonical
        robots,canonical=s4_parse(s4_client.get("/shop"))
        if robots != "index,follow" or canonical != S3_BASE_URL + "/shop": fail("S4 clean shop must remain indexable with /shop canonical")
        robots,canonical=s4_parse(s4_client.get("/shop?category=animals"))
        if robots != "noindex,follow" or canonical != S3_BASE_URL + "/shop": fail("S4 filtered shop must be noindex,follow with /shop canonical")
        for b4_path in ("/shop?q=b4-probe", "/shop?sort=az"):
            robots,canonical=s4_parse(s4_client.get(b4_path))
            if robots != "noindex,follow" or canonical != S3_BASE_URL + "/shop": fail(f"B4 derived shop variant indexing state incorrect: {b4_path}")
        con=sqlite3.connect(db)
        try:
            published_count = con.execute("SELECT COUNT(*) FROM products WHERE published=1").fetchone()[0]
            pagination_path = "/shop?page=2" if published_count > 12 else "/shop"
            robots, canonical = s4_parse(s4_client.get("/shop?page=2"))
            if robots != "index,follow" or canonical != S3_BASE_URL + pagination_path:
                fail("B4 paginated shop returned an incorrect canonical or robots directive")
            con.execute("DELETE FROM categories WHERE slug='s4-empty-category-probe'")
            con.execute("INSERT INTO categories(slug,name,description,sort_order,visible) VALUES(?,?,?,?,?)", ('s4-empty-category-probe','S4 Empty Probe','',9999,1))
            nonempty=con.execute("SELECT c.slug FROM categories c WHERE c.visible=1 AND EXISTS (SELECT 1 FROM products p WHERE p.category_id=c.id AND p.published=1) ORDER BY c.id LIMIT 1").fetchone()
            con.commit()
        finally: con.close()
        robots,canonical=s4_parse(s4_client.get('/category/s4-empty-category-probe'))
        if robots != 'noindex,follow' or canonical != S3_BASE_URL + '/category/s4-empty-category-probe': fail('S4 empty category indexing state incorrect')
        if nonempty:
            robots,canonical=s4_parse(s4_client.get('/category/'+nonempty[0]))
            if robots != 'index,follow' or canonical != S3_BASE_URL + '/category/'+nonempty[0]: fail('S4 nonempty category must remain indexable')
        con=sqlite3.connect(db)
        try: con.execute("DELETE FROM categories WHERE slug='s4-empty-category-probe'"); con.commit()
        finally: con.close()
        say("S4 filtered-shop + empty-category noindex semantics: PASSED")

        # Cover public/error templates plus dynamic category/product pages.
        render_client = mod.app.test_client()
        s1_home = render_client.get("/")
        if s1_home.status_code != 200:
            fail(f"S1 rendered home validation returned {s1_home.status_code}")
        validate_s1_rendered_html(s1_home.get_data(as_text=True))
        say("S1 rendered metadata + parsed JSON-LD: PASSED")
        for path in ("/", "/shop", "/about", "/faq", "/license", "/privacy", "/terms", "/contact", "/admin/login"):
            resp = render_client.get(path)
            if resp.status_code != 200:
                fail(f"Isolated render {path}: {resp.status_code}")
        if render_client.get("/definitely-not-a-real-page").status_code != 404:
            fail("404 error template did not render")
        con = sqlite3.connect(db)
        try:
            cat = con.execute("SELECT slug FROM categories ORDER BY sort_order,name LIMIT 1").fetchone()
            prodrow = con.execute("SELECT id,slug FROM products WHERE published=1 ORDER BY id LIMIT 1").fetchone()
        finally:
            con.close()
        if cat:
            cat_resp = render_client.get(f"/category/{cat[0]}")
            if cat_resp.status_code != 200:
                fail("Isolated category template render failed")
            con = sqlite3.connect(db); con.row_factory = sqlite3.Row
            try:
                catrow = con.execute("SELECT name,slug FROM categories WHERE slug=?", (cat[0],)).fetchone()
            finally:
                con.close()
            validate_s2_category_html(cat_resp.get_data(as_text=True), catrow["name"], f"https://laifudreams.com/category/{catrow['slug']}")
        if prodrow:
            # Force a known-valid Payhip destination in the isolated copy so Offer
            # semantics are always exercised without touching production data.
            con = sqlite3.connect(db)
            try:
                con.execute("UPDATE products SET payhip_url=? WHERE id=?", ("https://payhip.com/LaifuDreams", prodrow[0]))
                con.commit()
                prow = con.execute("SELECT title,slug,price_cents FROM products WHERE id=?", (prodrow[0],)).fetchone()
            finally:
                con.close()
            prod_resp = render_client.get(f"/product/{prodrow[1]}")
            if prod_resp.status_code != 200:
                fail("Isolated product template render failed")
            product_html = prod_resp.get_data(as_text=True)
            validate_s2_product_html(product_html, prow[0], f"https://laifudreams.com/product/{prow[1]}", f"{prow[2]/100:.2f}", True)
            say("S2 rendered Product + Offer + BreadcrumbList semantics: PASSED")

            # B3 dynamic contract: a fresh product gets a New badge on cards, and
            # the product page recommends other published products but never itself.
            now_dt = datetime.now(timezone.utc)
            fresh_stamp = now_dt.isoformat(timespec="seconds")
            old_stamp = (now_dt - timedelta(days=31)).isoformat(timespec="seconds")
            if not mod.is_new_product(fresh_stamp) or mod.is_new_product(old_stamp):
                fail("B3 automatic New-window helper semantics are incorrect")
            con = sqlite3.connect(db)
            try:
                # B3.2: use a dedicated category inside this isolated test DB.
                # This makes the related-product priority test deterministic
                # regardless of the production product/category arrangement.
                category_id = con.execute(
                    "SELECT COALESCE(MAX(id), 0) + 1 FROM categories"
                ).fetchone()[0]
                con.execute(
                    "INSERT INTO categories(id,slug,name,description,sort_order,visible) VALUES(?,?,?,?,?,?)",
                    (
                        category_id,
                        "b3-related-probe-category",
                        "B3 Related Probe",
                        "Temporary isolated I5 category.",
                        9998,
                        1,
                    ),
                )
                con.execute(
                    "UPDATE products SET category_id=? WHERE id=?",
                    (category_id, prodrow[0]),
                )
                con.execute(
                    "INSERT OR REPLACE INTO products(id,slug,title,description,category_id,price_cents,preview_filename,payhip_url,formats,includes_text,featured,published,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (910001, "b3-related-fresh", "B3 Related Fresh", "B3 related-product verification.", category_id, 399, "", "", "PNG", "Phone wallpaper", 0, 1, fresh_stamp, fresh_stamp),
                )
                con.execute(
                    "INSERT OR REPLACE INTO products(id,slug,title,description,category_id,price_cents,preview_filename,payhip_url,formats,includes_text,featured,published,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (910002, "b3-related-old", "B3 Related Old", "B3 related-product verification.", category_id, 399, "", "", "PNG", "Phone wallpaper", 0, 1, old_stamp, old_stamp),
                )
                con.commit()
            finally:
                con.close()
            product_html = render_client.get(f"/product/{prodrow[1]}").get_data(as_text=True)
            if "You may also like" not in product_html or "/product/b3-related-fresh" not in product_html:
                fail("B3 related-products section did not prioritize/render a same-category product")
            related_html = product_html.split('id="related-products-title"', 1)[1]
            if f'href="/product/{prodrow[1]}"' in related_html:
                fail("B3 current product appeared in its own recommendations")
            # Exercise badges in the dedicated fixture category. The default
            # shop is paginated and featured items can fill its first page.
            shop_html = render_client.get(
                "/shop?category=b3-related-probe-category"
            ).get_data(as_text=True)
            badge_cards = re.findall(
                r'<article class="product-card">.*?</article>', shop_html, re.S
            )
            fresh_card = next((card for card in badge_cards if
                'href="/product/b3-related-fresh"' in card), None)
            old_card = next((card for card in badge_cards if
                'href="/product/b3-related-old"' in card), None)
            if fresh_card is None or 'class="new-badge">New</span>' not in fresh_card:
                fail("B3 fresh product card missing automatic New badge")
            if old_card is None or 'class="new-badge">New</span>' in old_card:
                fail("B3 old product card incorrectly has an automatic New badge")
            say("B3 automatic New badge + related-products behavior: PASSED")

            # B4 dynamic contract: search matches title/description/category,
            # category filters combine with search, unpublished products stay out,
            # A-Z sorting is deterministic, and no-result UX remains useful.
            con = sqlite3.connect(db)
            try:
                b4_category_id = con.execute(
                    "SELECT COALESCE(MAX(id), 0) + 1 FROM categories"
                ).fetchone()[0]
                con.execute(
                    "INSERT INTO categories(id,slug,name,description,sort_order,visible) VALUES(?,?,?,?,?,?)",
                    (b4_category_id, "b4-search-probe", "B4 Search Breed", "B4 isolated search category.", 9997, 1),
                )
                b4_now = datetime.now(timezone.utc).isoformat(timespec="seconds")
                rows = [
                    (920001, "b4-zeta-needle", "Zeta B4 Needle", "Orchid discovery wallpaper.", b4_category_id, 399, "", "", "PNG", "Phone wallpaper", 0, 1, b4_now, b4_now),
                    (920002, "b4-alpha-needle", "Alpha B4 Needle", "Orchid discovery wallpaper.", b4_category_id, 399, "", "", "PNG", "Phone wallpaper", 0, 1, b4_now, b4_now),
                    (920003, "b4-unpublished-needle", "Unpublished B4 Needle", "Orchid discovery wallpaper.", b4_category_id, 399, "", "", "PNG", "Phone wallpaper", 0, 0, b4_now, b4_now),
                ]
                con.executemany(
                    "INSERT OR REPLACE INTO products(id,slug,title,description,category_id,price_cents,preview_filename,payhip_url,formats,includes_text,featured,published,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    rows,
                )
                con.commit()
            finally:
                con.close()

            b4_resp = render_client.get("/shop?q=B4+Needle&category=b4-search-probe&sort=az")
            if b4_resp.status_code != 200:
                fail("B4 combined search/category/sort route failed")
            b4_html = b4_resp.get_data(as_text=True)
            alpha_pos = b4_html.find('/product/b4-alpha-needle')
            zeta_pos = b4_html.find('/product/b4-zeta-needle')
            if alpha_pos < 0 or zeta_pos < 0 or alpha_pos >= zeta_pos:
                fail("B4 A-Z sort/search results are incorrect")
            if '/product/b4-unpublished-needle' in b4_html:
                fail("B4 search exposed an unpublished product")
            if '2 results for “B4 Needle”' not in b4_html:
                fail("B4 result summary did not reflect bounded search results")
            if 'name="q" value="B4 Needle"' not in b4_html or 'value="az" selected' not in b4_html:
                fail("B4 search/sort controls did not preserve active state")
            orchid_html = render_client.get("/shop?q=Orchid").get_data(as_text=True)
            if '/product/b4-alpha-needle' not in orchid_html or '/product/b4-zeta-needle' not in orchid_html:
                fail("B4 description search did not match expected products")
            category_html = render_client.get("/shop?q=Search+Breed").get_data(as_text=True)
            if '/product/b4-alpha-needle' not in category_html:
                fail("B4 category-name search did not match expected product")
            empty_html = render_client.get("/shop?q=definitely-no-b4-result-xyz").get_data(as_text=True)
            if "No matching dreams yet." not in empty_html or "Clear filters" not in empty_html:
                fail("B4 no-results state is missing recovery guidance")
            say("B4 search + category-aware filtering + sorting behavior: PASSED")

            # B5 dynamic contract: admin filters and readiness are private, drafts
            # can be previewed, and incomplete drafts need an explicit override
            # before being moved to Published.
            readiness_probe = {
                "description": "", "category_id": None, "preview_filename": "",
                "payhip_url": "", "formats": "", "includes_text": "",
            }
            readiness_issues = mod._product_readiness_issues(readiness_probe)
            for expected_issue in ("Description", "Category", "Preview image", "Payhip checkout link", "Formats", "What's included"):
                if expected_issue not in readiness_issues:
                    fail(f"B5 readiness helper missed {expected_issue!r}")
            if mod._product_payhip_label("https://shop.laifudreams.com/example") != "Branded Payhip":
                fail("B5 branded Payhip link label is incorrect")
            if mod._product_payhip_label("https://payhip.com/buy?link=B5TEST") != "Direct checkout":
                fail("B5 direct-checkout Payhip link label is incorrect")

            con = sqlite3.connect(db)
            try:
                b5_category_id = con.execute("SELECT COALESCE(MAX(id),0)+1 FROM categories").fetchone()[0]
                con.execute(
                    "INSERT INTO categories(id,slug,name,description,sort_order,visible) VALUES(?,?,?,?,?,?)",
                    (b5_category_id, "b5-admin-probe", "B5 Admin Probe", "B5 admin workflow test.", 9996, 1),
                )
                b5_now = datetime.now(timezone.utc).isoformat(timespec="seconds")
                con.execute(
                    "INSERT OR REPLACE INTO products(id,slug,title,description,category_id,price_cents,preview_filename,payhip_url,formats,includes_text,featured,published,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (930001, "b5-ready-draft", "B5 Ready Draft", "Complete B5 draft", b5_category_id, 499, "b5-ready.webp", "https://payhip.com/buy?link=B5TEST", "JPG / PNG", "Phone\nDesktop", 0, 0, b5_now, b5_now),
                )
                con.execute(
                    "INSERT OR REPLACE INTO products(id,slug,title,description,category_id,price_cents,preview_filename,payhip_url,formats,includes_text,featured,published,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (930002, "b5-incomplete-draft", "B5 Incomplete Draft", "", None, 499, "", "", "", "", 0, 0, b5_now, b5_now),
                )
                con.commit()
            finally:
                con.close()

            # Earlier logout assertions cleared this client's admin session.
            b5_token = get_csrf(safe_client)
            b5_login = safe_client.post("/admin/login", data={"password": password, "csrf_token": b5_token})
            if b5_login.status_code != 302:
                fail("B5 isolated admin login failed")
            b5_admin = safe_client.get("/admin?q=B5+Ready&status=draft&readiness=ready&sort=az")
            b5_admin_html = b5_admin.get_data(as_text=True)
            if b5_admin.status_code != 200 or "B5 Ready Draft" not in b5_admin_html or "B5 Incomplete Draft" in b5_admin_html:
                fail("B5 admin search/status/readiness filtering failed")
            if 'name="q" maxlength="100" value="B5 Ready"' not in b5_admin_html:
                fail("B5 admin search state was not preserved")
            if "Direct checkout" not in b5_admin_html or ">Ready<" not in b5_admin_html:
                fail("B5 admin readiness/Payhip status did not render")

            b5_preview = safe_client.get("/admin/product/930002/preview")
            b5_preview_html = b5_preview.get_data(as_text=True)
            if b5_preview.status_code != 200 or "Admin preview" not in b5_preview_html or "noindex,nofollow" not in b5_preview_html:
                fail("B5 protected draft preview failed")

            with safe_client.session_transaction() as sess:
                b5_csrf = str(sess.get("csrf_token") or "")
            b5_publish_data = {
                "csrf_token": b5_csrf, "title": "B5 Incomplete Draft", "price": "4.99",
                "description": "", "category_id": "", "formats": "", "includes_text": "",
                "payhip_url": "", "published": "on",
            }
            blocked = safe_client.post(
                "/admin/product/930002/edit", data=b5_publish_data, follow_redirects=False
            )
            if blocked.status_code != 200 or "This product still needs:" not in blocked.get_data(as_text=True):
                fail("B5 incomplete-publish warning did not block draft publication")
            con = sqlite3.connect(db)
            try:
                state = con.execute("SELECT published FROM products WHERE id=930002").fetchone()
            finally:
                con.close()
            if not state or int(state[0]) != 0:
                fail("B5 incomplete draft became public without override")

            override_data = dict(b5_publish_data)
            override_data["confirm_incomplete_publish"] = "on"
            allowed = safe_client.post(
                "/admin/product/930002/edit", data=override_data, follow_redirects=False
            )
            if allowed.status_code != 302:
                fail("B5 explicit incomplete-publish override failed")
            con = sqlite3.connect(db)
            try:
                state = con.execute("SELECT published FROM products WHERE id=930002").fetchone()
                if not state or int(state[0]) != 1:
                    fail("B5 override did not publish the intended draft")
                con.execute("DELETE FROM products WHERE id IN (930001,930002)")
                con.execute("DELETE FROM categories WHERE id=?", (b5_category_id,))
                con.commit()
            finally:
                con.close()
            say("B5 admin search/readiness + protected preview + publish guard: PASSED")

            # A1.1 dynamic contract: the assistant is admin-only, creates a draft
            # with the shared five-size defaults, and writes optional bundle membership.
            con = sqlite3.connect(db)
            try:
                a11_category_id = con.execute("SELECT COALESCE(MAX(id),0)+1 FROM categories").fetchone()[0]
                bundle_category = con.execute("SELECT id FROM categories WHERE slug='bundles'").fetchone()
                if not bundle_category:
                    fail("A1.1 bundles category is missing")
                con.execute(
                    "INSERT INTO categories(id,slug,name,description,sort_order,visible) VALUES(?,?,?,?,?,?)",
                    (a11_category_id, "a11-pack-probe", "A1.1 Pack Probe", "A1.1 assistant test category.", 9995, 1),
                )
                a11_bundle_id = con.execute("SELECT COALESCE(MAX(id),0)+1001 FROM products").fetchone()[0]
                a11_now = datetime.now(timezone.utc).isoformat(timespec="seconds")
                con.execute(
                    "INSERT OR REPLACE INTO products(id,slug,title,description,category_id,price_cents,preview_filename,payhip_url,formats,includes_text,featured,published,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (a11_bundle_id, "a11-test-bundle", "A1.1 Test Bundle", "Bundle probe", int(bundle_category[0]), 999, "", "", "JPG / PNG", "Bundle", 0, 0, a11_now, a11_now),
                )
                con.commit()
            finally:
                con.close()

            a11_get = safe_client.get("/admin/product-assistant")
            a11_html = a11_get.get_data(as_text=True)
            if a11_get.status_code != 200 or "Wallpaper Pack Setup Assistant" not in a11_html:
                fail("A1.1 assistant page did not render for authenticated admin")
            if "1290 × 2796 Phone JPG" not in a11_html or "4096 × 4096 Master Artwork PNG" not in a11_html:
                fail("A1.1 assistant page lost the standard five-size contract")

            with safe_client.session_transaction() as sess:
                a11_csrf = str(sess.get("csrf_token") or "")
            a11_post = safe_client.post(
                "/admin/product-assistant",
                data={
                    "csrf_token": a11_csrf,
                    "subject": "A11 Border Collie",
                    "volume": "2",
                    "price": "3.99",
                    "category_id": str(a11_category_id),
                    "description": "",
                    "payhip_url": "https://payhip.com/buy?link=A11TEST",
                    "bundle_id": str(a11_bundle_id),
                    "standard_pack_confirm": "on",
                },
                follow_redirects=False,
            )
            if a11_post.status_code != 302:
                fail(f"A1.1 assistant draft creation failed: {a11_post.status_code}")

            con = sqlite3.connect(db)
            con.row_factory = sqlite3.Row
            try:
                created = con.execute(
                    "SELECT * FROM products WHERE title=?",
                    ("A11 Border Collie Dreams Wallpaper Pack Vol. 2",),
                ).fetchone()
                if not created:
                    fail("A1.1 assistant did not create the generated product title")
                if int(created["published"]) != 0 or int(created["featured"]) != 0:
                    fail("A1.1 assistant-created product was not forced to a safe draft")
                if int(created["price_cents"]) != 399 or int(created["category_id"]) != int(a11_category_id):
                    fail("A1.1 assistant did not preserve price/category inputs")
                if created["formats"] != mod.STANDARD_WALLPAPER_PACK_FORMATS:
                    fail("A1.1 assistant formats drifted from the shared standard")
                if created["includes_text"] != mod.STANDARD_WALLPAPER_PACK_INCLUDES_TEXT:
                    fail("A1.1 assistant includes list drifted from the shared standard")
                if created["payhip_url"] != "https://payhip.com/buy?link=A11TEST":
                    fail("A1.1 assistant did not preserve the validated Payhip URL")
                if "A11 Border Collie" not in created["description"]:
                    fail("A1.1 assistant default story did not include the pack subject")
                membership = con.execute(
                    "SELECT sort_order FROM bundle_members WHERE bundle_product_id=? AND member_product_id=?",
                    (a11_bundle_id, int(created["id"])),
                ).fetchone()
                if not membership:
                    fail("A1.1 assistant did not add the selected bundle membership")
                created_id = int(created["id"])
                con.execute("DELETE FROM products WHERE id=?", (created_id,))
                con.execute("DELETE FROM products WHERE id=?", (a11_bundle_id,))
                con.execute("DELETE FROM categories WHERE id=?", (a11_category_id,))
                con.commit()
            finally:
                con.close()
            location = a11_post.headers.get("Location", "")
            if f"/admin/product/{created_id}/edit" not in location:
                fail("A1.1 assistant did not redirect to the normal final-review editor")
            say("A1.1 guided draft + standard pack + bundle membership behavior: PASSED")

            # A1.2 dynamic contract: authenticated asset preparation creates private
            # exact-size review files/ZIPs only and leaves the catalog row unchanged.
            con = sqlite3.connect(db)
            try:
                a12_category = con.execute("SELECT id FROM categories ORDER BY id LIMIT 1").fetchone()
                a12_product_id = int(con.execute("SELECT COALESCE(MAX(id),0)+2001 FROM products").fetchone()[0])
                a12_now = datetime.now(timezone.utc).isoformat(timespec="seconds")
                con.execute(
                    "INSERT INTO products(id,slug,title,description,category_id,price_cents,preview_filename,payhip_url,formats,includes_text,featured,published,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        a12_product_id, "a12-builder-probe", "A1.2 Builder Probe", "A1.2 isolated build test",
                        int(a12_category[0]) if a12_category else None, 399, "", "",
                        mod.STANDARD_WALLPAPER_PACK_FORMATS, mod.STANDARD_WALLPAPER_PACK_INCLUDES_TEXT,
                        0, 0, a12_now, a12_now,
                    ),
                )
                con.commit()
                before_row = con.execute(
                    "SELECT title,slug,published,updated_at FROM products WHERE id=?", (a12_product_id,)
                ).fetchone()
            finally:
                con.close()

            a12_get = safe_client.get(f"/admin/wallpaper-builder?product_id={a12_product_id}")
            a12_get_html = a12_get.get_data(as_text=True)
            if a12_get.status_code != 200 or "Wallpaper Asset Builder" not in a12_get_html:
                fail("A1.2 asset builder did not render for authenticated admin")
            if "A1.2 Builder Probe" not in a12_get_html or "3840 × 2160 4K Desktop" not in a12_get_html:
                fail("A1.2 asset builder lost product selection or standard target labels")

            master_bytes = BytesIO()
            Image.new("RGB", (96, 96), (140, 180, 210)).save(master_bytes, "PNG")
            master_bytes.seek(0)
            with safe_client.session_transaction() as sess:
                a12_csrf = str(sess.get("csrf_token") or "")
            a12_post = safe_client.post(
                "/admin/wallpaper-builder",
                data={
                    "csrf_token": a12_csrf,
                    "product_id": str(a12_product_id),
                    "crop_focus": "center",
                    "use_artwork_for_seamless": "on",
                    "confirm_seamless_source": "on",
                    "artwork_master": (master_bytes, "a12-master.png"),
                },
                content_type="multipart/form-data",
                follow_redirects=False,
            )
            if a12_post.status_code != 302:
                fail(f"A1.2 wallpaper build failed: {a12_post.status_code}")
            location = a12_post.headers.get("Location", "")
            parsed = urllib.parse.urlsplit(location)
            query = urllib.parse.parse_qs(parsed.query)
            token = (query.get("build") or [""])[0]
            if not re.fullmatch(r"[0-9a-f]{32}", token):
                fail(f"A1.2 build redirect did not contain a safe build token: {location!r}")

            review = safe_client.get(location)
            review_html = review.get_data(as_text=True)
            if review.status_code != 200 or "5 of 5 standard outputs generated" not in review_html:
                fail("A1.2 complete review page did not render the five-output result")
            if "Download customer ZIP" not in review_html:
                fail("A1.2 complete review page did not expose the admin ZIP download")

            manifest = mod._wallpaper_read_manifest(token)
            expected_sizes = {
                "phone-1290x2796": (1290, 2796, "JPEG"),
                "phone-1440x3200": (1440, 3200, "JPEG"),
                "tablet-2048x2732": (2048, 2732, "JPEG"),
                "desktop-3840x2160": (3840, 2160, "JPEG"),
                "seamless-2508x2508": (2508, 2508, "PNG"),
            }
            if not manifest.get("complete") or int(manifest.get("output_count", 0)) != 5:
                fail("A1.2 manifest did not mark the five-size build complete")
            build_dir = mod._wallpaper_build_dir(token)
            for row in manifest.get("outputs", []):
                key = row.get("key")
                if key not in expected_sizes:
                    fail(f"A1.2 manifest contains unexpected output key: {key!r}")
                width, height, fmt = expected_sizes[key]
                output = build_dir / "outputs" / row["filename"]
                with Image.open(output) as check:
                    if check.size != (width, height) or (check.format or "").upper() != fmt:
                        fail(f"A1.2 generated output mismatch for {key}: {check.size} {check.format}")
            zip_path = build_dir / manifest["zip_name"]
            if not zip_path.is_file() or "DRAFT" in zip_path.name:
                fail("A1.2 complete build did not create a final customer ZIP")
            download = safe_client.get(f"/admin/wallpaper-builder/build/{token}/download")
            if download.status_code != 200 or download.mimetype != "application/zip":
                fail("A1.2 admin-only ZIP download route failed")
            first_preview = manifest["outputs"][0]["preview"]
            preview = safe_client.get(f"/admin/wallpaper-builder/build/{token}/preview/{first_preview}")
            if preview.status_code != 200 or preview.mimetype != "image/webp":
                fail("A1.2 admin-only review preview route failed")

            con = sqlite3.connect(db)
            try:
                after_row = con.execute(
                    "SELECT title,slug,published,updated_at FROM products WHERE id=?", (a12_product_id,)
                ).fetchone()
                if after_row != before_row:
                    fail("A1.2 asset preparation mutated the catalog product row")
                con.execute("DELETE FROM products WHERE id=?", (a12_product_id,))
                con.commit()
            finally:
                con.close()
            shutil.rmtree(build_dir, ignore_errors=True)
            say("A1.2 exact-size review assets + private ZIP + catalog immutability behavior: PASSED")

            # A1.3 dynamic contract: a complete wallpaper listing without retained
            # A1.2 build evidence is blocker-free but requires explicit customer-file
            # confirmation; the dedicated gate publishes only after that confirmation.
            con = sqlite3.connect(db)
            con.row_factory = sqlite3.Row
            a13_preview_path = None
            try:
                a13_category_id = int(con.execute("SELECT COALESCE(MAX(id),0)+1 FROM categories").fetchone()[0])
                con.execute(
                    "INSERT INTO categories(id,slug,name,description,sort_order,visible) VALUES(?,?,?,?,?,?)",
                    (a13_category_id, "a13-quality-probe", "A1.3 Quality Probe", "A1.3 quality gate test.", 9994, 1),
                )
                a13_product_id = int(con.execute("SELECT COALESCE(MAX(id),0)+3001 FROM products").fetchone()[0])
                a13_preview_name = "a13-quality-probe.webp"
                a13_preview_path = mod.PRODUCTS_DIR / a13_preview_name
                Image.new("RGB", (240, 240), (210, 170, 150)).save(a13_preview_path, "WEBP", quality=85)
                a13_now = datetime.now(timezone.utc).isoformat(timespec="seconds")
                con.execute(
                    "INSERT INTO products(id,slug,title,description,category_id,price_cents,preview_filename,payhip_url,formats,includes_text,featured,published,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        a13_product_id, "a13-quality-probe-wallpaper-pack", "A1.3 Quality Probe Wallpaper Pack",
                        "A complete quality-gate test wallpaper pack.", a13_category_id, 399,
                        a13_preview_name, "https://payhip.com/buy?link=A13TEST",
                        mod.STANDARD_WALLPAPER_PACK_FORMATS, mod.STANDARD_WALLPAPER_PACK_INCLUDES_TEXT,
                        0, 0, a13_now, a13_now,
                    ),
                )
                con.commit()
                row = con.execute("SELECT * FROM products WHERE id=?", (a13_product_id,)).fetchone()
                report = mod._product_quality_report(con, row)
                if report["blockers"]:
                    fail(f"A1.3 complete listing unexpectedly has blockers: {report['blockers']}")
                if not report["requires_customer_file_confirmation"] or not report["ready_after_confirmation"]:
                    fail("A1.3 did not require manual file confirmation when retained A1.2 evidence was absent")
                if not report["meta_title"] or not report["meta_description"] or not report["canonical_url"].endswith("/product/a13-quality-probe-wallpaper-pack"):
                    fail("A1.3 generated SEO/meta review is incomplete")
            finally:
                con.close()

            a13_get = safe_client.get(f"/admin/product/{a13_product_id}/quality")
            a13_html = a13_get.get_data(as_text=True)
            if a13_get.status_code != 200 or "Product Quality &amp; Publish Gate" not in a13_html:
                fail("A1.3 quality gate did not render for authenticated admin")
            if "Ready after file confirmation" not in a13_html or "Generated SEO preview" not in a13_html:
                fail("A1.3 quality gate did not show file-confirmation/meta state")

            with safe_client.session_transaction() as sess:
                a13_csrf = str(sess.get("csrf_token") or "")
            a13_blocked = safe_client.post(
                f"/admin/product/{a13_product_id}/quality",
                data={"csrf_token": a13_csrf, "action": "publish"},
                follow_redirects=False,
            )
            if a13_blocked.status_code != 200 or "Confirm the final Payhip customer download files before publishing." not in a13_blocked.get_data(as_text=True):
                fail("A1.3 published or redirected without required customer-file confirmation")
            con = sqlite3.connect(db)
            try:
                if int(con.execute("SELECT published FROM products WHERE id=?", (a13_product_id,)).fetchone()[0]) != 0:
                    fail("A1.3 gate published before file confirmation")
            finally:
                con.close()

            a13_publish = safe_client.post(
                f"/admin/product/{a13_product_id}/quality",
                data={"csrf_token": a13_csrf, "action": "publish", "confirm_customer_files": "on"},
                follow_redirects=False,
            )
            if a13_publish.status_code != 302:
                fail(f"A1.3 confirmed publish failed: {a13_publish.status_code}")
            con = sqlite3.connect(db)
            try:
                if int(con.execute("SELECT published FROM products WHERE id=?", (a13_product_id,)).fetchone()[0]) != 1:
                    fail("A1.3 confirmed quality-gate publish did not update the intended draft")
                con.execute("DELETE FROM products WHERE id=?", (a13_product_id,))
                con.execute("DELETE FROM categories WHERE id=?", (a13_category_id,))
                con.commit()
            finally:
                con.close()
            if a13_preview_path:
                try:
                    a13_preview_path.unlink()
                except FileNotFoundError:
                    pass
            say("A1.3 blocker-free checklist + explicit file confirmation + safe publish behavior: PASSED")
        if prodrow:
            auth = mod.app.test_client()
            tok = get_csrf(auth)
            login = auth.post(
                "/admin/login",
                data={"password": password, "csrf_token": tok},
                follow_redirects=False,
            )
            if login.status_code != 302:
                fail("Could not authenticate for edit-template render test")
            if auth.get(f"/admin/product/{prodrow[0]}/edit").status_code != 200:
                fail("Admin edit template render failed")
        say("Template route rendering: PASSED")

        failroot = Path(td) / "outdated"
        copy_test_root(app_root, failroot)
        con = sqlite3.connect(failroot / "data" / "laifudreams.db")
        try:
            con.execute("DELETE FROM schema_migrations WHERE version=2")
            con.commit()
        finally:
            con.close()
        try:
            import_app(failroot, "outdated")
        except RuntimeError as exc:
            if "schema" not in str(exc).lower() and "migration" not in str(exc).lower():
                fail(f"Outdated-schema import failed for unexpected reason: {exc}")
        else:
            fail("Outdated schema did not fail closed during app import")
        say("Outdated schema fail-closed behavior: PASSED")


S6_INFORMATIONAL_PATHS = ("/about", "/faq", "/license", "/privacy", "/terms", "/contact")


class S6HeadParser(S1HeadParser):
    def __init__(self):
        super().__init__()
        self.titles = []
        self._title = None

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if tag.lower() == "title":
            self._title = []

    def handle_data(self, data):
        super().handle_data(data)
        if self._title is not None:
            self._title.append(data)

    def handle_endtag(self, tag):
        super().handle_endtag(tag)
        if tag.lower() == "title" and self._title is not None:
            self.titles.append("".join(self._title).strip())
            self._title = None


def validate_s6_metadata(body, path):
    parser = S6HeadParser()
    parser.feed(body)
    canonical = "https://laifudreams.com" + path
    def meta(attr, key):
        values = [x.get("content", "").strip() for x in parser.metas if x.get(attr) == key]
        if len(values) != 1 or not values[0]:
            fail(f"S6 {path}: expected one nonempty {key}")
        return values[0]
    if len(parser.titles) != 1 or not parser.titles[0]:
        fail(f"S6 {path}: expected one page title")
    title = parser.titles[0]
    description = meta("name", "description")
    if "LaifuDreams" not in title or len(title) > 70:
        fail(f"S6 {path}: title missing brand or unexpectedly long")
    if not 80 <= len(description) <= 170 or "Beautiful wallpapers, downloadable art, printables and visual packs" in description:
        fail(f"S6 {path}: description fell back to generic/empty metadata")
    canonicals = [x.get("href") for x in parser.links if "canonical" in x.get("rel", "").split()]
    if canonicals != [canonical] or meta("property", "og:url") != canonical:
        fail(f"S6 {path}: canonical/OG URL mismatch")
    for attr, key, expected in (
        ("property", "og:title", title), ("name", "twitter:title", title),
        ("property", "og:description", description), ("name", "twitter:description", description),
        ("name", "twitter:card", "summary_large_image"),
        ("property", "og:image", "https://laifudreams.com/static/brand/laifudreams-social-preview.png"),
        ("name", "twitter:image", "https://laifudreams.com/static/brand/laifudreams-social-preview.png"),
    ):
        if meta(attr, key) != expected:
            fail(f"S6 {path}: {key} differs from page metadata")
    for x in parser.metas:
        if x.get("name", "").lower() in ("robots", "googlebot"):
            directives = {t.strip().lower() for t in x.get("content", "").split(",")}
            if directives & {"noindex", "none"}:
                fail(f"S6 {path}: informational page excluded from indexing")
    return title, description


def s6_metadata_checks(mod, client):
    pairs = []
    for path in S6_INFORMATIONAL_PATHS:
        response = client.get(path + "?utm_source=s6-verifier")
        if response.status_code != 200:
            fail(f"S6 {path} failed to render")
        pairs.append(validate_s6_metadata(response.get_data(as_text=True), path))
    if len({p[0] for p in pairs}) != 6 or len({p[1] for p in pairs}) != 6:
        fail("S6 informational titles/descriptions are not all unique")

    # Both form-error paths must retain the Contact metadata; no submission
    # is stored by either of these deliberately invalid requests.
    csrf = get_csrf(client, "/contact")
    for guard in ("invalid", mod._contact_form_guard(int(time.time()) - 3)):
        response = client.post("/contact", data={"csrf_token": csrf, "form_guard": guard, "request_type": "support"})
        if response.status_code != 400:
            fail("S6 expected Contact validation error")
        validate_s6_metadata(response.get_data(as_text=True), "/contact")
    good = client.get("/about").get_data(as_text=True)
    for broken in (
        good.replace('name="description"', 'name="missing-description"', 1),
        good.replace('property="og:url"', 'property="missing-og-url"', 1),
        good.replace('name="twitter:description"', 'name="missing-twitter-description"', 1),
    ):
        try:
            validate_s6_metadata(broken, "/about")
        except RuntimeError:
            pass
        else:
            fail("S6 verifier accepted missing metadata")
    say("S6 unique page metadata + OG/Twitter parity + clean canonicals + Contact error paths: PASSED")


def s5_health_suite(app_root: Path) -> None:
    from PIL import Image
    from unittest.mock import patch
    with tempfile.TemporaryDirectory(prefix="laifudreams-s5-") as td:
        root = copy_test_root(app_root, Path(td) / "app")
        db_path = root / "data/laifudreams.db"
        con = sqlite3.connect(db_path)
        try:
            for name, in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                if name != "schema_migrations" and not name.startswith("sqlite_"):
                    con.execute('DELETE FROM "' + name.replace('"', '""') + '"')
            con.executemany("INSERT INTO categories(id,slug,name,description,sort_order,visible) VALUES(?,?,?,?,?,?)", [
                (1, "dogs", "Dogs", "Dog wallpaper collections for your screens.", 1, 1),
                (2, "empty", "Empty", "An empty category for verification.", 2, 1),
                (3, "hidden", "Hidden", "Hidden category.", 3, 0),
            ])
            for i in range(1, 26):
                con.execute("INSERT INTO products(id,slug,title,description,category_id,price_cents,preview_filename,payhip_url,published,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)", (i,f"test-pack-{i}",f"Test Pack {i}",f"Unique wallpaper pack number {i} for all of your favorite screens.",1,499,"s5-probe.png","https://payhip.com/b/test",1,"2026-09-28T00:00:00Z","2026-09-28T00:00:00Z"))
            con.execute("INSERT INTO products(id,slug,title,published,created_at,updated_at) VALUES(99,'draft','Draft',0,'2026-09-28','2026-09-28')")
            con.execute("INSERT INTO product_slug_history(old_slug,product_id,created_at) VALUES('old-pack',1,'2026-09-28')")
            con.commit()
        finally:
            con.close()
        for rel in ("products/s5-probe.png", "brand/laifudreams-social-preview.png"):
            target = root / "static" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (24, 24), "#ccccee").save(target)
        mod = import_app(root, "s5")
        client = mod.app.test_client()
        unauthorized = client.get("/admin/seo")
        assert unauthorized.status_code == 302 and unauthorized.headers["Location"].startswith("/admin/login?next="), "S5 authorization missing"
        with client.session_transaction() as sess:
            sess["laifudreams_admin"] = True
        before = sha256(db_path)
        # The checker must not make any outbound connections, even when content
        # contains hostile image URLs. Local Flask routing needs no sockets.
        with patch("socket.create_connection", side_effect=AssertionError("S5 attempted network access")):
            response = client.get("/admin/seo", headers={"CF-Connecting-IP":"203.0.113.9", "CF-Ray":"s5-probe"})
            assert response.status_code == 200 and b"SEO Health" in response.data
            assert "no-store" in response.headers.get("Cache-Control", "")
            assert b'content="noindex,nofollow"' in response.data
            with mod.app.test_request_context("/admin/seo"):
                report = mod._seo_health_report()
        assert sha256(db_path) == before, "S5 changed database bytes/analytics"
        assert report["counts"]["error"] == 0, report
        assert report["published"] == 25 and report["drafts"] == 1
        for path in S6_INFORMATIONAL_PATHS:
            assert any(r["path"] == path and r["status"] == "pass" for r in report["rows"]), path
        s6_metadata_checks(mod, client)
        assert any(r["label"] == "Empty" and r["status"] == "warning" for r in report["rows"])
        assert any(r["path"] == "/shop?page=2" and r["status"] == "pass" for r in report["rows"])
        assert any(r["label"] == "Sitemap coverage" and r["status"] == "pass" for r in report["rows"])
        assert any(r["path"] == "/product/old-pack" and r["status"] == "pass" for r in report["rows"])
        assert not any(r["path"] in ("/product/draft", "/category/hidden") for r in report["rows"])
        say("S5 authenticated report + no-store/noindex + DB/analytics immutability: PASSED")

        good = client.get("/product/test-pack-1").get_data(as_text=True)
        canonical = "https://laifudreams.com/product/test-pack-1"
        def errors(body, headers=None):
            return mod._seo_check_html(body, canonical, True, "product", headers or {}, {})[0]
        assert not errors(good), errors(good)
        for body in (
            good.replace('<title>', '<title></title><title>', 1),
            good.replace('rel="canonical"', 'rel="not-canonical"', 1),
            good.replace('</head>', '<meta name="robots" content="noindex,follow"></head>', 1),
            good.replace('type="application/ld+json">', 'type="application/ld+json">BROKEN', 1),
            good.replace('name="description"', 'name="missing-description"', 1),
        ):
            assert any(level == "error" for level, _ in errors(body)), "S5 missed broken rendered SEO"
        assert any(level == "error" for level, _ in errors(good, {"X-Robots-Tag":"noindex"}))
        assert mod._seo_image_issue("/static/products/missing.png")[0] == "error"
        assert mod._seo_image_issue("/static/%2e%2e/data/SECRET_KEY")[0] == "error"
        assert mod._seo_image_issue("http://127.0.0.1/private")[0] == "warning"
        assert mod._seo_image_issue("https://evil.example/image.png")[0] == "warning"
        corrupt = root / "static/products/corrupt.png"
        corrupt.write_text("not an image")
        assert mod._seo_image_issue("/static/products/corrupt.png")[0] == "error"
        outside = root / "data/outside.png"
        Image.new("RGB", (2,2)).save(outside)
        (root / "static/products/escape.png").symlink_to(outside)
        assert mod._seo_image_issue("/static/products/escape.png")[0] == "error"
        say("S5 malformed metadata/JSON-LD, accidental noindex, missing/corrupt images + path containment: PASSED")

        original = mod.app.view_functions["sitemap"]
        try:
            mod.app.view_functions["sitemap"] = lambda: ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://laifudreams.com/product/draft</loc></url></urlset>', 200)
            with mod.app.test_request_context("/admin/seo"):
                broken = mod._seo_health_report()
            assert any(r["label"] == "Sitemap coverage" and r["status"] == "error" for r in broken["rows"])
        finally:
            mod.app.view_functions["sitemap"] = original
        original_product = mod.app.view_functions["product"]
        try:
            mod.app.view_functions["product"] = lambda slug: ("bad redirect", 302) if slug == "old-pack" else original_product(slug)
            with mod.app.test_request_context("/admin/seo"):
                broken = mod._seo_health_report()
            assert any(r["path"] == "/product/old-pack" and r["status"] == "error" for r in broken["rows"])
        finally:
            mod.app.view_functions["product"] = original_product
        old_size = mod.SEO_HEALTH_BATCH_SIZE
        try:
            mod.SEO_HEALTH_BATCH_SIZE = 2
            with mod.app.test_request_context("/admin/seo"):
                batch = mod._seo_health_report(2)
            assert batch["batch"] == 2 and batch["batches"] == 14
            assert any(r["path"] == "/product/test-pack-1" for r in batch["rows"])
            assert not any(r["path"] == "/product/test-pack-3" for r in batch["rows"])
        finally:
            mod.SEO_HEALTH_BATCH_SIZE = old_size
        old_budget = mod.SEO_HEALTH_SECONDS
        try:
            mod.SEO_HEALTH_SECONDS = -1
            with mod.app.test_request_context("/admin/seo"):
                capped = mod._seo_health_report()
            assert any(r["label"] == "Time limit" and r["status"] == "warning" for r in capped["rows"])
        finally:
            mod.SEO_HEALTH_SECONDS = old_budget
        con = sqlite3.connect(db_path)
        con.execute("UPDATE products SET title=? WHERE id=1", ('<script>alert("S5")</script>',))
        con.commit(); con.close()
        response = client.get("/admin/seo?batch=bad")
        assert response.status_code == 200
        assert b'<script>alert("S5")</script>' not in response.data
        assert b'&lt;script&gt;' in response.data
        say("S5 sitemap/redirect fault detection + bounded batches + incomplete-scan warning + escaped findings: PASSED")


def r13_backup_restore_contract(app_root: Path) -> None:
    backup = (app_root / "scripts" / "backup_laifudreams.sh").read_text(encoding="utf-8")
    restore = (app_root / "scripts" / "restore_laifudreams_test.sh").read_text(encoding="utf-8")
    if '"format": 2' not in backup or '"schema_migrations": schema_migrations' not in backup:
        fail("R1.3 backup manifest v2/schema-history contract missing")
    forbidden = 'live_products_count != product_rows or live_categories_count != category_rows'
    if forbidden in restore:
        fail("R1.3 restore drill still compares live row counts to an older backup")
    required = [
        'live-before.json',
        'Restored application public smoke: PASSED',
        'Live catalog/previews unchanged during drill: VERIFIED',
        'rsync -a --exclude=',
    ]
    for token in required:
        if token not in restore:
            fail(f"R1.3 restore contract missing: {token}")
    say("R1.3 backup manifest + isolated restore/app-smoke contract: PASSED")


def r14_offsite_recovery_contract(app_root: Path) -> None:
    offsite = app_root / "scripts" / "offsite_backup_laifudreams.sh"
    ready = app_root / "scripts" / "recovery_readiness_laifudreams.sh"
    if not offsite.is_file():
        fail("R1.4 off-site backup script missing")
    if not ready.is_file():
        fail("R1.4 recovery readiness script missing")
    offsite_text = offsite.read_text(encoding="utf-8")
    ready_text = ready.read_text(encoding="utf-8")
    for token in (
        "offsite-root.txt",
        "Off-site copy verification: PASSED",
        "export_source.sh",
        "Off-site source export verification: PASSED",
        "RECOVERY_README.txt",
    ):
        if token not in offsite_text:
            fail(f"R1.4 off-site contract missing: {token}")
    for token in (
        "Live DB integrity/WAL/schema v11: PASSED",
        "Latest off-site backup verified/fresh",
        "Off-site sanitized source export verified/fresh",
        "Restore drill recency/artifacts",
    ):
        if token not in ready_text:
            fail(f"R1.4 readiness contract missing: {token}")
    if not (app_root / "source-export-policy.json").is_file():
        fail("R1.4 requires source-export-policy.json")
    if not (app_root / "scripts" / "export_source.sh").is_file():
        fail("R1.4 requires safe source exporter")
    say("R1.4 off-site backup + sanitized-source recovery contract: PASSED")


def r15_audit_cleanup_contract(app_root: Path) -> None:
    app_text = (app_root / "app.py").read_text(encoding="utf-8")
    base_text = (app_root / "templates" / "base.html").read_text(encoding="utf-8")
    cat_text = (app_root / "templates" / "category.html").read_text(encoding="utf-8")
    product_text = (app_root / "templates" / "product.html").read_text(encoding="utf-8")

    for token in (
        'def _purpose_secret(purpose: str)',
        '_purpose_secret("analytics-visitor")',
        '_purpose_secret("payhip-outbound")',
        '_purpose_secret("admin-login-client")',
        '_purpose_secret("contact-client")',
        '_purpose_secret("contact-form")',
        '_purpose_secret("payhip-import")',
        '_purpose_secret("payhip-import-cover")',
        'Strict-Transport-Security", "max-age=31536000',
        '"preview_missing": preview_missing',
        'automatic cover import should fail closed',
    ):
        if token not in app_text:
            fail(f"R1.5 app hardening contract missing: {token}")

    direct = [line for line in app_text.splitlines() if 'app.config["SECRET_KEY"]' in line]
    if direct != ['    root = str(app.config["SECRET_KEY"]).encode("utf-8")']:
        fail(f"R1.5 root secret is used outside purpose-key derivation: {direct!r}")
    if 'app.secret_key' in app_text:
        fail("R1.5 found a direct app.secret_key use outside session handling")

    for label, body in (("base", base_text), ("category", cat_text), ("product", product_text)):
        if "https://laifudreams.com" in body:
            fail(f"R1.5 {label} template still hardcodes the public site URL")
        if "public_url(" not in body:
            fail(f"R1.5 {label} template does not derive structured-data URLs with public_url()")

    say("R1.5 purpose keys + JSON-LD URL + missing-preview + HSTS/Payhip dependency contract: PASSED")


def dependency_health(app_root: Path) -> None:
    say("=== DEPENDENCY HEALTH ===")
    cp = subprocess.run(
        [sys.executable, "-m", "pip", "check"],
        text=True,
        capture_output=True,
    )
    if cp.returncode != 0:
        fail("pip check failed: " + (cp.stdout + cp.stderr).strip())
    for name in ("requirements.txt", "requirements.lock.txt", "dependency-snapshot.json"):
        if not (app_root / name).is_file():
            fail(f"I4 dependency file missing: {name}")
    try:
        json.loads((app_root / "dependency-snapshot.json").read_text(encoding="utf-8"))
    except Exception as exc:
        fail(f"dependency-snapshot.json invalid: {exc}")
    say("pip check + I4 dependency artifacts: PASSED")


def a14_workflow_suite(app_root: Path) -> None:
    say("=== A1.4 ISOLATED GUIDED WORKFLOW ===")
    with tempfile.TemporaryDirectory(prefix="laifudreams-a14-") as td:
        root = copy_test_root(app_root, Path(td) / "app")
        mod = import_app(root, "a14")
        mod.app.config["TESTING"] = True
        client = mod.app.test_client()
        anonymous = mod.app.test_client()
        assert anonymous.get("/admin/pack-workflow").status_code == 302
        anonymous_csrf = get_csrf(anonymous)
        assert anonymous.post("/admin/pack-workflow?step=start", data={"csrf_token": anonymous_csrf, "action": "create"}).status_code == 302
        client.get("/admin/login")
        with client.session_transaction() as sess:
            sess["laifudreams_admin"] = True
            csrf = sess["csrf_token"]
        assert client.post("/admin/pack-workflow?step=start", data={"action": "create"}).status_code == 400
        assert client.get("/admin/pack-workflow?step=invalid").status_code == 400
        db = root / "data/laifudreams.db"
        with sqlite3.connect(db) as con:
            con.row_factory = sqlite3.Row
            category = con.execute("SELECT id FROM categories WHERE slug='animals'").fetchone()[0]
            bundle_category = con.execute("SELECT id FROM categories WHERE slug='bundles'").fetchone()[0]
            count_before = con.execute("SELECT COUNT(*) FROM products").fetchone()[0]
            existing_before = con.execute("SELECT * FROM products ORDER BY id").fetchall()
        start = client.get("/admin/pack-workflow?step=start")
        assert start.status_code == 200
        assert "Create &amp; Continue" in start.get_data(as_text=True)
        create = {"csrf_token": csrf, "action": "create", "title": "A14 Dalmatian Dreams",
                  "subject": "Dalmatian", "price": "3.99", "category_id": str(category),
                  "product_kind": "pack", "published": "on", "confirm_incomplete_publish": "on"}
        result = client.post("/admin/pack-workflow?step=start", data=create)
        assert result.status_code == 302 and "step=assets" in result.location
        with sqlite3.connect(db) as con:
            con.row_factory = sqlite3.Row
            product = con.execute("SELECT * FROM products WHERE title=?", (create["title"],)).fetchone()
            product_id = product["id"]
            assert product["published"] == 0 and product["price_cents"] == 399
            assert product["includes_text"] == mod.STANDARD_WALLPAPER_PACK_INCLUDES_TEXT
            assert con.execute("SELECT * FROM products WHERE id<>? ORDER BY id", (product_id,)).fetchall() == existing_before
        assert client.get(result.location).status_code == 200
        assert "4096 × 4096 PNG" in client.get(result.location).get_data(as_text=True)
        assert client.post("/admin/pack-workflow?step=start", data=create).status_code == 200
        for override in ({"category_id": "99999999"}, {"price": "-1"}, {"product_kind": "bogus"}):
            bad = dict(create, title="A14 Invalid " + str(override), **override)
            assert client.post("/admin/pack-workflow?step=start", data=bad).status_code == 200
        with sqlite3.connect(db) as con:
            assert con.execute("SELECT COUNT(*) FROM products").fetchone()[0] == count_before + 1
        with client.session_transaction() as sess:
            assert sess["working_pack_product_id"] == product_id
        legacy_builder = client.get("/admin/wallpaper-builder").get_data(as_text=True)
        assert f'value="{product_id}" selected' in legacy_builder
        assert "A14 Dalmatian Dreams" in client.get("/admin").get_data(as_text=True)

        # Another tab switches the session; an old form still saves its own pack.
        second = dict(create, title="A14 Other Dreams", subject="Other")
        assert client.post("/admin/pack-workflow?step=start", data=second).status_code == 302
        with client.session_transaction() as sess:
            second_id = sess["working_pack_product_id"]
        content = {"csrf_token": csrf, "product_id": str(product_id), "title": create["title"],
                   "description": "Recognizable Dalmatian wallpaper artwork.", "category_id": str(category),
                   "price": "3.99", "formats": mod.STANDARD_WALLPAPER_PACK_FORMATS,
                   "includes_text": mod.STANDARD_WALLPAPER_PACK_INCLUDES_TEXT,
                   "payhip_url": "https://payhip.com/b/A14TEST", "published": "on",
                   "confirm_incomplete_publish": "on"}
        cover = BytesIO()
        Image.new("RGB", (240, 240), (230, 220, 200)).save(cover, "PNG")
        cover.seek(0)
        content["preview"] = (cover, "cover.png")
        assert client.post(f"/admin/pack-workflow?step=content&product_id={product_id}", data=content).status_code == 302
        content.pop("preview")
        with sqlite3.connect(db) as con:
            assert con.execute("SELECT published FROM products WHERE id=?", (product_id,)).fetchone()[0] == 0
            assert con.execute("SELECT description FROM products WHERE id=?", (second_id,)).fetchone()[0] != content["description"]
        mismatch = dict(content, product_id=str(second_id))
        assert client.post(f"/admin/pack-workflow?step=content&product_id={product_id}", data=mismatch).status_code == 400
        assert client.post("/admin/pack-workflow?step=content", data={"csrf_token": csrf}).status_code == 404

        # Real recommended PNG goes through the unchanged A1.2 generator.
        artwork = BytesIO()
        Image.new("RGB", (4096, 4096), (235, 230, 220)).save(artwork, "PNG")
        artwork.seek(0)
        generated = client.post(f"/admin/pack-workflow?step=assets&product_id={product_id}", data={
            "csrf_token": csrf, "product_id": str(product_id), "crop_focus": "center",
            "artwork_master": (artwork, "master.png")})
        assert generated.status_code == 302
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(generated.location).query)
        token = query["build"][0]
        manifest = mod._wallpaper_read_manifest(token)
        assert manifest["complete"] and manifest["source_format"] == "PNG"
        assert not any("Recommended LaifuDreams master" in x for x in manifest["warnings"])
        assert mod._pack_verified_build(manifest)
        assert anonymous.get(f"/admin/wallpaper-builder/build/{token}/download").status_code == 302
        assert client.get(f"/admin/pack-workflow?step=assets&product_id={second_id}&build={token}").status_code == 404
        resumed = client.get(f"/admin/pack-workflow?step=assets&product_id={product_id}")
        assert token in resumed.get_data(as_text=True) and "Continue to Quality Check" in resumed.get_data(as_text=True)

        quality_url = f"/admin/pack-workflow?step=quality&product_id={product_id}"
        def review_fields():
            response = client.get(quality_url)
            body = response.get_data(as_text=True)
            assert response.status_code == 200 and "Ready to Publish" in body
            fingerprint = re.search(r'name="review_fingerprint" value="([a-f0-9]{64})"', body)
            assert fingerprint, body[-2500:]
            return {"csrf_token": csrf, "product_id": str(product_id), "action": "publish",
                    "build_token": token, "review_fingerprint": fingerprint.group(1)}
        approval = review_fields()
        # A same-size output changed after review must invalidate ZIP evidence.
        output = mod._wallpaper_build_dir(token) / "outputs" / manifest["outputs"][0]["filename"]
        original_bytes = output.read_bytes()
        Image.new("RGB", (1290, 2796), (10, 20, 30)).save(output, "JPEG")
        assert mod._pack_verified_build(manifest) is None
        corrupted = client.post(quality_url, data=dict(approval, confirm_customer_files="on"))
        assert "incomplete or its files no longer match" in corrupted.get_data(as_text=True)
        output.write_bytes(original_bytes)

        # Newer incomplete work must not fall back to an older good build.
        newer_token = "f" * 32
        newer_dir = mod._wallpaper_build_dir(newer_token)
        newer_dir.mkdir()
        newer = dict(manifest, token=newer_token, complete=False, output_count=4)
        (newer_dir / "manifest.json").write_text(json.dumps(newer))
        blocked = client.post(quality_url, data=dict(approval, confirm_customer_files="on"))
        assert "incomplete or its files no longer match" in blocked.get_data(as_text=True)
        shutil.rmtree(newer_dir)

        # Review is also stale if listing fields change between GET and publish.
        approval = review_fields()
        with sqlite3.connect(db) as con:
            con.execute("UPDATE products SET description=? WHERE id=?", ("A changed listing story.", product_id))
        stale = client.post(quality_url, data=approval)
        assert "listing or working build changed" in stale.get_data(as_text=True)
        with sqlite3.connect(db) as con:
            assert con.execute("SELECT published FROM products WHERE id=?", (product_id,)).fetchone()[0] == 0
        assert client.post(quality_url, data=review_fields()).status_code == 302
        with sqlite3.connect(db) as con:
            assert con.execute("SELECT published FROM products WHERE id=?", (product_id,)).fetchone()[0] == 1
            assert con.execute("SELECT published FROM products WHERE id=?", (second_id,)).fetchone()[0] == 0

        # Bundle drafts retain their separate catalog semantics and quality gate.
        bundle = dict(create, title="A14 Bundle", product_kind="bundle", category_id=str(bundle_category))
        bundle_result = client.post("/admin/pack-workflow?step=start", data=bundle)
        assert bundle_result.status_code == 302 and "step=content" in bundle_result.location
        with client.session_transaction() as sess:
            bundle_id = sess["working_pack_product_id"]
        with sqlite3.connect(db) as con:
            row = con.execute("SELECT includes_text,published FROM products WHERE id=?", (bundle_id,)).fetchone()
            assert row[1] == 0 and row[0] != mod.STANDARD_WALLPAPER_PACK_INCLUDES_TEXT
        assert "Assign at least two products" in client.get(f"/admin/pack-workflow?step=quality&product_id={bundle_id}").get_data(as_text=True)
        with sqlite3.connect(db) as con:
            con.execute("DELETE FROM products WHERE id=?", (bundle_id,))
        deleted = client.get("/admin/pack-workflow")
        assert deleted.status_code == 302 and "step=start" in deleted.location
        assert client.post("/admin/pack-workflow?step=content", data=dict(content, product_id=str(bundle_id))).status_code == 404
        say("A1.4 inline drafts + session resume + tab-safe forms + 4096 PNG + exact ZIP evidence + stale-review publish guards + bundle semantics: PASSED")


def main() -> int:
    ap = argparse.ArgumentParser(description="LaifuDreams I5 static/smoke/security test harness")
    ap.add_argument(
        "--app-root",
        default=str(Path.home() / "Library/Application Support/LaifuDreams"),
    )
    ap.add_argument("--live-url", default="http://127.0.0.1:5071")
    ap.add_argument("--skip-live", action="store_true")
    args = ap.parse_args()

    app_root = Path(args.app_root).expanduser().resolve()
    if not (app_root / "app.py").is_file():
        fail(f"LaifuDreams app.py missing: {app_root}")

    say("========================================")
    say("LAIFUDREAMS I5 STATIC + SMOKE HARNESS")
    say("========================================")
    static_checks(app_root)
    r13_backup_restore_contract(app_root)
    r14_offsite_recovery_contract(app_root)
    r15_audit_cleanup_contract(app_root)
    readiness_checks(app_root)
    dependency_health(app_root)
    if not args.skip_live:
        live_smoke(app_root, args.live_url.rstrip("/"))
    else:
        say("=== LIVE NON-MUTATING HTTP SMOKE ===")
        say("SKIPPED by --skip-live")
    isolated_suite(app_root)
    s5_health_suite(app_root)
    a14_workflow_suite(app_root)
    say()
    say("========================================")
    say("I5 TEST HARNESS PASSED")
    say("========================================")
    say("Python/Jinja static checks:       PASSED")
    say("Schema version/history:           PASSED")
    say("Filesystem/DB readiness:          PASSED")
    say("Route authorization:              PASSED")
    say("CSRF rejection/acceptance:        PASSED")
    say("Login throttle:                   PASSED")
    say("U1 Contact & Requests:             PASSED")
    say("U2 Product slug redirects:          PASSED")
    say("U3 Category management:              PASSED")
    say("U4 Safer unpublish/delete:            PASSED")
    say("U5 Mobile product page:                 PASSED")
    say("U6 Mobile homepage:                     PASSED")
    say("U7 Footer/navigation:                    PASSED")
    say("U8 Catalog pagination:                    PASSED")
    say("B4 Catalog search/discovery:                PASSED")
    say("B5 Admin product workflow:                    PASSED")
    say("A1.1 Product Setup Assistant:                  PASSED")
    say("A1.2 Wallpaper Asset Builder:                   PASSED")
    say("A1.3 Product Quality & Publish Gate:              PASSED")
    say("S1 SEO identity/social metadata:             PASSED")
    say("S2 Product/Offer + breadcrumbs:                 PASSED")
    say("S3 Sitemap correctness:                            PASSED")
    say("S4 Indexing controls:                                  PASSED")
    say("S5 SEO Health + detection/security: PASSED")
    say("S6 unique informational metadata:  PASSED")
    say("Safe redirects:                   PASSED")
    say("Payhip URL safety:                PASSED")
    say("Security headers/request IDs:     " + ("SKIPPED" if args.skip_live else "PASSED"))
    say("Strict CSP + inline-content gate:  PASSED")
    say("Sitemap parse:                    " + ("SKIPPED" if args.skip_live else "PASSED"))
    say("Health/readiness:                 PASSED")
    say("Analytics maintenance:            PASSED")
    say("R1.3 backup/restore contract:      PASSED")
    say("R1.4 off-site recovery contract:    PASSED")
    say("R1.5 audit cleanup contract:         PASSED")
    say("Outdated-schema fail closed:      PASSED")
    say("Live POST/login mutations:        NONE")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"I5 TEST FAILURE: {exc}", file=sys.stderr, flush=True)
        raise SystemExit(1)
