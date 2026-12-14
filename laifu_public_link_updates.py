"""Keep older public links working after the next Daily Paw Drop or video URL update."""

from datetime import date, datetime
import re
from zoneinfo import ZoneInfo

from flask import redirect, request


VIDEO_SLUGS = {
    "video-hpml_OBcL-Q": "kiss-me-again-basset-hound-wallpaper",
    "turn-your-pet-into-a-wallpaper-laifudreams-an_py": "turn-your-pet-into-a-wallpaper",
}
VIDEO_ENDPOINT = "video_hub.detail"
EASTERN = ZoneInfo("America/New_York")
STAMPED_DOWNLOAD = re.compile(r"/daily-paw-drop/download/(\d{4}-\d{2}-\d{2})-\d+-[a-f0-9]{24,64}")
VIDEO_PATH = re.compile(
    rb"(/videos/)(" + b"|".join(re.escape(slug.encode()) for slug in VIDEO_SLUGS)
    + rb")(?![a-zA-Z0-9_./%~-])"
)
DATA_BY_PUBLIC_SLUG = {public: old for old, public in VIDEO_SLUGS.items()}


def _expired_daily_download(path):
    stamp = STAMPED_DOWNLOAD.fullmatch(path)
    if not stamp:
        return False
    try:
        return date.fromisoformat(stamp.group(1)) < datetime.now(EASTERN).date()
    except ValueError:
        return False


def _canonical_video_path(match):
    return match.group(1) + VIDEO_SLUGS[match.group(2).decode("ascii")].encode("ascii")


def register(app):
    if VIDEO_ENDPOINT not in app.view_functions or "daily_paw_asset" not in app.view_functions:
        raise RuntimeError("The video detail and Daily Paw Drop routes must be registered first.")

    @app.url_value_preprocessor
    def match_video_record(endpoint, values):
        if endpoint == VIDEO_ENDPOINT and values:
            slug = values.get("slug")
            if slug in DATA_BY_PUBLIC_SLUG:
                values["slug"] = DATA_BY_PUBLIC_SLUG[slug]

    @app.url_defaults
    def build_public_video_url(endpoint, values):
        if endpoint == VIDEO_ENDPOINT and values.get("slug") in VIDEO_SLUGS:
            values["slug"] = VIDEO_SLUGS[values["slug"]]

    @app.before_request
    def redirect_old_watch_url():
        if request.endpoint != VIDEO_ENDPOINT or request.method not in ("GET", "HEAD"):
            return None
        slug = request.path.removeprefix("/videos/")
        if slug not in VIDEO_SLUGS:
            return None
        destination = "/videos/" + VIDEO_SLUGS[slug]
        if request.query_string:
            destination += "?" + request.query_string.decode("latin-1")
        return redirect(destination, code=301)

    @app.after_request
    def finish_public_links(response):
        if request.method not in ("GET", "HEAD"):
            return response
        if (response.status_code == 404 and request.endpoint == "daily_paw_asset"
                and _expired_daily_download(request.path)):
            return redirect("/#daily-paw-drop", code=302)
        if (response.status_code != 200 or response.direct_passthrough or response.is_streamed
                or response.headers.get("Content-Encoding")
                or (response.mimetype != "text/html" and request.path != "/sitemap.xml")):
            return response
        original = response.get_data()
        updated = VIDEO_PATH.sub(_canonical_video_path, original)
        if updated != original:
            response.set_data(updated)
            response.headers.pop("ETag", None)
        return response
