"""Register the approved LaifuDreams Spanish storefront."""
from pathlib import Path
from xml.etree import ElementTree as ET

from .navigation import navigation
from .customer_locale import install_customer_locale
from flask import render_template, Blueprint, Response, abort, current_app, request, send_from_directory

from laifudreams_es.studio_locale import localize_studio
from laifudreams_es.piloto import ASSETS, HOST, PILOT, TRANSLATION_KEYS, CATALOG, TRANSLATED_PRODUCTS, content, seo, homepage_parts


ENGLISH_PAGES = {PILOT[key][1]: key for key in TRANSLATION_KEYS}
SITEMAP = f"{HOST}/sitemap-es.xml"
PUBLIC_ASSETS = frozenset((
    "logo.webp", "ragdoll.webp", "corgi.webp", "bernie-foto.webp", "bernie-ilustrado.webp",
    "ragdoll-dispositivos.jpg", "corgi-dispositivos.jpg", "piloto.css", "piloto-v2.css", "piloto-v3.css", "piloto-v4.css", "piloto-v5.css", "piloto-v6.css", "piloto-v7.css", "piloto-v8.css", "catalogo-v1.js", "fondo-del-dia-v1.js", "quiz-es-v1.js", "inicio-v1.js", "estudio-v1.js", "theme.js",
))


def pilot_response(key, **template_values):
    if key in TRANSLATED_PRODUCTS and key not in CATALOG:
        abort(404)
    item = CATALOG[key] if key in TRANSLATED_PRODUCTS else None
    _, _, title, description = PILOT[key]
    scripts = {"inicio": "inicio-v1.js", "tienda": "catalogo-v1.js",
               "daily-drop": "fondo-del-dia-v1.js", "quiz": "quiz-es-v1.js"}
    if key == "gifts":
        static = current_app.static_folder
        template_values["gift_card_available"] = bool(static and (Path(static) / "downloads/laifudreams-gift-card.pdf").is_file())
    page = Response(render_template("international/spanish.html", key=key, title=title,
                    description=description, metadata=seo(key), script=scripts.get(key),
                    ld_product=item, body_html=content(key) if key not in {"inicio", "gifts"} else "",
                    home_parts=homepage_parts() if key == "inicio" else (), **template_values), mimetype="text/html")
    page.headers["Content-Language"] = "es"
    return page


def page_view(key):
    def show():
        return pilot_response(key)
    return show


def sitemap():
    document = ET.Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
    for key, (spanish, *_) in PILOT.items():
        if key in TRANSLATED_PRODUCTS and key not in CATALOG:
            continue
        entry = ET.SubElement(document, "url")
        ET.SubElement(entry, "loc").text = HOST + spanish
    return Response(ET.tostring(document, encoding="utf-8", xml_declaration=True),
                    mimetype="application/xml")


def asset(name):
    if name not in PUBLIC_ASSETS:
        abort(404)
    return send_from_directory(str(ASSETS), name, max_age=3600)


def english_page():
    key = ENGLISH_PAGES.get(request.path)
    if request.endpoint == "product":
        key = next((key for key, item in CATALOG.items() if item["en"] == request.path), None)
    if key is None or (key in TRANSLATED_PRODUCTS and key not in CATALOG):
        return {"laifu_es_alternates": (), "laifu_es_url": None}
    spanish, english = PILOT[key][:2]
    if key in TRANSLATED_PRODUCTS:
        english = CATALOG[key]["en"]
    return {
        "laifu_es_alternates": (
            ("en", HOST + english), ("es", HOST + spanish), ("x-default", HOST + english),
        ),
        "laifu_es_url": spanish,
    }


def robots_sitemap(response):
    if request.path != "/robots.txt" or response.status_code != 200:
        return response
    if response.mimetype != "text/plain" or response.is_streamed or response.headers.get("Content-Encoding"):
        return response
    line = f"Sitemap: {SITEMAP}"
    if line not in response.get_data(as_text=True).splitlines():
        response.set_data(response.get_data(as_text=True).rstrip() + "\n" + line + "\n")
        response.headers.pop("ETag", None)
    return response


def register(app, db, safe_payhip, checkout, outbound, *, pack_preview=None, custom_checkout=None, contact_view=None):
    app.extensions["ld_commerce"] = (db, safe_payhip, checkout, outbound)
    app.extensions["ld_pack_preview"] = pack_preview
    app.extensions["ld_custom_checkout"] = custom_checkout
    pilot = Blueprint("laifudreams_spanish_pilot", __name__)
    for key, (spanish, *_) in PILOT.items():
        if key == "contact" and contact_view is not None:
            pilot.add_url_rule(spanish, key, contact_view, methods=("GET", "POST"))
        else:
            pilot.add_url_rule(spanish, key, page_view(key))
    pilot.add_url_rule("/es/assets/<name>", "asset", asset)
    pilot.add_url_rule("/sitemap-es.xml", "sitemap", sitemap)
    app.register_blueprint(pilot)
    app.add_url_rule("/static/pet-lock-screen-quiz.html", "international_quiz",
                     lambda: render_template("international/quiz.html"))
    app.context_processor(english_page)
    app.context_processor(lambda: {"ld": navigation()})
    app.after_request(robots_sitemap)
    app.after_request(localize_studio)
    install_customer_locale(app)
