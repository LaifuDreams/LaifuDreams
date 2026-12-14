#!/usr/bin/env python3
from __future__ import annotations

import argparse
import fcntl
import os
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_APP = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("LAIFUDREAMS_APP_ROOT", str(DEFAULT_APP))).expanduser().resolve()
DATA = APP / "data"
DB = DATA / "laifudreams.db"
PRODUCTS_DIR = APP / "static" / "products"
LOCK_FILE = DATA / "schema-migration.lock"

EXPECTED_MIGRATIONS = (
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

CATEGORIES = [
    ("phone-wallpapers", "Phone Wallpapers", "Made for lock screens and home screens.", 10),
    ("desktop-wallpapers", "Desktop Wallpapers", "Wide backgrounds for laptops and monitors.", 20),
    ("animals", "Dogs & Animals", "Cute, cozy and characterful animal art.", 30),
    ("anime", "Anime & WaifuDreams", "Original anime-inspired wallpapers and selected WaifuDreams releases.", 40),
    ("gradients", "Gradients & Abstract", "Color, texture and atmosphere for every screen.", 50),
    ("fantasy", "Fantasy & Landscapes", "Dreamy worlds, landscapes and imaginative scenes.", 60),
    ("seasonal", "Seasonal", "Fresh wallpapers for holidays and changing seasons.", 70),
    ("printables", "Printable Art", "Downloadable art designed for printing.", 80),
    ("bundles", "Bundles", "Curated packs with more for less.", 90),
]


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(*, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5)
    else:
        con = sqlite3.connect(DB, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


@contextmanager
def migration_lock():
    DATA.mkdir(parents=True, exist_ok=True)
    fd = os.open(LOCK_FILE, os.O_RDWR | os.O_CREAT, 0o600)
    with os.fdopen(fd, "r+") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(f"Another LaifuDreams migration is already running ({LOCK_FILE}).")
        handle.seek(0)
        handle.truncate()
        handle.write(f"pid={os.getpid()}\nstarted_at={utcnow()}\n")
        handle.flush()
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def ensure_migration_table(con: sqlite3.Connection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations(
            version INTEGER PRIMARY KEY CHECK(version > 0),
            name TEXT NOT NULL UNIQUE,
            applied_at TEXT NOT NULL
        )
        """
    )


def applied_rows(con: sqlite3.Connection) -> list[tuple[int, str]]:
    exists = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
    ).fetchone()
    if not exists:
        return []
    return [
        (int(row["version"]), str(row["name"]))
        for row in con.execute(
            "SELECT version,name FROM schema_migrations ORDER BY version"
        ).fetchall()
    ]


def validate_history(rows: list[tuple[int, str]]) -> None:
    expected = dict(EXPECTED_MIGRATIONS)
    seen_versions = set()
    for version, name in rows:
        if version in seen_versions:
            raise RuntimeError(f"Duplicate recorded schema version: {version}")
        seen_versions.add(version)
        expected_name = expected.get(version)
        if expected_name is None:
            raise RuntimeError(
                f"Database schema version {version} is newer/unknown to this migration runner."
            )
        if name != expected_name:
            raise RuntimeError(
                f"Migration history mismatch for version {version}: "
                f"database={name!r}, expected={expected_name!r}"
            )

    recorded = [version for version, _ in rows]
    if recorded and recorded != list(range(1, max(recorded) + 1)):
        raise RuntimeError(f"Migration history has a version gap: {recorded}")


def migrate_1_catalog_baseline(con: sqlite3.Connection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS categories(
            id INTEGER PRIMARY KEY,
            slug TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL UNIQUE,
            description TEXT NOT NULL DEFAULT '',
            sort_order INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS products(
            id INTEGER PRIMARY KEY,
            slug TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
            price_cents INTEGER NOT NULL DEFAULT 0 CHECK(price_cents >= 0),
            preview_filename TEXT NOT NULL DEFAULT '',
            payhip_url TEXT NOT NULL DEFAULT '',
            formats TEXT NOT NULL DEFAULT '',
            includes_text TEXT NOT NULL DEFAULT '',
            featured INTEGER NOT NULL DEFAULT 0 CHECK(featured IN (0,1)),
            published INTEGER NOT NULL DEFAULT 1 CHECK(published IN (0,1)),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    con.execute(
        "CREATE INDEX IF NOT EXISTS idx_products_category ON products(category_id, published)"
    )
    con.execute(
        "CREATE INDEX IF NOT EXISTS idx_products_featured ON products(featured, published)"
    )

    con.executemany(
        "INSERT OR IGNORE INTO categories(slug,name,description,sort_order) VALUES(?,?,?,?)",
        CATEGORIES,
    )

    existing = con.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    starter_preview = PRODUCTS_DIR / "dachshund-dreams-preview.jpg"
    if existing == 0 and starter_preview.exists():
        animal = con.execute(
            "SELECT id FROM categories WHERE slug='animals'"
        ).fetchone()
        if not animal:
            raise RuntimeError("The animals category is missing during starter-product bootstrap.")
        now = utcnow()
        con.execute(
            """
            INSERT INTO products(
                slug,title,description,category_id,price_cents,preview_filename,
                payhip_url,formats,includes_text,featured,published,created_at,updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                "dachshund-dreams-wallpaper-pack-vol-1",
                "Dachshund Dreams — Wallpaper Pack Vol. 1",
                "A soft, cozy dachshund pattern in warm cream, caramel and blush tones. "
                "This is the first LaifuDreams product concept and is currently being prepared for release.",
                int(animal["id"]),
                399,
                "dachshund-dreams-preview.jpg",
                "",
                "JPG / PNG",
                "Phone wallpaper\nDesktop wallpaper\nTablet wallpaper\nHigh-resolution download",
                1,
                1,
                now,
                now,
            ),
        )


def migrate_2_admin_login_throttle(con: sqlite3.Connection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS admin_login_failures(
            client_key TEXT NOT NULL,
            created_at REAL NOT NULL
        )
        """
    )
    con.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_admin_login_failures_client_time
        ON admin_login_failures(client_key,created_at)
        """
    )


def migrate_3_analytics_foundation(con: sqlite3.Connection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS analytics_events(
            id INTEGER PRIMARY KEY,
            occurred_at TEXT NOT NULL,
            event_day TEXT NOT NULL,
            event_type TEXT NOT NULL CHECK(length(event_type) BETWEEN 1 AND 40),
            visitor_day_key TEXT NOT NULL CHECK(length(visitor_day_key) = 64),
            path TEXT NOT NULL DEFAULT '' CHECK(length(path) <= 500),
            product_id INTEGER REFERENCES products(id) ON DELETE SET NULL,
            referrer_host TEXT NOT NULL DEFAULT '' CHECK(length(referrer_host) <= 253),
            is_bot INTEGER NOT NULL DEFAULT 0 CHECK(is_bot IN (0,1))
        )
        """
    )
    con.execute(
        "CREATE INDEX IF NOT EXISTS idx_analytics_events_day_type ON analytics_events(event_day,event_type)"
    )
    con.execute(
        "CREATE INDEX IF NOT EXISTS idx_analytics_events_product_day ON analytics_events(product_id,event_day)"
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS analytics_daily(
            day TEXT PRIMARY KEY,
            page_views INTEGER NOT NULL DEFAULT 0 CHECK(page_views >= 0),
            product_views INTEGER NOT NULL DEFAULT 0 CHECK(product_views >= 0),
            visitor_days INTEGER NOT NULL DEFAULT 0 CHECK(visitor_days >= 0),
            bot_views INTEGER NOT NULL DEFAULT 0 CHECK(bot_views >= 0)
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS analytics_product_daily(
            day TEXT NOT NULL,
            product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            views INTEGER NOT NULL DEFAULT 0 CHECK(views >= 0),
            visitor_days INTEGER NOT NULL DEFAULT 0 CHECK(visitor_days >= 0),
            PRIMARY KEY(day,product_id)
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS analytics_referrer_daily(
            day TEXT NOT NULL,
            referrer_host TEXT NOT NULL CHECK(length(referrer_host) <= 253),
            views INTEGER NOT NULL DEFAULT 0 CHECK(views >= 0),
            visitor_days INTEGER NOT NULL DEFAULT 0 CHECK(visitor_days >= 0),
            PRIMARY KEY(day,referrer_host)
        )
        """
    )


def migrate_4_payhip_click_tracking(con: sqlite3.Connection) -> None:
    daily_columns = {
        str(row[1]) for row in con.execute("PRAGMA table_info(analytics_daily)")
    }
    if "payhip_clicks" not in daily_columns:
        con.execute(
            "ALTER TABLE analytics_daily ADD COLUMN payhip_clicks "
            "INTEGER NOT NULL DEFAULT 0 CHECK(payhip_clicks >= 0)"
        )

    product_columns = {
        str(row[1])
        for row in con.execute("PRAGMA table_info(analytics_product_daily)")
    }
    if "payhip_clicks" not in product_columns:
        con.execute(
            "ALTER TABLE analytics_product_daily ADD COLUMN payhip_clicks "
            "INTEGER NOT NULL DEFAULT 0 CHECK(payhip_clicks >= 0)"
        )


def migrate_5_analytics_dashboard_semantics(con: sqlite3.Connection) -> None:
    # A2 retained bot events for classification, but its sitewide page/product
    # counters also included those bots. Reconcile every day still represented
    # by privacy-safe raw events so dashboard human totals and bot totals are
    # disjoint. Older daily rows (if any) remain untouched.
    days = [
        str(row[0])
        for row in con.execute(
            "SELECT DISTINCT event_day FROM analytics_events ORDER BY event_day"
        ).fetchall()
    ]
    page_events = ("home_view", "shop_view", "category_view", "product_view")

    for day in days:
        metrics = con.execute(
            """
            SELECT
                SUM(CASE WHEN is_bot=0 AND event_type IN (?,?,?,?) THEN 1 ELSE 0 END),
                SUM(CASE WHEN is_bot=0 AND event_type='product_view' THEN 1 ELSE 0 END),
                COUNT(DISTINCT CASE WHEN is_bot=0 THEN visitor_day_key END),
                SUM(CASE WHEN is_bot=1 THEN 1 ELSE 0 END),
                SUM(CASE WHEN is_bot=0 AND event_type IN ('payhip_store_click','payhip_product_click','payhip_custom_click') THEN 1 ELSE 0 END)
            FROM analytics_events WHERE event_day=?
            """,
            (*page_events, day),
        ).fetchone()
        values = tuple(int(value or 0) for value in metrics)
        con.execute(
            """
            INSERT INTO analytics_daily(
                day,page_views,product_views,visitor_days,bot_views,payhip_clicks
            ) VALUES(?,?,?,?,?,?)
            ON CONFLICT(day) DO UPDATE SET
                page_views=excluded.page_views,
                product_views=excluded.product_views,
                visitor_days=excluded.visitor_days,
                bot_views=excluded.bot_views,
                payhip_clicks=excluded.payhip_clicks
            """,
            (day, *values),
        )

        con.execute("DELETE FROM analytics_product_daily WHERE day=?", (day,))
        con.execute(
            """
            INSERT INTO analytics_product_daily(
                day,product_id,views,visitor_days,payhip_clicks
            )
            SELECT event_day,product_id,
                   SUM(CASE WHEN event_type='product_view' THEN 1 ELSE 0 END),
                   COUNT(DISTINCT CASE WHEN event_type='product_view' THEN visitor_day_key END),
                   SUM(CASE WHEN event_type='payhip_product_click' THEN 1 ELSE 0 END)
            FROM analytics_events
            WHERE event_day=? AND product_id IS NOT NULL AND is_bot=0
            GROUP BY event_day,product_id
            """,
            (day,),
        )

        con.execute("DELETE FROM analytics_referrer_daily WHERE day=?", (day,))
        con.execute(
            """
            INSERT INTO analytics_referrer_daily(
                day,referrer_host,views,visitor_days
            )
            SELECT event_day,referrer_host,COUNT(*),COUNT(DISTINCT visitor_day_key)
            FROM analytics_events
            WHERE event_day=? AND is_bot=0 AND referrer_host<>''
              AND event_type IN (?,?,?,?)
            GROUP BY event_day,referrer_host
            """,
            (day, *page_events),
        )


def migrate_6_contact_requests(con: sqlite3.Connection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS contact_requests(
            id INTEGER PRIMARY KEY,
            request_type TEXT NOT NULL CHECK(request_type IN ('support','wallpaper')),
            name TEXT NOT NULL DEFAULT '' CHECK(length(name) <= 80),
            email TEXT NOT NULL DEFAULT '' CHECK(length(email) <= 254),
            subject TEXT NOT NULL CHECK(length(subject) BETWEEN 1 AND 120),
            breed_theme TEXT NOT NULL DEFAULT '' CHECK(length(breed_theme) <= 120),
            message TEXT NOT NULL CHECK(length(message) BETWEEN 1 AND 4000),
            client_key TEXT NOT NULL CHECK(length(client_key) = 64),
            is_read INTEGER NOT NULL DEFAULT 0 CHECK(is_read IN (0,1)),
            created_at TEXT NOT NULL,
            read_at TEXT
        )
        """
    )
    con.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_contact_requests_client_time
        ON contact_requests(client_key,created_at)
        """
    )
    con.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_contact_requests_read_time
        ON contact_requests(is_read,created_at)
        """
    )


def migrate_7_product_slug_history(con: sqlite3.Connection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS product_slug_history(
            old_slug TEXT PRIMARY KEY CHECK(length(old_slug) BETWEEN 1 AND 200),
            product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL
        )
        """
    )
    con.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_product_slug_history_product
        ON product_slug_history(product_id)
        """
    )

    overlap = con.execute(
        """
        SELECT h.old_slug
        FROM product_slug_history h
        JOIN products p ON p.slug=h.old_slug
        LIMIT 1
        """
    ).fetchone()
    if overlap:
        raise RuntimeError(
            f"A historical product slug conflicts with a current product slug: {overlap[0]!r}"
        )


def migrate_8_category_management(con: sqlite3.Connection) -> None:
    columns = {str(row[1]) for row in con.execute("PRAGMA table_info(categories)")}
    if "visible" not in columns:
        con.execute(
            "ALTER TABLE categories ADD COLUMN visible INTEGER NOT NULL DEFAULT 1 "
            "CHECK(visible IN (0,1))"
        )
    con.execute(
        "CREATE INDEX IF NOT EXISTS idx_categories_visibility_order "
        "ON categories(visible,sort_order,name)"
    )


def migrate_9_payhip_sales(con: sqlite3.Connection) -> None:
    con.execute('''CREATE TABLE payhip_orders(
      transaction_id TEXT PRIMARY KEY,
      currency TEXT NOT NULL, price_cents INTEGER NOT NULL CHECK(price_cents>=0),
      created_epoch INTEGER NOT NULL, paid_seen INTEGER NOT NULL DEFAULT 0 CHECK(paid_seen IN (0,1)),
      first_received TEXT NOT NULL, last_received TEXT NOT NULL)''')
    con.execute('''CREATE TABLE payhip_order_items(
      transaction_id TEXT NOT NULL REFERENCES payhip_orders(transaction_id),
      product_key TEXT NOT NULL, product_name TEXT NOT NULL,
      quantity INTEGER NOT NULL CHECK(quantity>0),
      PRIMARY KEY(transaction_id,product_key))''')
    con.execute('''CREATE TABLE payhip_sales_events(
      event_key TEXT PRIMARY KEY,
      transaction_id TEXT NOT NULL REFERENCES payhip_orders(transaction_id),
      kind TEXT NOT NULL CHECK(kind IN ('paid','refunded')),
      event_epoch INTEGER NOT NULL, amount_cents INTEGER NOT NULL CHECK(amount_cents>=0),
      received_at TEXT NOT NULL)''')
    con.execute('CREATE INDEX idx_payhip_orders_created ON payhip_orders(created_epoch)')
    con.execute('CREATE INDEX idx_payhip_events_order ON payhip_sales_events(transaction_id,kind)')


def migrate_10_bundle_management(con: sqlite3.Connection) -> None:
    con.execute(
        """CREATE TABLE bundle_members(
            bundle_product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            member_product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            sort_order INTEGER NOT NULL DEFAULT 0,
            label TEXT NOT NULL DEFAULT '' CHECK(length(label) <= 120),
            PRIMARY KEY(bundle_product_id,member_product_id),
            CHECK(bundle_product_id <> member_product_id)
        )"""
    )
    con.execute(
        "CREATE INDEX idx_bundle_members_member ON bundle_members(member_product_id,bundle_product_id)"
    )
    # Preserve the original curated Volume 1 bundle when those products exist.
    bundle = con.execute("SELECT id FROM products WHERE slug='dog-dreams-ultimate-wallpaper-bundle-volume-1'").fetchone()
    if bundle:
        slugs = [
            ('Cane Corso','cane-corso-dreams-wallpaper-pack'), ('Chihuahua','chihuahua-dream-wallpaper-pack'),
            ('German Shepherd','german-shepherd-dreams-wallpaper-pack'), ('Husky','siberian-husky-dreams-wallpaper-pack'),
            ('Basset Hound','basset-hound-dreams-wallpaper-pack'), ('Dachshund','dachshund-dreams-wallpaper-pack-vol-1'),
            ('French Bulldog','frenchie-dreams-wallpaper-pack'), ('Corgi','corgi-dreams-wallpaper-pack'),
            ('Beagle','beagle-dreams-wallpaper-pack'), ('Golden Retriever','golden-retriever-dreams-wallpaper-pack'),
        ]
        for order,(label,slug) in enumerate(slugs, start=1):
            product=con.execute("SELECT id FROM products WHERE slug=?", (slug,)).fetchone()
            if product:
                con.execute("INSERT OR IGNORE INTO bundle_members(bundle_product_id,member_product_id,sort_order,label) VALUES(?,?,?,?)", (int(bundle[0]),int(product[0]),order,label))


def migrate_11_campaign_arrivals(con: sqlite3.Connection) -> None:
    for name in ("utm_source", "utm_medium", "utm_campaign"):
        con.execute(f"ALTER TABLE analytics_events ADD COLUMN {name} TEXT NOT NULL DEFAULT '' CHECK(length({name}) <= 64)")
    con.execute("""CREATE TABLE analytics_campaign_daily(
        day TEXT NOT NULL,
        utm_source TEXT NOT NULL CHECK(length(utm_source) BETWEEN 1 AND 64),
        utm_medium TEXT NOT NULL DEFAULT '' CHECK(length(utm_medium) <= 64),
        utm_campaign TEXT NOT NULL DEFAULT '' CHECK(length(utm_campaign) <= 64),
        views INTEGER NOT NULL DEFAULT 0 CHECK(views >= 0),
        visitor_days INTEGER NOT NULL DEFAULT 0 CHECK(visitor_days >= 0),
        PRIMARY KEY(day,utm_source,utm_medium,utm_campaign)
    )""")
    con.execute("CREATE INDEX idx_analytics_events_campaign ON analytics_events(event_day,utm_source,utm_medium,utm_campaign,visitor_day_key) WHERE utm_source<>'' AND is_bot=0")


MIGRATION_FUNCTIONS = {
    1: migrate_1_catalog_baseline,
    2: migrate_2_admin_login_throttle,
    3: migrate_3_analytics_foundation,
    4: migrate_4_payhip_click_tracking,
    5: migrate_5_analytics_dashboard_semantics,
    6: migrate_6_contact_requests,
    7: migrate_7_product_slug_history,
    8: migrate_8_category_management,
    9: migrate_9_payhip_sales,
    10: migrate_10_bundle_management,
    11: migrate_11_campaign_arrivals,
}


def verify_schema(con: sqlite3.Connection) -> None:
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
        raise RuntimeError("Required schema table(s) missing: " + ", ".join(missing))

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
            "Required schema index(es) missing: " + ", ".join(missing_indexes)
        )

    for table in ("analytics_daily", "analytics_product_daily"):
        columns = {
            str(row[1]) for row in con.execute(f"PRAGMA table_info({table})")
        }
        if "payhip_clicks" not in columns:
            raise RuntimeError(f"Required column missing: {table}.payhip_clicks")

    category_columns = {
        str(row[1]) for row in con.execute("PRAGMA table_info(categories)")
    }
    if "visible" not in category_columns:
        raise RuntimeError("Required column missing: categories.visible")
    invalid_visibility = con.execute(
        "SELECT 1 FROM categories WHERE visible NOT IN (0,1) LIMIT 1"
    ).fetchone()
    if invalid_visibility:
        raise RuntimeError("Invalid categories.visible value detected")

    history_columns = {
        str(row[1]) for row in con.execute("PRAGMA table_info(product_slug_history)")
    }
    if not {"old_slug", "product_id", "created_at"}.issubset(history_columns):
        raise RuntimeError("product_slug_history schema is incomplete")
    overlap = con.execute(
        "SELECT 1 FROM product_slug_history h JOIN products p ON p.slug=h.old_slug LIMIT 1"
    ).fetchone()
    if overlap:
        raise RuntimeError("A historical product slug conflicts with a current product slug")

    rows = applied_rows(con)
    validate_history(rows)
    if tuple(rows) != EXPECTED_MIGRATIONS:
        raise RuntimeError(
            f"Schema is not current: recorded={rows}, expected={list(EXPECTED_MIGRATIONS)}"
        )

    integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        raise RuntimeError(f"SQLite integrity_check failed: {integrity}")


def status() -> int:
    if not DB.exists():
        print(f"Database: MISSING — {DB}")
        print("Current schema version: 0")
        print(f"Expected schema version: {EXPECTED_MIGRATIONS[-1][0]}")
        return 2

    con = connect(readonly=True)
    try:
        rows = applied_rows(con)
        try:
            validate_history(rows)
        except RuntimeError as exc:
            print(f"Migration history: INVALID — {exc}")
            return 3

        current = rows[-1][0] if rows else 0
        print(f"Database: {DB}")
        print(f"Current schema version: {current}")
        print(f"Expected schema version: {EXPECTED_MIGRATIONS[-1][0]}")
        if rows:
            for version, name in rows:
                print(f"  v{version}: {name}")
        else:
            print("  no recorded migrations")

        if tuple(rows) == EXPECTED_MIGRATIONS:
            try:
                verify_schema(con)
            except RuntimeError as exc:
                print(f"Schema verification: FAILED — {exc}")
                return 4
            print("Schema verification: PASSED")
            return 0

        print("Schema verification: OUTDATED")
        return 1
    finally:
        con.close()


def migrate() -> int:
    DATA.mkdir(parents=True, exist_ok=True)
    PRODUCTS_DIR.mkdir(parents=True, exist_ok=True)

    with migration_lock():
        con = connect()
        try:
            con.execute("BEGIN IMMEDIATE")
            ensure_migration_table(con)
            rows = applied_rows(con)
            validate_history(rows)
            applied_versions = {version for version, _ in rows}

            changed = False
            for version, name in EXPECTED_MIGRATIONS:
                if version in applied_versions:
                    continue
                fn = MIGRATION_FUNCTIONS[version]
                print(f"Applying v{version}: {name}")
                fn(con)
                con.execute(
                    "INSERT INTO schema_migrations(version,name,applied_at) VALUES(?,?,?)",
                    (version, name, utcnow()),
                )
                changed = True

            verify_schema(con)
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

        verify = connect(readonly=True)
        try:
            verify_schema(verify)
        finally:
            verify.close()

    if changed:
        print("Migration result: APPLIED")
    else:
        print("Migration result: ALREADY CURRENT")
    print(f"Current schema version: {EXPECTED_MIGRATIONS[-1][0]}")
    print("Schema verification: PASSED")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="LaifuDreams standalone schema migration runner"
    )
    parser.add_argument(
        "command",
        choices=("status", "migrate"),
        nargs="?",
        default="status",
    )
    args = parser.parse_args()

    try:
        if args.command == "status":
            return status()
        return migrate()
    except Exception as exc:
        print(f"MIGRATION ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
