"""Public animal categories shared with the legacy aggregate collection."""

ANIMAL_GROUPS = ("animals", "dogs", "cats", "birds", "fish")
BETTA_SLUG = "betta-dreams-wallpaper-pack-coral-bloom-edition"
BETTA_DRAFT_SLUG = "betta-dreams-coral-bloom-wallpaper-pack"


def category_scope(slug):
    matches = ANIMAL_GROUPS if slug == "animals" else (slug,)
    return "c.visible=1 AND c.slug IN (" + ", ".join("?" for _ in matches) + ")", matches
