"""Locale propagation for existing customer workflows. Codes stay in POST bodies."""
import json
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from flask import request

from .navigation import workflow

COPY = json.loads((Path(__file__).parent / "customer_copy.json").read_text(encoding="utf-8"))
CUSTOMER_FLOWS = {"photos", "track", "account"}
ENDPOINTS = {
    "pet_photos.access", "pet_photos.upload", "my_pet_dream_v34b.status",
    "wallpaper_library.sign_in", "wallpaper_library.verify", "wallpaper_library.library",
    "wallpaper_library.profile", "wallpaper_library.sign_out",
}


def spanish_customer_request():
    return request.args.get("lang") == "es" and workflow(request.path) in CUSTOMER_FLOWS


def install_customer_locale(app):
    @app.context_processor
    def locale_copy():
        es = spanish_customer_request() or request.path.startswith("/es/")
        return {"ld_t": lambda value: COPY.get(value, value) if es and isinstance(value, str) else value}

    @app.url_defaults
    def keep_language(endpoint, values):
        if endpoint in ENDPOINTS and spanish_customer_request():
            values.setdefault("lang", "es")

    @app.after_request
    def private_language(response):
        if not spanish_customer_request():
            return response
        response.headers["Content-Language"] = "es"
        if response.status_code in (301, 302, 303, 307, 308) and response.location:
            url = urlsplit(response.location)
            if not url.scheme and not url.netloc and workflow(url.path) in CUSTOMER_FLOWS:
                query = dict(parse_qsl(url.query))
                query.setdefault("lang", "es")
                response.location = urlunsplit(("", "", url.path, urlencode(query), url.fragment))
        return response

