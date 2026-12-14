"""Public keyword-gap pages and their discovery hub."""
from pathlib import Path
import json

from flask import render_template

DATA = json.loads(Path(__file__).with_name("keyword_gap_pages.json").read_text())
HUB = "/pet-art-guides"
PAGE_PATHS = ["/" + page["slug"] for page in DATA["pages"]]
JOURNAL_PATHS = ["/blog/" + page["slug"] for page in DATA["journal"]]
PUBLIC_PATHS = (HUB, *PAGE_PATHS, *JOURNAL_PATHS)


def register(app, public_url):
    def page_view(page):
        return render_template(
            "_keyword_gap_page.html", gap_page=page, gap_groups=None,
            meta_title=page["title"] + " | LaifuDreams", meta_description=page["description"],
            robots_content="index, follow", canonical_url=public_url("/" + page["slug"]),
        )

    def hub_view():
        groups = {
            "Dog portraits and gifts": DATA["pages"][:4],
            "Breed wallpapers": DATA["pages"][4:],
            "Journal guides": DATA["journal"],
        }
        return render_template(
            "_keyword_gap_page.html", gap_page=None, gap_groups=groups,
            meta_title="Dog Wallpaper, Pet Art & Gift Guides | LaifuDreams",
            meta_description="Explore breed wallpapers, compare dog portrait styles, find thoughtful pet keepsakes, and read practical dog guides.",
            robots_content="index, follow", canonical_url=public_url(HUB),
        )

    app.add_url_rule(HUB, "laifu_gap_hub", hub_view)
    for page, path in zip(DATA["pages"], PAGE_PATHS):
        app.add_url_rule(path, "laifu_gap_" + page["slug"], page_view, defaults={"page": page})
