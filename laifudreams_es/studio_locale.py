"""Spanish presentation for the existing private Preview Studio route."""
from html import escape, unescape
from html.parser import HTMLParser
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from flask import request


STUDIO = "/preview-studio/beta"
SPANISH = STUDIO + "?lang=es"
COPY = {
    "Preview Studio Beta | LaifuDreams": "Estudio de vista previa · Beta | LaifuDreams",
    "Skip to content": "Saltar al contenido",
    "LaifuDreams PET WALLPAPERS · CUSTOM PET ART": "LaifuDreams · Fondos y retratos de mascotas",
    "LaifuDreams logo": "Logo de LaifuDreams",
    "PET WALLPAPERS · CUSTOM PET ART": "FONDOS Y RETRATOS DE MASCOTAS",
    "Primary navigation": "Navegación principal",
    "Free Pet Preview": "Vista previa gratis",
    "Custom Pet Art": "Retratos de mascotas",
    "Wallpaper Packs": "Fondos de pantalla",
    "Free Wallpapers": "Fondos gratis",
    "Quiz & Guides": "Quiz y guías",
    "Pet wallpaper quiz": "Quiz de fondos (en inglés)",
    "Pet art & breed guides": "Guías de razas y arte",
    "Wallpaper setup guides": "Cómo colocar tu fondo",
    "Journal & Videos": "Diario y videos",
    "Journal": "Diario",
    "Videos": "Videos (en inglés)",
    "My Wallpapers": "Mis fondos (en inglés)",
    "Menu": "Menú",
    "PREVIEW STUDIO · FREE PUBLIC BETA": "ESTUDIO DE VISTA PREVIA · BETA GRATUITA",
    "See your pet before you pay.": "Mira a tu mascota antes de pagar.",
    "Choose a look and turn a favorite pet photo into a private preview.": "Elige un estilo y convierte una foto de tu mascota en una vista previa privada.",
    "Preview Studio availability": "Disponibilidad del estudio",
    "Accepting new previews": "Aceptamos nuevas vistas previas",
    "Our art engine is busy right now. Your turn will start automatically.": "El sistema está ocupado. Tu turno empezará automáticamente.",
    "The shared art engine is busy. Your turn will start automatically.": "El sistema está ocupado. Tu turno empezará automáticamente.",
    "Choose a pet photo": "Elige una foto de tu mascota",
    "JPEG, PNG or WebP · Up to 25 MiB": "JPEG, PNG o WebP · Hasta 25 MiB",
    "Bernie’s transformation": "La transformación de Bernie",
    "Original photo → finished wallpaper": "Foto original → Fondo terminado",
    "Choose your pet’s look": "Elige un estilo para tu mascota",
    "Bold Cartoon": "Dibujo animado",
    "Bright color and crisp lines": "Colores vivos y líneas definidas",
    "Watercolor Keepsake": "Recuerdo en acuarela",
    "Soft washes of color": "Capas suaves de color",
    "Storybook Portrait": "Retrato de cuento",
    "Soft storybook shading": "Sombras suaves, como en un cuento",
    "Studio style examples. Your preview will vary.": "Ejemplos de estilos. Tu vista previa será distinta.",
    "Pet photos only. An admin may review your photo privately. Active copies expire after seven days.": "Solo fotos de mascotas. Un administrador puede revisar tu foto en privado. Las copias activas caducan a los siete días.",
    "Privacy policy": "Política de privacidad",
    "I’m 18 or older, have permission to use this pet photo, and agree to private processing and retention. I’ll upload only an appropriate pet photo.": "Tengo al menos 18 años y permiso para usar esta foto. Acepto su procesamiento y conservación en privado. Solo subiré una foto apropiada de mi mascota.",
    "Create my free preview": "Crear mi vista previa gratis",
    "Your free preview is a private, watermarked sample.": "Tu vista previa gratis es privada y lleva marca de agua.",
    "Get a finished phone wallpaper made for your screen from $19.99": "Consigue un fondo terminado para tu teléfono desde 19,99 USD",
    "Photo handling and beta limits": "Uso de fotos y límites de la beta",
    "Pet photos only: no people, personal documents or sensitive information.": "Solo fotos de mascotas: evita las personas, los documentos personales y la información sensible.",
    "We process an optimized copy on our own computers. The LaifuDreams administrator may view your uploaded photo and generated preview privately for quality and troubleshooting.": "Procesamos una copia optimizada en nuestros equipos. El administrador puede ver en privado la foto y la vista previa para revisar la calidad y resolver problemas.",
    "Our main copies expire after seven days, or you can delete them yourself once processing finishes. Temporary working files on our generation computer are scheduled for removal 30 minutes after the shared queue goes idle; outages can delay cleanup.": "Las copias principales caducan a los siete días. También puedes eliminarlas cuando termine el procesamiento. Los archivos temporales se programan para borrarse 30 minutos después de que la cola quede vacía. Las interrupciones pueden retrasar esa limpieza.",
    "Your preview is not published, and AI results may be imperfect.": "Tu vista previa se mantiene privada. El resultado de la IA puede tener imperfecciones.",
    "You can request two free previews per browser in a rolling 24-hour period. The studio also has a shared daily limit. Check availability before uploading.": "Puedes pedir dos vistas previas gratis por navegador en un período móvil de 24 horas. El estudio también tiene un límite diario para todo el sitio. Consulta la disponibilidad antes de subir tu foto.",
    "Details are in our": "Consulta los detalles en nuestra",
    "page.": ".",
    "Upload and preview details": "Formatos y detalles de la vista previa",
    "Upload a JPEG, PNG or WebP up to 25 MiB and 50 megapixels. Your image is automatically optimized for generation. New public previews are designed for a portrait phone screen (432 × 768 pixels, 9:16). Full-resolution wallpapers are available separately.": "Sube un JPEG, PNG o WebP de hasta 25 MiB y 50 megapíxeles. Optimizamos la imagen automáticamente. Las vistas previas nuevas tienen formato vertical para teléfono (432 × 768 píxeles, 9:16). Los fondos en resolución completa se venden por separado.",
    "Uploading and preparing your pet photo…": "Subiendo y preparando tu foto…",
    "Please keep this page open until your request is accepted.": "Mantén abierta esta página hasta que se acepte la solicitud.",
    "One photo. All their personality.": "Una foto con toda su personalidad.",
    "Bernie’s original photo": "Foto original de Bernie",
    "Bernie’s real photo": "Foto real de Bernie",
    "Bernie’s finished illustrated wallpaper": "Fondo ilustrado de Bernie",
    "Bernie’s illustrated blue phone wallpaper": "Fondo azul ilustrado de Bernie para teléfono",
    "His finished wallpaper": "Su fondo terminado",
    "See the blue bow tie and tan eyebrows carry through.": "Fíjate en cómo se conservan la pajarita azul y las cejas color canela.",
    "Already created a preview? Retrieve it here.": "¿Ya creaste una vista previa? Recupérala aquí.",
    "Private recovery code": "Código privado de recuperación",
    "Retrieve preview": "Recuperar vista previa",
    "Preview Studio": "Estudio de vista previa",
    "Privacy": "Privacidad",
    "Home": "Inicio",
    "Waiting in queue": "En espera",
    "Generating artwork": "Creando tu ilustración",
    "Your preview is being generated.": "Estamos creando tu vista previa.",
    "Your preview is ready": "Tu vista previa está lista",
    "Your preview is ready.": "Tu vista previa está lista.",
    "Download preview": "Descargar vista previa",
    "Delete preview": "Eliminar vista previa",
    "Create another preview": "Crear otra vista previa",
    "Recovery code": "Código de recuperación",
    "Your private preview": "Tu vista previa privada",
    "Photo received": "Foto recibida",
    "Private preview ready": "Vista previa privada lista",
    "Preview stages": "Etapas de la vista previa",
    "Preview progress": "Progreso de la vista previa",
    "Creating your artwork · Time estimate coming soon": "Estamos creando la ilustración. Pronto verás el tiempo estimado.",
    "This progress bar is an estimate based on elapsed time.": "La barra indica un progreso aproximado según el tiempo transcurrido.",
    "Keep this page open or return with your private recovery code. Your request will continue automatically.": "Mantén abierta la página o vuelve con tu código privado de recuperación. Tu solicitud seguirá procesándose.",
    "Your watermarked pet artwork": "Ilustración de tu mascota con marca de agua",
    "Watermarked artwork preview. New public previews are created in portrait phone format; finished wallpaper packages are delivered separately.": "Vista previa con marca de agua. Las nuevas vistas previas tienen formato vertical para teléfono. Los paquetes terminados se entregan por separado.",
    "Love it? Pocket Star turns your pet into a finished phone wallpaper, with a custom illustration, a review preview and one round of minor edits.": "¿Te gusta el resultado? Pocket Star convierte la foto de tu mascota en un fondo terminado para tu teléfono. Incluye una ilustración personalizada, una vista previa para revisar y una ronda de ajustes menores.",
    "See Pocket Star · $19.99": "Ver Pocket Star · 19,99 USD",
    "Compare all wallpaper packages": "Comparar los paquetes personalizados",
    "Explore finished wallpaper packages": "Ver los paquetes personalizados",
    "Save your private recovery code. You will need it to get your preview back, so keep it to yourself:": "Guarda tu código privado. Lo necesitarás para recuperar la vista previa. No lo compartas:",
    "Start another preview": "Crear otra vista previa",
    "Delete this private preview and photo": "Eliminar esta vista previa y la foto",
    "Confirm permission and private processing terms.": "Confirma que tienes permiso y acepta las condiciones del procesamiento privado.",
    "Choose a photo.": "Elige una foto.",
    "Invalid or expired preview code.": "El código de recuperación no es válido o ha caducado.",
    "Beta temporarily paused.": "La beta está pausada temporalmente.",
    "Generation stopped. Please try later.": "La creación se interrumpió. Vuelve a intentarlo más tarde.",
    "Your Pet Dream is ready!": "¡Tu vista previa está lista!",
}


PATHS = {
    "/": "/es/",
    STUDIO: SPANISH,
    "/preview-studio": SPANISH,
    "/your-pet-dreams": "/es/retratos-personalizados-de-mascotas",
    "/shop": "/es/tienda",
    "/free-wallpapers": "/es/fondos-gratis",
    "/privacy": "/es/privacidad",
    "/guides": "/es/guias",
    "/pet-art-guides": "/es/guias",
    "/blog": "/es/diario",
    "/contact": "/es/contacto",
    "/static/js/laifudreams-theme-v1.js": "/es/assets/theme.js",
    "/static/preview-phone-v37i.js": "/es/assets/estudio-v1.js",
}
ATTR = re.compile(r"""(?P<space>\s+)(?P<key>[-\w:]+)\s*=\s*(?P<quote>["'])(?P<value>.*?)(?P=quote)""", re.S)
COUNTS = re.compile(r"(\d+) generating · (\d+) waiting")


def studio_redirect(location):
    parsed = urlsplit(location)
    if parsed.netloc or parsed.scheme or parsed.path != STUDIO:
        return location
    query = [(k,v) for k,v in parse_qsl(parsed.query, keep_blank_values=True) if k != "lang"]
    return urlunsplit(("", "", STUDIO, urlencode([*query, ("lang", "es")]), parsed.fragment))


class StudioMarkup(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.output = []
        self.literal_tag = None

    def start(self, tag):
        raw = self.get_starttag_text()
        is_language_switch = any(
            match["key"].lower() == "class" and "ld-switch" in unescape(match["value"]).split()
            for match in ATTR.finditer(raw)
        )

        def rewrite(match):
            key = match["key"].lower()
            value = unescape(match["value"])
            revised = value
            if tag == "html" and key == "lang":
                revised = "es"
            elif (tag == "a" and key == "href" and not is_language_switch) or (tag == "script" and key == "src"):
                path, sep, fragment = value.partition("#")
                if path == "/your-pet-dreams" and fragment == "ld-quick-compare":
                    fragment = "paquetes"
                revised = PATHS.get(path, path) + sep + fragment
            elif tag == "form" and key == "action" and value == STUDIO:
                revised = SPANISH
            elif key in {"aria-label", "alt", "title", "placeholder"}:
                revised = COPY.get(value, value)
            return match[0] if revised == value else match["space"] + match["key"] + '="' + escape(revised, quote=True) + '"'

        raw = ATTR.sub(rewrite, raw)
        if tag in {"script", "style", "textarea"}:
            self.literal_tag = tag
        self.output.append(raw)

    def handle_starttag(self, tag, attrs):
        self.start(tag)

    def handle_startendtag(self, tag, attrs):
        self.start(tag)

    def handle_endtag(self, tag):
        if self.literal_tag == tag:
            self.literal_tag = None
        self.output.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.literal_tag and data.strip():
            text = data.strip()
            revised = COPY.get(text)
            if revised is None:
                counts = COUNTS.fullmatch(text)
                if counts:
                    revised = f"{counts[1]} en creación · {counts[2]} en espera"
            if revised is not None:
                data = data.replace(text, escape(revised), 1)
        self.output.append(data)

    def handle_decl(self, data):
        self.output.append(f"<!{data}>")

    def handle_comment(self, data):
        self.output.append(f"<!--{data}-->")

    def handle_entityref(self, name):
        self.output.append(f"&{name};")

    def handle_charref(self, name):
        self.output.append(f"&#{name};")


def localize_studio(response):
    if request.path != STUDIO or request.args.get("lang") != "es":
        return response
    if response.status_code in {301, 302, 303, 307, 308} and response.location:
        response.location = studio_redirect(response.location)
        return response
    if response.mimetype != "text/html" or response.is_streamed or response.headers.get("Content-Encoding"):
        return response
    parser = StudioMarkup()
    parser.feed(response.get_data(as_text=True))
    parser.close()
    html = "".join(parser.output)
    for english, spanish in (("Quiz &amp; Guides", "Quiz y guías"), ("Journal &amp; Videos", "Diario y videos")):
        html = html.replace(">" + english + "<", ">" + spanish + "<")
    response.set_data(html)
    response.headers.pop("ETag", None)
    response.headers["Content-Language"] = "es"
    response.headers["Cache-Control"] = "private, no-store"
    return response
