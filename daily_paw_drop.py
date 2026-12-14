"""LaifuDreams Daily Paw Drop. Catalog reads use the storefront database."""
from contextlib import closing, contextmanager
from datetime import date, datetime, time, timedelta, timezone
from functools import wraps
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import sqlite3
import threading
from time import monotonic
import uuid
import zipfile
from xml.etree import ElementTree
from xml.parsers import expat
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

EASTERN = ZoneInfo("America/New_York")
SIZE = (1080, 2340)
PREVIEW = (320, 694)
PROMO = (1080, 1350)
IMAGES = {".jpg", ".jpeg", ".png", ".webp"}
MAX_BYTES = 40 * 1024 * 1024
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
PHONE = re.compile(r"(?:^|[-_ ])(?:phone|mobile|iphone|android|lock[-_ ]?screen|1290|1440|2796|3200)(?:$|[-_ .x])", re.I)
SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS editions (
 id INTEGER PRIMARY KEY, slug TEXT NOT NULL, revision TEXT NOT NULL,
 source TEXT NOT NULL, excluded INTEGER NOT NULL DEFAULT 0,
 rank INTEGER NOT NULL DEFAULT 1000
);
CREATE TABLE IF NOT EXISTS drops (
 day TEXT PRIMARY KEY, pet TEXT NOT NULL, product INTEGER NOT NULL, cycle INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS drop_cycle ON drops(cycle, pet);
CREATE TABLE IF NOT EXISTS totals (
 day TEXT NOT NULL, product INTEGER NOT NULL, downloads INTEGER NOT NULL,
 PRIMARY KEY(day, product)
);
"""


def pet_name(product):
    name = re.split(r"\s+(?:Dreams\b|Wallpaper\b|Solo Edition\b|Fluffy Edition\b)", product["title"], 1, re.I)[0]
    name = name.strip(" –—-!🐾")
    aliases = {
        "ragdoll": "Ragdoll Cat", "husky": "Siberian Husky",
        "golden retriever puppy": "Golden Retriever", "rottweiler puppy": "Rottweiler",
        "pitbull": "Pit Bull", "frenchie": "French Bulldog",
    }
    return aliases.get(name.casefold(), name)


def pet_key(product):
    return re.sub(r"[^a-z0-9]+", "", pet_name(product).casefold())


def clock(now=None):
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(EASTERN).date()
    deadline = datetime.combine(today + timedelta(days=1), time.min, EASTERN)
    return today, deadline


def read_art(source):
    path, member = source
    if member:
        with zipfile.ZipFile(path) as archive:
            info = archive.getinfo(member)
            if not 0 < info.file_size <= MAX_BYTES or info.flag_bits & 1:
                raise ValueError("Invalid or encrypted artwork entry.")
            with archive.open(info) as handle:
                data = handle.read(MAX_BYTES + 1)
        path = BytesIO(data)
    elif not 0 < path.stat().st_size <= MAX_BYTES:
        raise ValueError("Artwork must be under 40 MB.")
    with Image.open(path) as image:
        if image.format not in {"JPEG", "WEBP", "PNG"} or getattr(image, "is_animated", False):
            raise ValueError("Choose a single-frame JPG, PNG or WebP.")
        if min(image.size) < 850 or image.width * image.height > 45_000_000:
            raise ValueError("Choose artwork with at least 850 px on its short side, up to 45 megapixels.")
        oriented = ImageOps.exif_transpose(image)
        rgba = oriented.convert("RGBA")
        if rgba.getchannel("A").getbbox() is None:
            raise ValueError("Artwork contains no visible pixels.")
        canvas = Image.new("RGBA", rgba.size, "#f9edf6")
        canvas.alpha_composite(rgba)
        return canvas.convert("RGB")


def font(size, bold=False):
    name = "Arial Bold.ttf" if bold else "Arial.ttf"
    paths = ["/System/Library/Fonts/Supplemental/" + name, "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"]
    for path in paths:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def make_edition(source, name, directory, automatic=False):
    image = read_art(source)
    if automatic and not (image.height >= 1750 and 1.80 <= image.height / image.width <= 2.45):
        raise ValueError("An automatic edition needs a high-resolution portrait phone file.")
    fitted = ImageOps.contain(image, SIZE, Image.Resampling.LANCZOS)
    # Use soft edge color only where the phone artwork leaves space.
    backdrop = ImageOps.fit(image, (108, 234), Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(12))
    wallpaper = backdrop.resize(SIZE, Image.Resampling.BICUBIC)
    wallpaper.paste(fitted, ((SIZE[0] - fitted.width) // 2, (SIZE[1] - fitted.height) // 2))
    draw = ImageDraw.Draw(wallpaper)
    draw.rounded_rectangle((410, 2220, 670, 2278), 27, fill="#fff7fc")
    draw.text((540, 2248), "LaifuDreams", anchor="mm", font=font(31, True), fill="#473047")
    wallpaper.save(directory / "wallpaper.jpg", quality=91, optimize=True, subsampling=0)
    wallpaper.resize(PREVIEW, Image.Resampling.LANCZOS).save(directory / "preview.webp", quality=80, method=5)
    promo = Image.new("RGB", PROMO, "#f8e9f6")
    d = ImageDraw.Draw(promo)
    d.rounded_rectangle((45, 42, 1035, 1308), 52, fill="#fff9f4")
    d.text((540, 122), "Daily Paw Drop", anchor="mm", font=font(72, True), fill="#482c4f")
    label = name
    label_size = 57
    while label_size > 24 and d.textlength(label, font=font(label_size, True)) > 910:
        label_size -= 3
    d.text((540, 224), label, anchor="mm", font=font(label_size, True), fill="#482c4f")
    phone = wallpaper.resize((390, 845), Image.Resampling.LANCZOS)
    mask = Image.new("L", phone.size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, 389, 844), 40, fill=255)
    d.rounded_rectangle((333, 287, 747, 1156), 51, fill="#482c4f")
    promo.paste(phone, (345, 299), mask)
    d.text((540, 1207), "Free phone wallpaper today", anchor="mm", font=font(34, True), fill="#482c4f")
    d.text((540, 1260), "LaifuDreams.com", anchor="mm", font=font(30), fill="#634960")
    promo.save(directory / "promo.jpg", quality=87, optimize=True)


def valid_file(path, root):
    return path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root.resolve())


def archive_images(archive_path, trusted):
    try:
        with zipfile.ZipFile(archive_path) as archive:
            entries = archive.infolist()
            if len(entries) > 800:
                return []
            return [
                (archive_path, info.filename)
                for info in entries
                if not info.is_dir()
                and not any(part.startswith((".", "__MACOSX")) for part in Path(info.filename).parts)
                and Path(info.filename).suffix.lower() in IMAGES
                and (trusted or PHONE.search(Path(info.filename).stem))
                and 0 < info.file_size <= MAX_BYTES
            ]
    except (OSError, zipfile.BadZipFile):
        return []


# LD-STOREFRONT-V2: classify known pets, never assume an unknown animal is a dog.
SPECIES_PATTERN = {
    "cat": r"cats?|kittens?|ragdoll|maine coon|siamese|persian|british shorthair|american shorthair|bengal|tuxedo|tabby|calico|sphynx|scottish fold|russian blue|norwegian forest|abyssinian|birman|bombay|burmese|devon rex|oriental shorthair|savannah cat",
    "other": r"birds?|pigeons?|doves?|cockatiels?|budgies?|budgerigars?|lovebirds?|parrots?|parakeets?|macaws?|canar(?:y|ies)|finch(?:es)?|rabbits?|bunn(?:y|ies)|hamsters?|guinea pigs?|ferrets?|chinchillas?|hedgehogs?|gerbils?|rats?|mice|mouse|reptiles?|geckos?|turtles?|tortoises?|lizards?|snakes?|axolotls?|fish|goldfish|horses?|pon(?:y|ies)|ducks?|chickens?",
    "dog": r"dogs?|pupp(?:y|ies)|dachshund|beagle|bulldog|cane corso|chihuahua|retriever|german shepherd|mastiff|shiba inu|basset hound|husky|corgi|pit ?bull|shih tzu|pomeranian|labrador|rottweiler|poodle|dalmatian|cavalier|pointer|boston terrier|doberman|yorkshire|yorkie|australian shepherd|aussie|shetland sheepdog|sheltie|poochon|cockapoo|cavapoo|maltipoo|goldendoodle|labradoodle|bichon|spoodle|cavoodle|terrier|spaniel|collie|schnauzer|akita|samoyed|malamute|maltese|pug|boxer|papillon|great dane|doodle",
}
WEEKLY_SPECIES = ("dog", "cat", "dog", "dog", "dog", "cat", "other")
SPECIES_LABELS = {"dog": "Dog", "cat": "Cat", "other": "Bird or other pet", "unknown": "Unclassified pet"}


def pet_species(product):
    # Specific animal names win over a generic or mistaken category. Do not use
    # descriptions or keywords, which can mention unrelated animals.
    for value in (pet_name(product), str(product.get("slug") or ""),
                  str(product.get("category_slug") or "") + " " + str(product.get("category_name") or "")):
        value = re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()
        matches = [kind for kind, pattern in SPECIES_PATTERN.items()
                   if re.search(r"\b(?:" + pattern + r")\b", value)]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            return "unknown"
    return "unknown"


def choose(pool, history, day):
    """Prefer the day's species, then unseen pets and least-recent repeats.

    Today's published/manual assignment remains stable. A species with only one
    prepared pet can repeat across the week; no immediate repeat unless there is
    no alternative. A missing species never prevents a valid free drop.
    """
    current = history.get(day)
    if current:
        present = next((p for p in pool if p["id"] == current[1] and p["pet_key"] == current[0]), None)
        if present:
            return present, current[2]
    earlier = [(when, row) for when, row in history.items() if when <= day]
    last = max(earlier, default=(date.min, ("", 0, 1)))
    cycle = last[1][2]
    seen = {row[0] for when, row in earlier if row[2] == cycle}
    if all(p["pet_key"] in seen for p in pool):
        cycle += 1
        seen = set()
    previous = max(((when, row) for when, row in earlier if when < day),
                   default=(date.min, ("", 0, 1)))[1][0]
    candidates = [p for p in pool if p["pet_key"] != previous] or pool
    target = WEEKLY_SPECIES[day.weekday()]
    matching = [p for p in candidates if p.get("species") == target] if target else []
    candidates = matching or candidates
    last_used = {}
    for when, row in earlier:
        if when < day:
            last_used[row[0]] = max(when, last_used.get(row[0], date.min))
    # pool is already sorted by admin priority. Stable min preserves rank on ties.
    return min(candidates, key=lambda p: (p["pet_key"] in seen,
                                         last_used.get(p["pet_key"], date.min))), cycle


class PawDrop:
    def __init__(self, root, catalog_db, validate_payhip, state=None):
        self.root = root.resolve()
        self.data = self.root / "data"
        self.state = state or self.data / "daily-paw-drop"
        if self.state.is_symlink() or (state is None and not self.state.resolve().is_relative_to(self.root)):
            raise RuntimeError("Daily Paw Drop data must be kept in a private local directory.")
        self.catalog_db = catalog_db
        self.validate_payhip = validate_payhip
        self.sync_lock = threading.Lock()
        self.next_sync = 0

    def initialize(self):
        self.state.mkdir(parents=True, exist_ok=True, mode=0o700)
        (self.state / "editions").mkdir(exist_ok=True, mode=0o700)
        (self.state / "uploads").mkdir(exist_ok=True, mode=0o700)
        with self.store() as con:
            con.executescript(SCHEMA)

    @contextmanager
    def store(self, write=False):
        with closing(sqlite3.connect(self.state / "paw.sqlite3", timeout=4)) as con, con:
            con.row_factory = sqlite3.Row
            if write:
                con.execute("BEGIN IMMEDIATE")
            yield con

    def catalog(self):
        with self.catalog_db() as con:
            rows = con.execute("""
                SELECT p.*, c.slug AS category_slug, c.name AS category_name,
                       c.visible AS category_visible,
                       EXISTS(SELECT 1 FROM bundle_members b WHERE b.bundle_product_id=p.id) AS has_members
                FROM products p LEFT JOIN categories c ON c.id=p.category_id
                WHERE p.published=1 ORDER BY p.featured DESC, p.created_at DESC, p.id DESC
            """).fetchall()
        products = []
        for row in rows:
            p = dict(row)
            if not SLUG.fullmatch(p["slug"]) or p["price_cents"] <= 0 or not self.validate_payhip(p["payhip_url"]):
                continue
            p["bundle"] = bool(p["has_members"] or p["category_slug"] == "bundles" or re.search(r"\bbundle\b", p["title"], re.I))
            p["pack"] = not p["bundle"] and bool(
                re.search(r"wallpaper|\bphone\b|\b1440\b|\b1290\b", " ".join(str(p.get(k) or "") for k in ("title", "formats", "includes_text")), re.I)
            )
            category = " ".join(str(p.get(key) or "") for key in ("category_slug", "category_name"))
            p["species"] = pet_species(p)
            p["animal"] = p["pack"] and bool(re.search(
                r"\b(?:animals?|pets?|dogs?|cats?|birds?|reptiles?|wildlife|rabbits?|hamsters?|rodents?|small pets)\b", category, re.I
            ))
            p["pet_name"] = pet_name(p)
            p["pet_key"] = pet_key(p)
            products.append(p)
        return products

    def home_cards(self, catalog=None):
        if catalog is None:
            catalog = self.catalog()
        bundles = [p for p in catalog if p["bundle"]][:2]
        packs = sorted((p for p in catalog if p["pack"]), key=lambda p: p["id"])
        if len(packs) > 4:
            day, _ = clock()
            start = (day.toordinal() // 7 * 4) % len(packs)
            packs = (packs + packs)[start:start + 4]
        return bundles + packs

    def candidates(self, catalog, roots=()):
        """Inspect private pack metadata and package names. Never read customer assets."""
        result = {p["id"]: [] for p in catalog if p["animal"] and p["pet_key"]}
        by_id = {p["id"]: p for p in catalog if p["id"] in result}
        library = self.data / "wallpaper-library-private"
        with self.catalog_db() as con:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if {"wl_offers", "wl_files"} <= tables:
                linked = con.execute("""
                    SELECT o.product_id, f.id, f.filename
                    FROM wl_offers o JOIN wl_files f USING(product_key)
                    WHERE o.kind='pack' AND f.transaction_id=''
                """).fetchall()
                for product, file_id, filename in linked:
                    if product in result and re.fullmatch(r"[a-f0-9]{48}", file_id) and Path(filename).suffix.lower() == ".zip":
                        path = library / file_id
                        if valid_file(path, library):
                            result[product].extend(archive_images(path, trusted=True))
        builds = self.data / "wallpaper-builds"
        if builds.is_dir() and not builds.is_symlink():
            for manifest in sorted(builds.glob("*/manifest.json"), reverse=True):
                if not valid_file(manifest, builds) or manifest.stat().st_size > 100_000:
                    continue
                try:
                    meta = json.loads(manifest.read_text())
                    product = meta["product_id"]
                    if product not in result or meta.get("product_slug") != by_id[product]["slug"] or not meta.get("complete"):
                        continue
                    for info in meta["outputs"]:
                        if str(info.get("key", "")).startswith("phone-") and Path(info["filename"]).name == info["filename"]:
                            path = manifest.parent / "outputs" / info["filename"]
                            if valid_file(path, builds):
                                result[product].append((path, ""))
                except (OSError, ValueError, KeyError, TypeError):
                    continue
        # A loose file must be explicitly associated by product slug or pet-title prefix.
        tokens = {}
        for pid, p in by_id.items():
            for label in (p["slug"], p["title"], p["pet_name"]):
                key = re.sub(r"[^a-z0-9]+", "-", label.casefold()).strip("-")
                if key:
                    tokens.setdefault(key, set()).add(pid)
        for root in roots:
            root = Path(root).expanduser().resolve()
            if not root.is_dir():
                continue
            for path in root.rglob("*"):
                suffix = path.suffix.lower()
                if suffix not in IMAGES | {".zip"}:
                    continue
                if any(x.startswith(".") for x in path.relative_to(root).parts) or not valid_file(path, root):
                    continue
                normalized = re.sub(r"[^a-z0-9]+", "-", path.stem.casefold()).strip("-")
                matches = [(len(token), ids) for token, ids in tokens.items() if normalized == token or normalized.startswith(token + "-")]
                if not matches:
                    continue
                _, ids = max(matches, key=lambda match: match[0])
                if len(ids) == 1:
                    pid = next(iter(ids))
                    if suffix == ".zip":
                        result[pid].extend(archive_images(path, trusted=False))
                    elif PHONE.search(path.stem):
                        result[pid].append((path, ""))
        return {pid: list(dict.fromkeys(paths)) for pid, paths in result.items()}

    def asset(self, revision, name):
        if not re.fullmatch(r"[a-f0-9]{32}", revision):
            return None
        path = self.state / "editions" / revision / name
        return path if valid_file(path, self.state / "editions") else None

    def save_edition(self, product, source, label, automatic=False, expected=None):
        revision = uuid.uuid4().hex
        directory = self.state / "editions" / revision
        directory.mkdir(mode=0o700)
        keep = False
        try:
            make_edition(source, product["pet_name"], directory, automatic)
            with self.store(write=True) as con:
                previous = con.execute("SELECT revision FROM editions WHERE id=?", (product["id"],)).fetchone()
                if automatic and previous:
                    return False
                if expected is not None and (previous[0] if previous else "") != expected:
                    raise ValueError("This edition changed in another request. Refresh the page and retry.")
                initial_order = {"pigeon": 10, "dachshund": 20, "goldenretriever": 30, "ragdollcat": 40, "siberianhusky": 50}
                con.execute("""
                    INSERT INTO editions(id,slug,revision,source,rank) VALUES(?,?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET slug=excluded.slug, revision=excluded.revision, source=excluded.source
                """, (product["id"], product["slug"], revision, json.dumps(label), initial_order.get(product["pet_key"], 1000)))
            keep = True
            return True
        finally:
            if not keep:
                for asset in directory.iterdir():
                    asset.unlink()
                directory.rmdir()

    def sync(self, roots=()):
        catalog = self.catalog()
        with self.store() as con:
            existing = {r["id"] for r in con.execute("SELECT id FROM editions")}
        missing = [p for p in catalog if p["animal"] and p["pet_key"] and p["id"] not in existing]
        if not missing:
            return []
        candidates = self.candidates(catalog, roots)
        unresolved = []
        expected_errors = (OSError, ValueError, SyntaxError, Image.DecompressionBombError, zipfile.BadZipFile)
        for product in missing:
            files = candidates[product["id"]]
            files.sort(key=lambda source: (
                not bool(PHONE.search(Path(source[1] or source[0].name).stem)),
                "1290" not in (source[1] or source[0].name),
                str(source[1] or source[0].name).casefold(),
            ))
            for source in files:
                try:
                    self.save_edition(product, source, {"key": source_key(source)}, automatic=True)
                    break
                except expected_errors:
                    continue
            else:
                unresolved.append(product["pet_name"])
        return unresolved

    def roots(self):
        with self.store() as con:
            row = con.execute("SELECT value FROM settings WHERE key='roots'").fetchone()
        return tuple(json.loads(row[0])) if row else ()

    def pool(self, con, catalog):
        rows = {r["id"]: dict(r) for r in con.execute("SELECT * FROM editions WHERE excluded=0")}
        pool = []
        for p in catalog:
            row = rows.get(p["id"])
            if not (p["animal"] and p["pet_key"] and row and p["slug"] == row["slug"]):
                continue
            if self.asset(row["revision"], "wallpaper.jpg") and self.asset(row["revision"], "preview.webp"):
                pool.append({**p, "edition": row})
        return sorted(pool, key=lambda p: (p["edition"]["rank"], not p["featured"], p["id"]))

    def enabled(self, con):
        value = con.execute("SELECT value FROM settings WHERE key='enabled'").fetchone()
        return value is None or value[0] == "1"

    def schedule(self, catalog, day, forecast=0):
        # Fast path takes no write lock on ordinary storefront requests.
        with self.store() as con:
            if not self.enabled(con):
                return []
            pool = self.pool(con, catalog)
            if not pool:
                return []
            current = con.execute("SELECT product,pet FROM drops WHERE day=?", (day.isoformat(),)).fetchone()
            if current and not forecast:
                match = next((p for p in pool if p["id"] == current[0] and p["pet_key"] == current[1]), None)
                if match:
                    return [(day, match)]
        with self.store(write=True) as con:
            if not self.enabled(con):
                return []
            pool = self.pool(con, catalog)
            if not pool:
                return []
            history = {date.fromisoformat(r["day"]): (r["pet"], r["product"], r["cycle"])
                       for r in con.execute("SELECT * FROM drops WHERE day<=?", (day.isoformat(),))}
            # Advance consecutive dates even through quiet days. After a very long
            # outage, retain prior cycle history and restart daily evaluation near today.
            first = min(day, max(day - timedelta(days=366), max(history, default=day)))
            schedule = []
            for offset in range((day - first).days + forecast + 1):
                when = first + timedelta(days=offset)
                if when < day and when in history:
                    continue
                product, cycle = choose(pool, history, when)
                assignment = (product["pet_key"], product["id"], cycle)
                if when <= day and history.get(when) != assignment:
                    con.execute("INSERT OR REPLACE INTO drops VALUES(?,?,?,?)", (when.isoformat(), *assignment))
                history[when] = assignment
                if when >= day:
                    schedule.append((when, product))
            return schedule

    def override(self, catalog, day, pid):
        with self.store(write=True) as con:
            pool = self.pool(con, catalog)
            p = next((p for p in pool if p["id"] == pid), None)
            if not p:
                raise ValueError("Choose a prepared, included pet.")
            cycle = con.execute("SELECT cycle FROM drops WHERE day<=? ORDER BY day DESC LIMIT 1", (day.isoformat(),)).fetchone()
            con.execute("INSERT OR REPLACE INTO drops VALUES(?,?,?,?)", (day.isoformat(), p["pet_key"], pid, cycle[0] if cycle else 1))


def source_key(source):
    path, member = source
    return sha256((str(path) + "\0" + member).encode()).hexdigest()


GUIDE_SLUG = "print-your-pet-wallpapers"
GUIDE = {
    "title": "How to print pet wallpapers and make a DIY calendar",
    "summary": "Turn pet wallpaper art into a display print or monthly calendar. Get a free undated grid, choose the right file, and test your print size.",
    "label": "PRINTABLE PROJECTS",
    "minutes": "5 min",
}


def social_captions(p, url):
    name = p["pet_name"]
    tag = re.sub(r"[^a-zA-Z0-9]", "", name)
    tags = f"#LaifuDreams #DailyPawDrop #{tag} #FreeWallpaper"
    hook = f"🐾 Today’s Daily Paw Drop: {name}!"
    short = f"{hook}\nFree phone wallpaper today. See who drops next at midnight Eastern.\n{url}\n#DailyPawDrop #{tag}"
    return {
        "TikTok": f"{hook}\nA little upgrade for your lock screen 💕 Grab today’s free wallpaper through the link in our bio.\n{tags}",
        "Instagram": f"{hook}\nToday’s free {name} wallpaper is up! Find it through the link in our bio, and come back tomorrow for a new pet.\n{tags}",
        "Facebook": f"{hook}\n{short.split(chr(10), 1)[1]}",
        "Pinterest": f"Free {name} phone wallpaper | LaifuDreams\nSave today’s illustrated wallpaper for your lock screen. A new pet arrives at midnight Eastern.\n{url}\n{tags}",
        "YouTube Shorts": f"{name} Lock Screen Reveal 🐾 #Shorts\nGet today’s free wallpaper at LaifuDreams.com. A new pet drops every day.\n{tags}",
        "X": short,
        "Bluesky": short,
    }


SITEMAP_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


def sitemap_with_print_guide(data, guide_url):
    root = ElementTree.fromstring(data)
    if root.tag != SITEMAP_NS + "urlset":
        raise ValueError("The main sitemap is not an XML sitemap URL set.")
    if any(entry.findtext(SITEMAP_NS + "loc") == guide_url for entry in root.findall(SITEMAP_NS + "url")):
        return data
    parser = expat.ParserCreate()

    def find_closing_tag(name):
        nonlocal offset, root_name
        offset, root_name = parser.CurrentByteIndex, name

    offset, root_name = 0, ""
    # The final end event is the URL set. Keep the existing XML, including
    # image entries, namespace declarations, processing instructions and comments.
    parser.EndElementHandler = find_closing_tag
    parser.Parse(data, True)
    closing = ("</" + root_name).encode("ascii")
    if not data[offset:].startswith(closing):
        raise ValueError("The main sitemap must contain an explicit closing URL set tag.")
    prefix = root_name[:-len("urlset")]
    entry = f"<{prefix}url><{prefix}loc>{escape(guide_url)}</{prefix}loc></{prefix}url>\n".encode("utf-8")
    return data[:offset] + entry + data[offset:]


def register_print_guide_sitemap(app, public_url):
    rule = next((rule for rule in app.url_map.iter_rules() if rule.rule == "/sitemap.xml" and "GET" in rule.methods), None)
    if rule is None:
        raise ValueError("The main sitemap route is missing.")
    existing = app.view_functions[rule.endpoint]

    @wraps(existing)
    def with_print_guide(*args, **kwargs):
        response = app.make_response(existing(*args, **kwargs))
        if response.status_code != 200 or response.direct_passthrough:
            return response
        try:
            updated = sitemap_with_print_guide(response.get_data(), public_url("/guides/" + GUIDE_SLUG))
        except (ValueError, ElementTree.ParseError, expat.ExpatError):
            app.logger.warning("Daily Paw Drop could not extend the main sitemap.")
            return response
        if updated != response.get_data():
            response.set_data(updated)
            if "ETag" in response.headers:
                response.add_etag(overwrite=True)
        return response

    app.view_functions[rule.endpoint] = with_print_guide


def register(app, catalog_db, admin_required, validate_payhip, public_url):
    from flask import abort, flash, g, redirect, render_template, request, send_file, url_for

    paw = PawDrop(Path(app.root_path), catalog_db, validate_payhip)
    paw.initialize()
    asset_names = {"preview": "preview.webp", "download": "wallpaper.jpg", "promo": "promo.jpg"}

    def catalog():
        if "paw_catalog" not in g:
            g.paw_catalog = paw.catalog()
        return g.paw_catalog

    def refresh_in_background():
        if monotonic() < paw.next_sync:
            return
        if not paw.sync_lock.acquire(blocking=False):
            return
        paw.next_sync = monotonic() + 1800

        def refresh():
            try:
                paw.sync(paw.roots())
            except (OSError, sqlite3.Error, ValueError):
                app.logger.warning("Daily Paw Drop source refresh failed.")
            finally:
                paw.sync_lock.release()

        threading.Thread(target=refresh, name="laifu-paw-art-refresh", daemon=True).start()

    def current():
        if "paw_current" not in g:
            day, deadline = clock()
            g.paw_current = (day, deadline, paw.schedule(catalog(), day))
        return g.paw_current

    def home_cards():
        # Protect the preexisting cards if supplemental catalog selection is unavailable.
        try:
            return paw.home_cards(catalog())
        except (sqlite3.Error, ValueError):
            app.logger.warning("Daily Paw Drop homepage card selection failed.")
            return None

    @app.context_processor
    def paw_context():
        if request.endpoint not in {"home", "free_wallpapers", "daily_paw_drop_page"}:
            return {}
        refresh_in_background()
        try:
            day, deadline, schedule = current()
        except (OSError, sqlite3.Error, ValueError):
            app.logger.warning("Daily Paw Drop selection failed.")
            return {}
        if not schedule:
            return {}
        product = schedule[0][1]
        try:
            with paw.store() as con:
                ready_species = {p.get("species") for p in paw.pool(con, catalog())}
        except (OSError, sqlite3.Error, ValueError):
            ready_species = set()
        stamp = f"{day.isoformat()}-{product['id']}-{product['edition']['revision']}"
        return {"paw": {
            "name": product["pet_name"], "product_id": product["id"], "slug": product["slug"],
            "varied_species": {"dog", "cat", "other"}.issubset(ready_species),
            "stamp": stamp, "deadline": deadline.isoformat(),
            "share_url": public_url("/daily-paw-drop"), "day": day.isoformat(),
            "promo_url": public_url(url_for("daily_paw_asset", kind="promo", stamp=stamp)),
        }}

    app.jinja_env.globals["paw_home_cards"] = home_cards

    @app.route("/daily-paw-drop/<kind>/<stamp>")
    def daily_paw_asset(kind, stamp):
        if kind not in asset_names or len(stamp) > 80:
            abort(404)
        day, _, schedule = current()
        if not schedule:
            abort(404)
        p = schedule[0][1]
        revision = p["edition"]["revision"]
        if stamp != f"{day.isoformat()}-{p['id']}-{revision}":
            abort(404)
        path = paw.asset(revision, asset_names[kind])
        if not path:
            abort(404)
        response = send_file(
            path, mimetype="image/webp" if kind == "preview" else "image/jpeg",
            as_attachment=kind == "download", download_name=f"laifudreams-{p['slug']}-daily-paw-drop.jpg" if kind == "download" else path.name,
            conditional=False, etag=False, max_age=0,
        )
        response.headers["Cache-Control"] = "private, no-store, max-age=0"
        response.headers["X-Robots-Tag"] = "noindex, noimageindex"
        prefetch = "prefetch" in (request.headers.get("Sec-Purpose", "") + " " + request.headers.get("Purpose", "")).lower()
        if kind == "download" and request.method == "GET" and not prefetch:
            try:
                with paw.store(write=True) as con:
                    con.execute("""
                        INSERT INTO totals VALUES(?,?,1)
                        ON CONFLICT(day,product) DO UPDATE SET downloads=downloads+1
                    """, (day.isoformat(), p["id"]))
            except sqlite3.Error:
                app.logger.warning("Daily Paw Drop download count could not be updated.")
        return response

    @app.route("/admin/daily-paw-drop/art/<int:pid>/<kind>")
    @admin_required
    def daily_paw_admin_art(pid, kind):
        if kind not in {"preview", "promo"}:
            abort(404)
        with paw.store() as con:
            row = con.execute("SELECT revision FROM editions WHERE id=?", (pid,)).fetchone()
        path = paw.asset(row["revision"], asset_names[kind]) if row else None
        if not path:
            abort(404)
        response = send_file(path, as_attachment=kind == "promo", download_name=f"laifudreams-paw-drop-{pid}{path.suffix}",
                             conditional=False, etag=False, max_age=0)
        response.headers["X-Robots-Tag"] = "noindex, noimageindex"
        return response

    @app.route("/admin/daily-paw-drop", methods=["GET", "POST"])
    @admin_required
    def daily_paw_admin():
        from flask import current_app, session
        from hmac import compare_digest

        day, _ = clock()
        products = [p for p in catalog() if p["animal"] and p["pet_key"]]
        if request.method == "POST":
            # The storefront also enforces CSRF globally. Keep this explicit
            # for deployments with a different global before-request handler.
            supplied = request.form.get("csrf_token", "")
            if not supplied or not compare_digest(supplied, session.get("csrf_token", "")):
                abort(400)
            action = request.form.get("action")
            try:
                if action == "discover":
                    with paw.sync_lock:
                        missing = paw.sync(paw.roots())
                    flash(f"Catalog scanned. {len(missing)} packs still need a verified phone artwork source.")
                elif action == "enable":
                    with paw.store(write=True) as con:
                        con.execute("INSERT OR REPLACE INTO settings VALUES('enabled',?)", ("1" if request.form.get("enabled") == "1" else "0",))
                    flash("Daily Paw Drop settings saved.")
                else:
                    pid = request.form.get("product", type=int)
                    p = next((item for item in products if item["id"] == pid), None)
                    if p is None:
                        abort(404)
                    if action == "override":
                        paw.override(products, day, pid)
                        flash("Today's feature updated.")
                    elif action == "settings":
                        rank = request.form.get("rank", type=int)
                        if rank is None or not 0 <= rank <= 9999:
                            raise ValueError("Use a rotation priority from 0 to 9999.")
                        with paw.store(write=True) as con:
                            changed = con.execute("UPDATE editions SET excluded=?, rank=? WHERE id=?",
                                                  (int(request.form.get("excluded") == "1"), rank, pid)).rowcount
                        if not changed:
                            raise ValueError("Prepare this edition before setting its rotation priority.")
                        flash("Rotation settings saved.")
                    elif action == "prepare":
                        expected = request.form.get("revision", "")
                        upload = request.files.get("artwork")
                        if upload and upload.filename:
                            token = uuid.uuid4().hex
                            path = paw.state / "uploads" / token
                            with path.open("xb") as output:
                                output.write(upload.stream.read(MAX_BYTES + 1))
                            try:
                                paw.save_edition(p, (path, ""), {"upload": token}, expected=expected)
                            except BaseException:
                                path.unlink(missing_ok=True)
                                raise
                        else:
                            key = request.form.get("source", "")
                            with paw.store() as con:
                                row = con.execute("SELECT source FROM editions WHERE id=?", (pid,)).fetchone()
                            saved = json.loads(row[0]) if row else {}
                            available = paw.candidates(products, paw.roots())[pid]
                            if key:
                                chosen = next((s for s in available if source_key(s) == key), None)
                                info = {"key": key}
                            elif "upload" in saved and re.fullmatch(r"[a-f0-9]{32}", saved["upload"]):
                                path = paw.state / "uploads" / saved["upload"]
                                chosen = (path, "") if valid_file(path, paw.state / "uploads") else None
                                info = saved
                            else:
                                chosen = next((s for s in available if source_key(s) == saved.get("key")), None)
                                info = saved
                            if not chosen:
                                raise ValueError("Choose a discovered source or upload display-ready artwork.")
                            paw.save_edition(p, chosen, info, expected=expected)
                        flash("Free edition generated. Preview it before sharing.")
                    else:
                        abort(400)
            except (ValueError, SyntaxError, Image.DecompressionBombError, zipfile.BadZipFile):
                flash("Could not save. Check the selected source, image dimensions, or rotation settings.")
            except (OSError, sqlite3.Error):
                current_app.logger.warning("Daily Paw Drop admin update failed.")
                flash("Could not save the Daily Paw Drop update. Try again.")
            return redirect(url_for("daily_paw_admin"))

        with paw.store() as con:
            editions = {row["id"]: dict(row) for row in con.execute("SELECT * FROM editions")}
            totals = {r[0]: r[1] for r in con.execute("SELECT product,SUM(downloads) FROM totals GROUP BY product")}
            today_count = con.execute("SELECT COALESCE(SUM(downloads),0) FROM totals WHERE day=?", (day.isoformat(),)).fetchone()[0]
            enabled = paw.enabled(con)
            available = paw.pool(con, products)
        chosen_id = request.args.get("product", type=int)
        chosen = next((p for p in products if p["id"] == chosen_id), None)
        choices = []
        if chosen:
            for source in paw.candidates(products, paw.roots())[chosen_id]:
                path, member = source
                choices.append((source_key(source), Path(member).name if member else path.name))
        schedule = paw.schedule(products, day, forecast=14)
        captions = social_captions(schedule[0][1], public_url("/daily-paw-drop")) if schedule else {}
        return render_template(
            "daily_paw_admin.html", enabled=enabled, products=products, editions=editions, totals=totals,
            today_count=today_count, available=available, unique_pets=len({p["pet_key"] for p in available}),
            chosen=chosen, choices=choices, schedule=schedule, captions=captions,
            meta_title="Daily Paw Drop Admin | LaifuDreams", robots_content="noindex,nofollow",
        )
    return paw
