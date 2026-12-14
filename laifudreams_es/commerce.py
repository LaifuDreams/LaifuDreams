"""Use published storefront records for both English and Spanish listings."""
from collections import defaultdict
from urllib.parse import quote

from flask import current_app, g, has_request_context, url_for
from werkzeug.local import LocalProxy


def catalog_source(translations):
    def load():
        if not has_request_context():
            return translations
        if "ld_catalog" in g:
            return g.ld_catalog

        db, safe_payhip, checkout, outbound = current_app.extensions["ld_commerce"]
        with db() as conn:
            rows = conn.execute("""
                SELECT p.id, p.slug, p.title, p.price_cents, p.payhip_url,
                       p.preview_filename, p.wallpaper_set_preview, p.includes_text,
                       c.slug AS category_slug
                FROM products p LEFT JOIN categories c ON c.id=p.category_id
                WHERE p.published=1
            """).fetchall()
            history = conn.execute("""
                SELECT old_slug, product_id FROM product_slug_history
            """).fetchall()
            links = conn.execute("""
                SELECT bm.bundle_product_id, p.slug, p.published, p.title, bm.label
                FROM bundle_members bm JOIN products p ON p.id=bm.member_product_id
                ORDER BY bm.sort_order, p.title COLLATE NOCASE
            """).fetchall()

        products = {row["slug"]: row for row in rows}
        by_id = {row["id"]: row for row in rows}
        renamed = {row["old_slug"]: by_id.get(row["product_id"]) for row in history}
        members = defaultdict(list)
        for row in links:
            path = "/product/" + quote(row["slug"], safe="") if row["published"] else ""
            members[row["bundle_product_id"]].append((path, row["label"] or row["title"]))

        catalog = {}
        for key, copy in translations.items():
            old_slug = copy["en"].removeprefix("/product/")
            row = products.get(old_slug) or renamed.get(old_slug)
            if row is None:
                continue
            item = dict(copy)
            product_id = row["id"]
            safe = safe_payhip(row["payhip_url"])
            bundle = row["category_slug"] == "bundles" or product_id in members
            dest = checkout(safe, is_bundle=bundle) if safe else ""
            art = row["preview_filename"]
            item.update(
                en="/product/" + quote(row["slug"], safe=""),
                id=product_id, price=f'{row["price_cents"] / 100:.2f}',
                buy=outbound(product_id, dest) if dest else "",
                art=url_for("static", filename="products/" + art) if art else "",
                preview="/static/products/" + row["wallpaper_set_preview"] if row["wallpaper_set_preview"] else "",
                product_record=row,
                files=(row["includes_text"] or "").splitlines(),
                all_members=members.get(product_id, []),
            )
            catalog[key] = item

        translated = {item["en"] for item in catalog.values()}
        for item in catalog.values():
            item["members"] = [path for path, _ in item["all_members"] if path in translated]
        g.ld_catalog = catalog
        return catalog

    return LocalProxy(load)
