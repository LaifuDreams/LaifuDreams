"""Public breed navigation and image discovery for existing product pages."""
from collections import defaultdict
from functools import wraps
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from flask import render_template, url_for

HUB = "/dog-wallpapers/breeds"
SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
IMAGE_NS = "http://www.google.com/schemas/sitemap-image/1.1"
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".avif", ".gif"}
BREEDS = {
    "australian-shepherd": "Australian Shepherd",
    "cavapoo": "Cavapoo",
    "cockapoo": "Cockapoo",
    "maltipoo": "Maltipoo",
    "poochon": "Poochon",
    "shetland-sheepdog": "Shetland Sheepdog",
    "basset-hound": "Basset Hound",
    "beagle": "Beagle",
    "cane-corso": "Cane Corso",
    "cavalier": "Cavalier King Charles Spaniel",
    "chihuahua": "Chihuahua",
    "corgi": "Corgi",
    "dachshund": "Dachshund",
    "dalmatian": "Dalmatian",
    "english-mastiff": "English Mastiff",
    "frenchie": "French Bulldog",
    "german-shepherd": "German Shepherd",
    "golden-retriever": "Golden Retriever",
    "labrador": "Labrador Retriever",
    "pitbull": "Pit Bull",
    "pomeranian": "Pomeranian",
    "poodle": "Poodle",
    "rottweiler": "Rottweiler",
    "shiba-inu": "Shiba Inu",
    "shih-tzu": "Shih Tzu",
    "siberian-husky": "Siberian Husky",
    'boxer': 'Boxer',
    'doberman-pinscher': 'Doberman Pinscher',
    'german-shorthaired-pointer': 'German Shorthaired Pointer',
    'schnauzer': 'Miniature Schnauzer',
    'yorkie': 'Yorkshire Terrier',
}


def breed_for_slug(slug):
    match = re.fullmatch(r"(.+?)(?:-puppy)?-dreams(?:-.*)?", slug)
    return BREEDS.get(match.group(1)) if match else None


def install_breed_discovery(app, db, public_url):
    sitemap_rule = next(
        rule for rule in app.url_map.iter_rules() if rule.rule == "/sitemap.xml"
    )
    existing_sitemap = app.view_functions[sitemap_rule.endpoint]
    preview_dir = (Path(app.static_folder) / "products").resolve()

    def public_products():
        with db() as connection:
            return connection.execute(
                "SELECT p.slug, p.title, p.preview_filename, c.slug AS category_slug FROM products p "
                "LEFT JOIN categories c ON c.id=p.category_id "
                "WHERE p.published=1 ORDER BY p.title COLLATE NOCASE, p.slug"
            ).fetchall()

    @app.context_processor
    def breed_index_links():
        return {"laifu_breed_for_slug": breed_for_slug}

    @app.get(HUB)
    def breed_wallpaper_index():
        groups = defaultdict(list)
        for product in public_products():
            name = breed_for_slug(product["slug"])
            if name and product["category_slug"] in {"animals", "dogs", None}:
                groups[name].append(product)
            elif product["category_slug"] == "dogs":
                groups["More dog packs"].append(product)
        return render_template(
            "breed_wallpaper_index.html",
            breed_groups=sorted(groups.items()),
            meta_title="Dog Wallpapers by Breed | LaifuDreams",
            meta_description=(
                "Find dog wallpapers by breed, from Corgis and Dachshunds to Huskies. "
                "Compare ready-made packs or turn a photo of your own dog into a wallpaper."
            ),
            canonical_url=public_url(HUB),
            robots_content="index,follow" if groups else "noindex,follow",
        )

    @wraps(existing_sitemap)
    def sitemap_with_product_images(*args, **kwargs):
        response = app.make_response(existing_sitemap(*args, **kwargs))
        if response.status_code != 200 or response.direct_passthrough:
            return response
        try:
            root = ET.fromstring(response.get_data())
        except ET.ParseError:
            app.logger.warning("Product images skipped: main sitemap is not valid XML.")
            return response

        url_tag = f"{{{SITEMAP_NS}}}url"
        loc_tag = f"{{{SITEMAP_NS}}}loc"
        image_tag = f"{{{IMAGE_NS}}}image"
        image_loc_tag = f"{{{IMAGE_NS}}}loc"
        if root.tag != f"{{{SITEMAP_NS}}}urlset":
            app.logger.warning("Product images skipped: main sitemap is not a URL set.")
            return response

        entries = {entry.findtext(loc_tag): entry for entry in root.findall(url_tag)}
        products = public_products()
        hub_url = public_url(HUB)
        if hub_url not in entries and any(breed_for_slug(row["slug"]) for row in products):
            hub_entry = ET.SubElement(root, url_tag)
            ET.SubElement(hub_entry, loc_tag).text = hub_url

        for product in products:
            filename = product["preview_filename"]
            if not filename:
                continue
            preview = Path(filename)
            if preview.name != filename or preview.suffix.lower() not in IMAGE_SUFFIXES:
                continue
            image_file = preview_dir / preview
            if not image_file.is_file() or image_file.resolve().parent != preview_dir:
                continue
            product_url = public_url(url_for("product", slug=product["slug"]))
            entry = entries.get(product_url)
            if entry is None:
                continue
            image_url = public_url(url_for("static", filename=f"products/{filename}"))
            if any(node.findtext(image_loc_tag) == image_url for node in entry.findall(image_tag)):
                continue
            image_node = ET.SubElement(entry, image_tag)
            ET.SubElement(image_node, image_loc_tag).text = image_url

        ET.register_namespace("", SITEMAP_NS)
        ET.register_namespace("image", IMAGE_NS)
        response.set_data(ET.tostring(root, encoding="utf-8", xml_declaration=True))
        if "ETag" in response.headers:
            response.add_etag(overwrite=True)
        return response

    app.view_functions[sitemap_rule.endpoint] = sitemap_with_product_images
