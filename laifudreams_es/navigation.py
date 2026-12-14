"""Route keys supply navigation in both languages. SEO uses the stricter translation set."""
from flask import request
from .piloto import PILOT, CATALOG, TRANSLATED_PRODUCTS

SOCIAL = (
    ("Facebook", "https://www.facebook.com/profile.php?id=61594501394125"),
    ("Instagram", "https://www.instagram.com/laifudreams/"),
    ("X", "https://x.com/LaifuDreams"),
    ("TikTok", "https://www.tiktok.com/@laifudreams"),
    ("Pinterest", "https://www.pinterest.com/laifudreams/"),
    ("YouTube", "https://www.youtube.com/@laifudreams"),
    ("LinkedIn", "https://www.linkedin.com/company/laifudreams/"),
    ("Tumblr", "https://www.tumblr.com/laifudreams"),
)
WORKFLOWS = {
    "account": "/my-wallpapers",
    "photos": "/your-pet-dreams/photos",
    "track": "/my-pet-dream",
    "studio": "/preview-studio/beta",
}
LOCALIZED = {"studio", "account", "photos", "track"}
LABELS = {
    "inicio": ("Home", "Inicio"), "studio": ("Free Pet Preview", "Vista previa gratis"),
    "retratos": ("Custom Pet Art", "Arte personalizado de mascotas"),
    "gifts": ("Gifts", "Regalos"),
    "tienda": ("Wallpaper Packs", "Paquetes de fondos"),
    "gratis": ("Free Wallpapers", "Fondos gratis"), "lifetime": ("Lifetime Pass", "Pase de por vida"),
    "bundles": ("Wallpaper bundles", "Colecciones de fondos"),
    "quiz": ("Pet wallpaper quiz", "Test de mascotas"), "art-guides": ("Pet art guides", "Guías de arte"),
    "guias": ("Wallpaper guides", "Guías de fondos"), "journal": ("Journal", "Diario"),
    "videos-es": ("Videos", "Videos"), "dog-videos-es": ("Dog videos", "Videos de perros"),
    "account": ("My Wallpapers", "Mis fondos"), "photos": ("Upload photos", "Subir fotos"),
    "track": ("Track my order", "Consultar mi pedido"), "about": ("About LaifuDreams", "Sobre LaifuDreams"),
    "contact": ("Contact", "Contacto"), "ayuda": ("FAQ", "Preguntas frecuentes"),
    "access": ("Accessibility", "Accesibilidad"), "privacidad": ("Privacy", "Privacidad"),
    "envios": ("Terms", "Condiciones"), "refund": ("Refunds", "Reembolsos"),
    "licencia": ("License", "Licencia"), "delivery": ("Digital delivery", "Entrega digital"),
    "reviews": ("Reviews", "Opiniones"), "breeds": ("Browse by breed", "Buscar por raza"),
    "guia": ("Meet Bernie & Jean Pierre", "Conoce a Bernie y Jean Pierre"),
    "daily-drop": ("Daily Paw Drop", "Fondo del día"),
}
GROUPS = (
    (("Shop", "Tienda"), ("tienda", "gratis", "bundles", "gifts", "lifetime", "daily-drop", "breeds")),
    (("Explore", "Explorar"), ("quiz", "art-guides", "guias", "journal", "videos-es", "dog-videos-es", "guia")),
    (("Support", "Ayuda"), ("ayuda", "contact", "photos", "track", "delivery", "access", "reviews", "about")),
    (("Policies", "Políticas"), ("privacidad", "envios", "refund", "licencia")),
)
BY_EN = {v[1]: k for k, v in PILOT.items()}
BY_ES = {v[0]: k for k, v in PILOT.items()}


def workflow(path):
    for key, start in WORKFLOWS.items():
        if path == start or path.startswith(start + "/"):
            return key
    return None


def navigation():
    path = request.path
    flow = workflow(path)
    es = path.startswith("/es/") or (flow in LOCALIZED and request.args.get("lang") == "es")
    index = int(es)
    current = flow or (BY_ES if es else BY_EN).get(path)

    def item(key):
        label = LABELS[key][index]
        if key in WORKFLOWS:
            url = WORKFLOWS[key]
            if es and key in LOCALIZED:
                url += "?lang=es"
            elif es:
                label += " (en inglés)"
        elif key == "access":
            url = ("/es/contacto" if es else "/contact") + "#accessibility-help"
        elif key == "refund":
            url = ("/es/descargas-y-reembolsos" if es else "/terms") + "#refunds"
        else:
            url = PILOT[key][0 if es else 1]
        return (label, url, current == key)

    if flow in LOCALIZED:
        # Only cross-link safe GET entry points. Never copy a code or private query.
        switch = WORKFLOWS[flow] + ("" if es else "?lang=es")
    elif es and current in TRANSLATED_PRODUCTS and current in CATALOG:
        switch = CATALOG[current]["en"]
    elif not es and request.endpoint == "product":
        translated = next((key for key, product in CATALOG.items() if product["en"] == path), None)
        switch = PILOT[translated][0] if translated else PILOT["tienda"][0]
    elif current in PILOT and (current not in TRANSLATED_PRODUCTS or current in CATALOG):
        switch = PILOT[current][1 if es else 0]
    else:
        hub = next((k for prefix, k in (
            ("/videos/", "videos-es"), ("/blog/", "journal"), ("/guides/", "guias"),
            ("/product/", "tienda"), ("/category/", "tienda"),
        ) if path.startswith(prefix)), "inicio")
        switch = PILOT[hub][1 if es else 0]
    sections = [(name[index], [item(key) for key in keys]) for name, keys in GROUPS]
    return dict(es=es, home=item("inicio")[1], switch=switch, sections=sections,
                main=[item(k) for k in ("studio", "retratos")], account=item("account"), social=SOCIAL)

