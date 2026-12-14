"""Catalog-backed landing pages and preview selections."""
from flask import abort, g, render_template
from laifu_catalog_groups import BETTA_SLUG, BETTA_DRAFT_SLUG

CAT_SLUGS = ("ragdoll-dreams-fluffy-edition",)
DOG_SLUGS = (
    "corgi-dreams-wallpaper-pack",
    "golden-retriever-puppy-dreams",
    "siberian-husky-dreams-wallpaper-pack",
)


def register_growth_pages(app, db, public_url, responsive_preview,
                          wallpaper_pack_preview, preview_source, safe_payhip_url):
    def catalog_packs(slugs, use_set_preview=False):
        placeholders = ", ".join("?" for _ in slugs)
        with db() as connection:
            rows = connection.execute(
                f"""SELECT slug, title, price_cents, preview_filename,
                           wallpaper_set_preview, payhip_url
                    FROM products WHERE published=1 AND slug IN ({placeholders})""",
                slugs,
            ).fetchall()
        rows_by_slug = {row["slug"]: row for row in rows}
        packs = []
        for slug in slugs:
            row = rows_by_slug.get(slug)
            if not row or not safe_payhip_url(row["payhip_url"]):
                continue
            try:
                preview_source(row["preview_filename"])
            except (OSError, ValueError):
                continue
            preview = wallpaper_pack_preview(row) if use_set_preview else None
            packs.append({
                "slug": slug,
                "title": row["title"],
                "price_cents": row["price_cents"],
                "preview": preview or responsive_preview(row["preview_filename"]),
                "set_preview": preview,
                "alt": (
                    "Ragdoll cat wallpaper on desktop, tablet and phone, with cream-and-brown cats on powder blue"
                    if preview and slug in CAT_SLUGS else app.jinja_env.globals["product_preview_alts"].get(slug, row["title"])
                ),
            })
        return packs

    @app.template_global()
    def cat_wallpaper_packs():
        if "growth_cat_packs" not in g:
            g.growth_cat_packs = catalog_packs(CAT_SLUGS, use_set_preview=True)
        return g.growth_cat_packs

    @app.template_global()
    def dog_wallpaper_picks():
        return catalog_packs(DOG_SLUGS)

    @app.get("/cat-wallpapers")
    def cat_wallpapers():
        packs = cat_wallpaper_packs()
        if not packs:
            abort(404)
        return render_template(
            "growth_v3/cat.html",
            hub_title="Cat wallpapers for PC, laptop and phone",
            hub_packs=packs,
            canonical_url=public_url("/cat-wallpapers"),
            meta_title="Cat Wallpapers for PC, Laptop & Phone | LaifuDreams",
            meta_description=(
                "Preview the illustrated Ragdoll Dreams wallpaper pack for PC, laptop, iPad and phone. "
                "Choose a file for your screen or order artwork of your own cat."
            ),
            meta_image=public_url(packs[0]["preview"]["src"]),
            robots_content="index, follow",
        )

    species = {
        "bird-wallpapers": (
            "Bird Wallpapers for Phone, Tablet & Desktop",
            "Explore illustrated bird wallpapers, starting with the Pigeon Dreams collection.",
            "pigeon-dreams-wallpaper-pack",
        ),
        "fish-wallpapers": (
            "Fish Wallpapers — Betta Dreams",
            "Preview Coral Bloom, the first LaifuDreams betta fish wallpaper pack.",
            BETTA_SLUG,
        ),
    }

    @app.template_global()
    def species_wallpaper_pack(kind):
        slugs = (BETTA_SLUG, BETTA_DRAFT_SLUG) if kind == "fish-wallpapers" else (species[kind][2],)
        packs = catalog_packs(slugs, use_set_preview=kind == "fish-wallpapers")
        return packs[0] if packs else None

    def render_species(kind):
        title, description, _slug = species[kind]
        return render_template(
            "growth_v3/species.html",
            species_kind=kind,
            species_es=False,
            canonical_url=public_url("/" + kind),
            meta_title=title + " | LaifuDreams",
            meta_description=description,
            meta_image=(public_url("/static/fish-dreams/coral-bloom-set-v1.webp")
                        if kind == "fish-wallpapers" else None),
            robots_content="index, follow",
        )

    @app.get("/bird-wallpapers")
    def bird_wallpapers():
        return render_species("bird-wallpapers")

    @app.get("/fish-wallpapers")
    def fish_wallpapers():
        return render_species("fish-wallpapers")

    return cat_wallpaper_packs
