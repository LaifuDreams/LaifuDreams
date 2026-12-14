#!/usr/bin/env python3
"""Vista previa local del piloto de LaifuDreams."""
import argparse
from datetime import date
from html import escape
from laifudreams_es.editorial import ARTICLES, quiz
from laifudreams_es.editorial_batch import GUIDES, JOURNAL
from laifudreams_es.pages_followup import PAGES as FOLLOWUP, render_followup
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from mimetypes import guess_type
from pathlib import Path
from flask import current_app, has_request_context
from laifudreams_blog.journal_images import SPANISH_GALLERIES, journal_cover
from urllib.parse import urlsplit

HOST = "https://laifudreams.com"
ASSETS = Path(__file__).resolve().parent / "assets"
ORGANIZATION = {
    "@type": "Organization",
    "@id": HOST + "/#organization",
    "name": "LaifuDreams",
}
OFFICIAL_PROFILES = (
    "https://www.facebook.com/profile.php?id=61594501394125",
    "https://payhip.com/LaifuDreams",
    "https://www.instagram.com/laifudreams/",
    "https://x.com/LaifuDreams",
    "https://www.tiktok.com/@laifudreams",
    "https://www.pinterest.com/laifudreams/",
    "https://www.youtube.com/@laifudreams",
    "https://www.linkedin.com/company/laifudreams/",
    "https://www.tumblr.com/laifudreams",
)

# These stories received their Spanish article galleries on December 13, 2026.
JOURNAL_REVISIONS = dict.fromkeys((
    "aesthetic-dogs", "animal-backgrounds", "before-order", "behind-laifudreams",
    "bernie-photo", "cat-ideas", "choose-wallpaper", "christmas-golden", "corgi-ideas",
    "dachshund-minimal", "device-sizes", "dog-love", "dog-photo-wallpaper", "dog-wallcovering",
    "founder-story", "german-shepherd", "golden-art", "iphone-android", "kawaii-puppies",
    "poodle-coat", "puppy-routine", "ruxpin-nigel", "screen-clock",
), date(2026, 12, 13))
SPANISH_MONTHS = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)
PILOT = {
    "inicio": ("/es/", "/", "Fondos de pantalla y retratos de mascotas", "Fondos ilustrados de perros y gatos y retratos digitales personalizados a partir de una foto."),
    "tienda": ("/es/tienda", "/shop", "Fondos de pantalla de perros y gatos", "Elige un paquete digital para iPhone, Android, tablet y escritorio 4K."),
    "ragdoll": ("/es/producto/fondos-gato-ragdoll", "/product/ragdoll-dreams-fluffy-edition", "Fondos de pantalla de gato Ragdoll", "Ragdoll Dreams — Fluffy Edition. Ilustraciones de gatos de ojos azules para el teléfono, la tablet y el escritorio."),
    "corgi": ("/es/producto/fondos-perro-corgi", "/product/corgi-dreams-wallpaper-pack", "Fondos de pantalla de perro corgi", "Corgi Dreams. Un patrón turquesa de corgis y archivos para teléfono, tablet y escritorio."),
    "retratos": ("/es/retratos-personalizados-de-mascotas", "/your-pet-dreams", "Retratos digitales personalizados de mascotas", "Convierte una foto de tu perro o gato en un fondo ilustrado. Descubre las opciones para teléfono y otros dispositivos."),
    "gifts": ("/es/regalos", "/gifts", "Regalos personalizados con fotos de mascotas", "Regala un fondo ilustrado hecho a partir de una foto. Consulta los paquetes, los plazos y las opciones de entrega digital."),
    "ayuda": ("/es/preguntas-frecuentes", "/faq", "Preguntas frecuentes", "Cómo comprar, descargar y usar los fondos de LaifuDreams y cómo solicitar un retrato."),
    "envios": ("/es/descargas-y-reembolsos", "/terms", "Descargas y reembolsos", "Información sobre la entrega digital, ayuda con tu pedido y condiciones de reembolso."),
    "licencia": ("/es/licencia", "/license", "Licencia de uso personal", "Cómo puedes usar los fondos de pantalla digitales de LaifuDreams."),
    "privacidad": ("/es/privacidad", "/privacy", "Privacidad", "Cómo LaifuDreams trata los datos de compras, fotos de mascotas, cookies y preferencias de privacidad."),
}
PRICE = "3,99 USD"
SAMPLES = "/static/free-wallpapers"
GUIDE_IMAGES = "/static/your-pet-dreams"
OG_IMAGES = {
    "fish-wallpapers": "/static/fish-dreams/coral-bloom-set-v1.webp",
    "lifetime": "/static/brand/lifetime-wallpaper-pass.webp",
    "gifts": "/static/brand/bernie-holiday-gift-v1-800.webp",
    "guia": "/static/your-pet-dreams/bernie-single.webp",
}

EXTRA = {
    "bird-wallpapers": ("/es/fondos-de-aves", "/bird-wallpapers", "Fondos de pantalla de aves", "Explora los fondos ilustrados de aves de LaifuDreams y descubre la colección Pigeon Dreams."),
    "fish-wallpapers": ("/es/fondos-de-peces", "/fish-wallpapers", "Fondos de pantalla de peces", "Descubre Coral Bloom, nuestro primer paquete de fondos ilustrados de peces betta."),
    "breeds": ("/es/fondos-de-perros/razas", "/dog-wallpapers/breeds", "Fondos de perros por raza", "Explora las colecciones ilustradas de perros de LaifuDreams por raza y dispositivo."),
    "art-guides": ("/es/guias-de-arte-de-mascotas", "/pet-art-guides", "Guías de arte de mascotas y fondos de pantalla", "Encuentra ejemplos de retratos, ideas para elegir una raza y guías para instalar tu fondo."),
    "preview": ("/es/vista-previa", "/pet-wallpaper-preview", "Vista previa de tu fondo personalizado", "Prueba cómo se vería tu mascota en un fondo ilustrado antes de comprar."),
    "gratis": ("/es/fondos-gratis", "/free-wallpapers", "Fondos de pantalla de mascotas gratis", "Descarga las muestras gratuitas de Bernie y Jean Pierre y prueba el encuadre en tu pantalla."),
    "lifetime": ("/es/pase-de-por-vida", "/lifetime-pass", "Pase de por vida para fondos de pantalla", "Acceso a los paquetes estándar elegibles de LaifuDreams con un pago único de 99 USD."),
    "gatos": ("/es/fondos-de-gatos", "/cat-wallpapers", "Fondos de pantalla de gatos", "Encuentra un diseño de gato ilustrado o convierte tu propia foto en un fondo personalizado."),
    "animals": ("/es/tienda/animales", "/category/animals", "Fondos ilustrados de animales", "Explora los paquetes digitales de perros, gatos y palomas."),
    "bundles": ("/es/tienda/colecciones", "/category/bundles", "Colecciones de fondos de perros", "Los dos volúmenes de Dog Dreams reúnen diez colecciones cada uno."),
    "guia": ("/es/guias/bernie-y-jean-pierre", "/guides/bernie-and-jean-pierre", "Bernie y Jean Pierre: los perros detrás de los fondos", "Compara las fotos reales de Bernie y Jean Pierre con sus retratos y diseños en varias poses."),
    "guias": ("/es/guias", "/guides", "Guías para tus fondos de pantalla", "Aprende a elegir la foto de tu mascota, recortar un fondo y ajustarlo al reloj y a los iconos."),
    "about": ("/es/acerca-de", "/about", "Acerca de LaifuDreams", "Conoce a Bernie y Jean Pierre y la historia de la tienda de fondos y retratos digitales."),
    "contact": ("/es/contacto", "/contact", "Contacto y ayuda con tu pedido", "Cómo pedir ayuda para una descarga, una compra de Payhip o un pedido personalizado."),
    "delivery": ("/es/entrega", "/delivery", "Cuándo recibes tus fondos", "Entrega inmediata de paquetes digitales y pasos de revisión y entrega para los retratos."),
    "reviews": ("/es/opiniones", "/reviews", "Opiniones y ejemplos de mascotas", "Conoce a Ruxpin y Nigel y encuentra reseñas de los pedidos de LaifuDreams."),
    "journal": ("/es/diario", "/blog", "Diario de LaifuDreams", "Ideas para disfrutar de tu mascota y personalizar la pantalla."),
    "dog-love": ("/es/diario/senales-de-que-tu-perro-te-quiere", "/blog/signs-your-dog-loves-you", "10 señales de que tu perro te quiere", "De acercarse para descansar a invitarte a jugar, conoce diez formas cotidianas de reconocer el vínculo con tu perro."),
}


def ext(path, text):
    return external(path, text + " (en inglés)")


def static_image(path, alt):
    return f'<img src="{path}" alt="{escape(alt)}" loading="lazy">'


def faq_items():
    contact = '<a href="mailto:contact@laifudreams.com">contact@laifudreams.com</a>'
    items = (
        ("¿Cómo descargo mi compra?",
         "<p>En los paquetes de fondos listos para usar, Payhip se encarga del pago y de la entrega inmediata de los archivos. "
         "Después de comprar, usa la página de descarga o abre el enlace de descarga del recibo que Payhip te envía por correo. "
         "Conserva ese correo para poder encontrar tu compra más adelante. "
         "Los pedidos personalizados siguen el proceso de vista previa y aprobación que se describe a continuación.</p>"),
        ("¿Cómo funcionan los pedidos personalizados?",
         f"<p>La descarga inmediata de Payhip incluye las instrucciones del pedido. Usa el {ext('/your-pet-dreams#send-photos', 'borrador de correo para enviar fotos')} "
         "para mandarnos tu número de referencia del pedido, de 1 a 3 fotos nítidas de tu mascota, el tema y los detalles que deben coincidir. "
         "Si pides Pocket Star, indica el modelo de tu teléfono. "
         f"Antes de enviar fotos, lee la {ext('/privacy#pet-photos', 'información sobre fotos y procesamiento con ChatGPT')}. "
         "Verificamos el pago y que las fotos sean utilizables antes de empezar; tu vista previa llega entre 3 y 5 días hábiles después de la confirmación. "
         "Se incluye una ronda de revisión menor y consolidada. "
         "Cuando la apruebes de forma expresa, te enviamos por correo el ZIP final y la guía de instalación en un plazo de dos días hábiles, "
         "o un enlace de descarga privado si el ZIP es demasiado grande para adjuntarlo. "
         "Si prefieres recibir los archivos por separado, pídelo. "
         f"Consulta {link('retratos', 'Retratos personalizados de mascotas')} para ver la oferta actual.</p>"),
        ("No recibí el correo con mi descarga. ¿Qué hago?",
         "<p>Revisa tu carpeta de spam o correo no deseado y la dirección de correo que usaste al pagar. "
         f"Si sigues necesitando ayuda, usa la página {link('contact', 'Contacto y solicitudes')}. "
         "Incluye el nombre del producto, el correo de la compra y el número de pedido, si lo tienes. "
         "Nunca nos envíes tu contraseña ni los datos completos de tu tarjeta de pago.</p>"),
        ("¿Cómo abro el ZIP de un fondo?",
         "<p>Descarga el ZIP y extráelo antes de elegir un fondo. En iPhone o iPad, abre Archivos, busca el ZIP y tócalo para extraer la carpeta. "
         "En Mac, haz doble clic en el ZIP. En Windows, haz clic derecho y elige Extraer todo. "
         "En Android, usa la opción de extracción de tu app de Archivos; el texto exacto depende del dispositivo.</p>"),
        ("¿Cómo pongo la imagen descargada como fondo de pantalla?",
         "<p>Extrae la descarga si es un ZIP y luego elige una imagen en los ajustes de fondo de pantalla de tu dispositivo. "
         f"Nuestra {ext('/guides/wallpaper-setup', 'guía de configuración por dispositivo')} cubre iPhone, iPad, Android, Mac y Windows, "
         "incluidos los problemas comunes de descarga y formato. "
         f"Si se cortan las orejas o el reloj tapa la cara, consulta la {ext('/guides/wallpaper-cropping', 'guía de recorte de fondos')}.</p>"),
        ("¿Qué tamaño debo usar?",
         "<p>Revisa la ficha de cada producto: los tamaños incluidos pueden variar. "
         "En los paquetes con nuestros cinco formatos estándar, usa 1290 × 2796 o 1440 × 3200 para una pantalla de teléfono vertical, "
         "2048 × 2732 para una tablet y 3840 × 2160 para un escritorio panorámico. "
         "La versión cuadrada de 2508 × 2508 sirve para diseños cuadrados o para proyectos de patrón de uso personal. "
         "Son dimensiones de la imagen, no garantizan un ajuste exacto en todos los dispositivos.</p>"),
        ("¿Por qué mi teléfono recorta el fondo?",
         "<p>Cada dispositivo tiene una forma de pantalla distinta y puede ampliar o recortar las imágenes. "
         "Prueba cualquiera de las dos versiones para teléfono incluidas, ajusta la posición o el zoom del fondo "
         "y revisa la pantalla de bloqueo y la de inicio antes de guardar.</p>"),
        ("¿Son productos físicos?",
         "<p>No. Los paquetes de fondos son descargas digitales. No enviamos nada. "
         "La ficha del producto describe los archivos que incluye tu compra.</p>"),
        ("¿Puedo compartir o revender los archivos?",
         "<p>No. A menos que la ficha del producto indique expresamente otra licencia, los archivos son solo para uso personal. "
         "Puedes usarlos en tus propios dispositivos y recortarlos o cambiar su tamaño con ese fin. "
         "No puedes compartirlos, revenderlos, redistribuirlos ni usarlos con fines comerciales. "
         f"Consulta nuestra {link('licencia', 'Licencia de uso personal')}.</p>"),
        ("¿Las vistas previas públicas son iguales que los archivos comprados?",
         "<p>Las vistas previas públicas pueden ser más pequeñas, estar comprimidas, recortadas o tener marca de agua. "
         "Consulta en la ficha del producto las dimensiones y los formatos que incluye la descarga comprada.</p>"),
        ("¿Qué pasa si falta un archivo, está dañado o es incorrecto?",
         "<p>Contáctanos con el nombre del producto, el correo de la compra, el número de pedido si lo tienes y una descripción del problema. "
         "Revisaremos el caso y te ayudaremos a acceder a los archivos descritos en la ficha. "
         "También puedes pedir un reembolso completo por cualquier motivo dentro de los 3 días siguientes a la compra, "
         f"según nuestra {ext('/terms#refunds', 'garantía de satisfacción de 3 días')}. "
         "Esto no limita los derechos que te correspondan como consumidor según la ley aplicable.</p>"),
        ("¿Puedo pedir un reembolso?",
         "<p>Sí. Puedes pedir un reembolso completo por cualquier motivo dentro de los 3 días (72 horas) siguientes a la compra, "
         "incluso después de descargar los archivos.</p>"
         "<p>En los pedidos personalizados, también puedes pedir un reembolso completo antes de que empecemos el arte. "
         "Si no logramos un parecido razonable durante el proceso de vista previa, te ofreceremos un reembolso.</p>"
         f"<p>Escribe a {contact} con tu número de pedido o el correo que usaste al pagar. "
         f"Consulta la {ext('/terms#refunds', 'política de reembolsos completa')}.</p>"),
        ("¿Cómo contacto con el soporte?",
         f"<p>Escribe a {contact} o usa {link('contact', 'Contacto y solicitudes')}. "
         "Intentamos responder en un plazo de 48 horas. Para las consultas de ayuda necesitamos un correo de respuesta válido. "
         "También puedes solicitar allí una raza, un animal, un tema o un estilo.</p>"),
    )
    return items


def faq():
    body = "".join(f"<h2>{question}</h2>{answer}" for question, answer in faq_items())
    return ('<p class="eyebrow">Preguntas frecuentes y ayuda</p><h1>Preguntas frecuentes</h1>'
            '<p class="lead">Respuestas sobre descargas, tamaños, pedidos personalizados y reembolsos.</p>' + body)


def sample_card(name, intro, jpg, alt, sizes):
    rows = "".join(f"<li>{label} · {size}</li>" for label, size in sizes)
    return (
        f'<article class="card"><img src="{SAMPLES}/{jpg}" alt="{escape(alt)}" width="1254" height="1254" loading="lazy">'
        f'<div><p class="eyebrow">Conoce a {name}</p><h2>{name}</h2><p>{intro}</p>'
        f'<a class="button" href="{SAMPLES}/{jpg}" download>Descargar el JPG cuadrado</a>'
        f'<p class="note">Las muestras WebP para teléfono, tablet y horizontal se descargan desde '
        f'{external("/free-wallpapers", "la página en inglés")}.</p>'
        f'<h3>Todos los tamaños</h3><ul class="sizes">{rows}</ul></div></article>'
    )


def free_samples():
    bernie = sample_card(
        "Bernie",
        "Cejas color canela, patas blancas y un fondo azul brillante. Bernie trae una alegre mezcla de corazones, huesos y huellas.",
        "Bernie/Bernie-Portrait-Square-1254x1254.jpg",
        "Muestra del retrato ilustrado de Bernie para fondo de pantalla",
        (("Teléfono", "332 × 720 · WebP"), ("Teléfono alto", "324 × 720 · WebP"), ("Tablet", "540 × 720 · WebP"),
         ("Horizontal", "720 × 405 · WebP"), ("Cuadrado vertical", "1254 × 1254 · JPG")),
    )
    jean = sample_card(
        "Jean Pierre",
        "Una silueta larga y pequeña, tonos canela cálidos y un collar azul. Jean Pierre aporta su encanto a una escena ilustrada de color crema.",
        "Jean-Pierre/Jean-Pierre-Portrait-Square-1254x1254.jpg",
        "Muestra del retrato ilustrado de Jean Pierre para fondo de pantalla",
        (("Teléfono", "324 × 720 · WebP"), ("Tablet", "540 × 720 · WebP"), ("Horizontal", "720 × 405 · WebP"),
         ("Cuadrado con varias poses", "1254 × 1254 · JPG"), ("Cuadrado vertical", "1254 × 1254 · JPG")),
    )
    return f"""<p class="eyebrow">Un pequeño regalo de nuestros perros para tu pantalla</p>
<h1>Conoce a Bernie. Conoce a Jean Pierre.</h1>
<p class="lead">Dos perros de verdad, listos para hacerle compañía a tu pantalla. Elige una muestra gratis y usa las guías de abajo para lograr un buen ajuste.</p>
<p class="note">Descargas gratis · Sin registro · Uso personal</p>
<p>Cada día publicamos un fondo nuevo de perro, gato u otro animalito en el {ext("/daily-paw-drop", "Daily Paw Drop")}.</p>
<div class="grid">{bernie}{jean}</div>
<section class="card padded"><h2>¿No te decides? Llévate a los dos a casa.</h2>
<p>Descarga las 10 imágenes de muestra juntas, organizadas por perro, con las notas de configuración.</p>
<a class="button" href="{SAMPLES}/LaifuDreams-Free-Wallpapers.zip">Descargar todas las muestras</a>
<p>¿Quieres enterarte cuando salgan fondos nuevos? {ext("/#newsletter-title", "Únete a la Dream List")}.</p></section>
<h2>Elige el archivo para tu pantalla</h2>
<p>Las imágenes para teléfono son altas, las de tablet son un poco más anchas y las horizontales sirven para una pantalla ancha. Los JPG cuadrados son otra forma de probar el arte, pero un teléfono normalmente tendrá que recortarlos. Las dimensiones de una muestra describen la imagen, no garantizan que llene todos los dispositivos sin recortes.</p>
<div class="table-wrap"><table><caption>Tamaños de las muestras gratis</caption>
<thead><tr><th>Forma</th><th>Tamaño y formato</th><th>Punto de partida</th></tr></thead><tbody>
<tr><td>Teléfono</td><td>332 × 720 o 324 × 720 WebP</td><td>Una pantalla de teléfono alta. Bernie incluye ambos anchos; Jean Pierre incluye 324 × 720.</td></tr>
<tr><td>Tablet</td><td>540 × 720 WebP</td><td>Una vista previa de tablet vertical; revisa el recorte después de girarla.</td></tr>
<tr><td>Horizontal</td><td>720 × 405 WebP</td><td>Una muestra para pantallas anchas.</td></tr>
<tr><td>Cuadrado</td><td>1254 × 1254 JPG</td><td>Una alternativa cuando tu selector de fondos no acepta WebP.</td></tr>
</tbody></table></div>
<p><strong>Son muestras.</strong> Los archivos WebP miden 720 píxeles en el lado largo; los JPG, 1254 × 1254. Pueden verse más suaves si se amplían en pantallas de alta densidad. Estas descargas no son paquetes de resolución completa ni 4K. Revisa la ficha de cada producto de la tienda para ver las dimensiones de los archivos de pago.</p>
<h2>¿WebP o JPG?</h2>
<p>Prueba primero la muestra WebP alta si tu dispositivo la acepta. Si tu selector de fondos no puede abrir ese formato, elige un JPG de la lista de tamaños de cada perro. Los JPG disponibles son composiciones cuadradas, así que no darán el mismo recorte que el WebP para teléfono. Cambiar la extensión de un archivo no lo convierte de formato ni le añade detalle.</p>
<h2>Pásalo a tu dispositivo</h2>
<ol><li>Descarga una imagen individual, o descarga y extrae el ZIP.</li>
<li>Busca la imagen en Archivos, Descargas, Fotos o Galería, según tu dispositivo.</li>
<li>Elígela en los ajustes de fondo de pantalla y revisa el recorte alrededor de la cara y las orejas.</li>
<li>Revisa la pantalla de bloqueo y la de inicio guardadas, con tu reloj y tus iconos de siempre.</li></ol>
<p>La {ext("/guides/wallpaper-setup", "guía de configuración")} tiene instrucciones separadas para iPhone, iPad, Android, Mac y Windows. Si la imagen se abre pero la mascota queda cortada, la {ext("/guides/wallpaper-cropping", "guía de recorte")} explica qué ajustar.</p>
<h2>Los perros reales detrás de las muestras</h2>
<p>Estos diseños están basados en Bernie y Jean Pierre, cuyas fotografías aparecen junto a sus retratos ilustrados en LaifuDreams. Puedes comparar entre las fotos y el arte detalles como las cejas y las patas de Bernie, o la forma alargada y el hocico más claro de Jean Pierre. Las ilustraciones se crean con ayuda de IA y revisión personal.</p>
<p>{link("guia", "Ver las fotos de referencia, los retratos y los diseños con varias poses →")}</p>
<h2>Que la pantalla se lea bien</h2>
<p>Deja espacio alrededor del reloj al elegir un recorte de retrato. Con un diseño repetido, prueba una posición que mantenga los detalles más cargados lejos de la hora y de los widgets. Revisa la pantalla de bloqueo y la de inicio por separado: la misma imagen puede verse muy distinta detrás de las notificaciones y los iconos de las apps.</p>
<h2>Disfrútalos en tus pantallas</h2>
<p>Estas muestras son para uso personal como fondo de pantalla. Por favor, no las revendas, no las redistribuyas ni las uses con fines comerciales. Si a un amigo le gustarían, comparte esta página para que elija su propia descarga. Lee la {link("licencia", "licencia de uso personal")} o {ext("/contact", "contáctanos")} si necesitas ayuda.</p>
<section class="card padded"><h2>Haz de tu mascota la próxima cara conocida.</h2>
<p>Con Pocket Star, una foto de tu mascota se convierte en un fondo ajustado a tu teléfono. Apruebas una vista previa antes de la entrega. ¿Prefieres un diseño ya hecho? {link("tienda", "Explora los paquetes de fondos")}.</p>
{link("retratos", "Ver el paquete Pocket Star →", "button")}</section>"""


def lifetime_pass():
    return f"""<p><a href="{PILOT["tienda"][0]}">← Volver a la tienda</a></p>
<div class="split"><div>{static_image("/static/brand/lifetime-wallpaper-pass.webp", "Fondo de dálmata en un teléfono, de ragdoll en una tablet y de bulldog francés en un monitor de escritorio")}</div>
<div><h1>Pase de por vida de fondos de pantalla</h1>
<p class="lead">Tus mascotas favoritas en todas tus pantallas. Descarga los paquetes de fondos de LaifuDreams actuales y futuros elegibles desde una sola colección.</p>
<p class="price">99 USD · pago único</p>
<p>Equivale aproximadamente al precio de 25 paquetes elegibles de {PRICE}.</p>
<p id="pass-checkout-language" class="note es-checkout-note">La pantalla de pago y el recibo de Payhip pueden aparecer en inglés.</p>
<a class="button" href="https://payhip.com/b/z3cps" aria-describedby="pass-checkout-language">Conseguir el pase de por vida en Payhip</a>
<p class="note">¿Ya tienes el pase? {ext("/my-wallpapers/sign-in?lang=es", "Abre My Wallpapers")}. El pago y My Wallpapers están en inglés.</p></div></div>
<section class="card padded"><h2>Qué incluye</h2>
<ul><li>Los paquetes estándar elegibles de {PRICE}, actuales y futuros</li>
<li>Descargas digitales para teléfono, tablet y escritorio</li>
<li>Acceso desde una sola cuenta mientras LaifuDreams siga en funcionamiento</li></ul>
<p>Los encargos personalizados de mascotas y los extras de paquetes combinados se venden por separado. Los fondos son para uso personal.</p></section>
<section class="card padded"><h2>Cómo descargar</h2>
<ol><li>Compra el pase en Payhip.</li>
<li>Abre My Wallpapers e inicia sesión con el correo que usaste al pagar.</li>
<li>Toca la portada de un fondo para descargar su ZIP.</li></ol>
<p>{link("contact", "Pide ayuda con tu pedido")}</p></section>
<h2>¿Te conviene el pase?</h2>
<p>Compara el pase con comprar paquetes sueltos si te gusta cambiar de fondo con frecuencia o quieres varias razas. Si solo quieres un diseño, un paquete individual puede ser mejor opción. Explora el {ext("/dog-wallpapers/breeds", "directorio de razas")} y revisa los archivos que figuran en cada producto antes de decidir.</p>
<p>Conserva tu recibo de compra y usa el mismo correo al acceder a tu biblioteca. Si tienes problemas para abrir un ZIP descargado o elegir una imagen, consulta la {ext("/guides/wallpaper-setup", "guía de configuración")}. Si tienes dudas sobre la elegibilidad o el acceso a la cuenta, contacta con soporte antes de comprar. El pase no reemplaza un encargo personalizado de mascota.</p>"""


def dogs_guide():
    base = GUIDE_IMAGES

    def figure(name, alt, caption):
        return f'<figure>{static_image(base + "/" + name, alt)}<figcaption>{caption}</figcaption></figure>'

    bernie = (
        figure("bernie-photo.webp", "Bernie real al aire libre, con cejas color canela, hocico claro y patas delanteras blancas",
               "La foto de referencia muestra la cara y las marcas de las patas delanteras de Bernie.")
        + figure("bernie-single.webp", "Retrato ilustrado de Bernie con un collar azul sobre azul cielo, rodeado de corazones, huesos y huellas",
                 "El retrato conserva esos rasgos reconocibles en un escenario ilustrado más luminoso.")
    )
    jean = (
        figure("jean-photo.webp", "Jean Pierre real junto a una silla al aire libre, con pelaje marrón, cuerpo largo y hocico canoso",
               "La referencia muestra las proporciones de Jean Pierre y el color de su hocico por la edad.")
        + figure("jean-single.webp", "Jean Pierre ilustrado de pie con un collar azul sobre crema, rodeado de corazones rosados y huellas marrones",
                 "La ilustración usa una paleta de pelaje más cálida y un fondo crema.")
    )
    multi = (
        figure("bernie-multi.webp", "Ilustraciones repetidas de Bernie sentado, de pie y acostado sobre un fondo azul",
               "El diseño con varias poses de Bernie repite ilustraciones más pequeñas por toda la escena.")
        + figure("jean-multi.webp", "Ilustraciones repetidas de Jean Pierre en distintas poses sobre un fondo crema",
                 "El diseño repetido de Jean Pierre usa la misma paleta cálida que su retrato.")
    )
    return f"""<p class="eyebrow">Detrás del arte</p>
<h1>Bernie y Jean Pierre: los perros detrás de los fondos</h1>
<p class="lead">Mira las fotos de referencia reales, los retratos y los diseños repetidos, y los detalles que conectan a cada perro con su ilustración.</p>
<p class="note">LaifuDreams · 4 min de lectura · Publicado el 28 de octubre de 2026</p>
<p>Bernie y Jean Pierre son dos perros reales que aparecen en las fotos de referencia, los retratos ilustrados y las muestras gratis de LaifuDreams. Si pones una foto junto a una ilustración terminada, ves en qué consiste la transformación: los rasgos conocidos siguen siendo reconocibles, mientras que el escenario, los colores y las poses pasan a formar parte de un diseño nuevo.</p>
<p>Estos ejemplos sirven para decidir qué pedir en un fondo personalizado. Puedes señalar un diseño de retrato, una escena repetida o un pequeño detalle que quieras conservar en el arte de tu propia mascota.</p>
<h2>Bernie: cejas, hocico claro y patas blancas</h2>
<div class="grid proof">{bernie}</div>
<p>El pelaje oscuro de Bernie se interrumpe con cejas color canela, mejillas y hocico más claros y patas delanteras blancas. En el retrato, esas marcas ayudan a que la cara ilustrada se lea como Bernie. Un collar azul añade otro toque reconocible. El fondo azul cielo suma huellas oscuras, huesos color crema y corazones rosados alrededor del retrato más grande.</p>
<p>El entorno exterior de la foto no se copia en el fondo de pantalla. La ilustración cambia la escena y la pose, y se apoya en los rasgos visibles de la referencia. Por eso una foto nítida de la cara es útil aunque el fondo sea corriente o esté recargado.</p>
<h2>Jean Pierre: una silueta larga y un hocico plateado</h2>
<div class="grid proof">{jean}</div>
<p>El cuerpo largo, las patas cortas y las orejas caídas de Jean Pierre dan a su retrato una silueta distinta. La ilustración usa tonos canela más cálidos y conserva un hocico más claro; el collar azul resalta contra el pelaje. Corazones, huesos y huellas rodean la figura sobre un fondo crema.</p>
<p>El color de una ilustración no será idéntico píxel por píxel al de una fotografía. Si te importan las marcas exactas de tu mascota o sus canas, indícalas cuando envíes las fotos y revísalas con atención en la vista previa.</p>
<h2>¿Un solo retrato o una escena llena de personalidad?</h2>
<div class="grid proof">{multi}</div>
<p>Un solo retrato da casi toda la atención a una cara. Un diseño con varias poses reparte ilustraciones más pequeñas por la pantalla y puede sentirse más juguetón. Ninguno despeja automáticamente todos los relojes o widgets: el recorte final en el dispositivo sigue importando. Compara los formatos en nuestra {ext("/guides/wallpaper-cropping", "guía de recorte")}.</p>
<h2>Cómo funciona el proceso personalizado</h2>
<p>LaifuDreams usa ChatGPT de OpenAI para ayudar a crear las ilustraciones de mascotas, seguido de revisión y ajustes personales. Los pedidos personalizados empiezan con tus fotos y los rasgos que quieres que coincidan. Recibes una vista previa, puedes pedir la revisión menor incluida y apruebas el arte antes de la entrega final. La página del paquete actual explica el alcance y los plazos.</p>
<p>Nuestro ejemplo aparte del gato Fluffy es ficticio y está generado con IA; está marcado como demostración, no como retrato de un cliente. Las fotografías de Bernie y Jean Pierre son ejemplos de mascotas reales. Las fotos de los clientes no se hacen públicas automáticamente como parte de un pedido.</p>
<p>¿Quieres ver cómo se siente el estilo en tu propio dispositivo? {link("gratis", "Descarga las muestras gratis de Bernie y Jean Pierre")}. Para arte con tu mascota como protagonista, empieza con la {ext("/guides/pet-photos", "guía para elegir fotos")} y la página de {link("retratos", "retratos personalizados")}.</p>
<p>{ext("/blog/bernie-photo-to-wallpaper", "Mira cómo la foto de Bernie se convirtió en un fondo, en el Journal")}.</p>
<p>¿Quieres ver más de los perros que inspiran nuestro arte? {ext("/dog-videos", "Mira los videos de perros de LaifuDreams")}.</p>
<h2>Sigue explorando</h2>
<ul>
<li>{ext("/guides/pet-photos", "Cómo elegir fotos para tu fondo personalizado de mascota")}</li>
<li>{ext("/guides/wallpaper-cropping", "Conserva las orejas. Deja espacio para el reloj")}</li>
<li>{ext("/guides/wallpaper-setup", "Cómo poner un fondo de pantalla en tu teléfono, tablet o computadora")}</li>
<li>{ext("/guides/print-your-pet-wallpapers", "Cómo imprimir fondos de mascotas y hacer un calendario casero")}</li>
<li>{link("gratis", "Prueba las muestras de fondos gratis")}</li></ul>"""




def extra_content(key):
    if key in {"animals","bundles","gatos"}:
        return f'<h1>{EXTRA[key][2]}</h1><p class="lead">{EXTRA[key][3]}</p>{catalog_grid(key)}<p>{link("retratos","Pide un fondo con tu propia mascota")} · {link("tienda","Ver todo el catálogo")}</p>'
    if key == "preview":
        return f"""<h1>Prueba un fondo con tu mascota</h1><p class="lead">Sube una foto y mira una ilustración privada con marca de agua antes de elegir un paquete.</p>
<div class="grid proof"><figure>{artwork("/es/assets/bernie-foto.webp","Foto original de Bernie")}<figcaption>Foto original</figcaption></figure>
<figure>{artwork("/es/assets/bernie-ilustrado.webp","Fondo ilustrado de Bernie")}<figcaption>Fondo ilustrado</figcaption></figure></div>
<h2>Prepara una buena foto</h2><ol><li>Usa una foto nítida con buena luz, donde se vean los ojos y las marcas del pelaje.</li><li>Deja espacio alrededor de la cabeza para el reloj y los iconos.</li><li>Elige un estilo y revisa si se reconoce su expresión. La herramienta muestra si hay cupos.</li></ol>
<a class="button" href="/preview-studio/beta?lang=es">Abrir el estudio</a> <p>{link("privacidad","Privacidad de las fotos")} · {link("retratos","Ver los paquetes disponibles")}</p>"""
    if key == "guias":
        return f'<h1>Guías para tus fondos de pantalla</h1><p class="lead">Elige una foto, instala el fondo y ajusta el recorte.</p>{reading_cards((*GUIDES, "guia"))}<p>{link("gratis","Practicar con muestras gratis")} · {link("art-guides","Explorar las guías de arte y razas")}</p>'
    if key == "art-guides":
        return f'<h1>Guías de arte de mascotas y fondos de pantalla</h1><p class="lead">Encuentra un dibujo que combine con tu pantalla o prepárate para encargar un retrato.</p><h2>Retratos y fotos</h2>{reading_cards(("guia","photo-guide","bernie-photo","ruxpin-nigel"))}<h2>Instalar y ajustar</h2>{reading_cards(("setup-guide","crop-guide","print-guide"))}<h2>Estilos de retrato y recuerdos</h2>{reading_cards(("portrait-styles","painted-portraits","gift-after-loss","memorial-gifts"))}<h2>Fondos por raza</h2>{reading_cards(("bichon-poodle","bichon-mix","cross-name","white-poochon","cavoodle","spoodle"))}<p>{link("breeds","Explorar las razas de perros")} · {link("gatos","Ver fondos de gatos")} · {link("journal","Abrir el Diario")}</p>'
    if key == "breeds":
        items = "".join(f'<li><a href="{catalog_path(slug)}">{escape(item["title"])}</a></li>'
                        for slug, item in catalog_entries(key))
        return f'<h1>Fondos de perros por raza</h1><p class="lead">Compara retratos individuales y patrones en las colecciones para teléfono, tablet y computadora.</p><h2>Explora las razas</h2><ul class="es-breed-list">{items}</ul><h2>Qué archivo elegir</h2><p>{link("device-sizes","Compara los tamaños")} y {link("crop-guide","ajusta el recorte")} cerca del reloj y los iconos.</p><p>{link("retratos","Crear un fondo con tu propio perro")} · {link("tienda","Ver todos los animales")}</p>'
    if key == "about":
        return f"""<h1>Dos perros, una persona y ganas de crear</h1><p>LaifuDreams es el estudio de Jordan Kinsley en Titusville, Florida. Empezó con una idea sencilla: que al encender el teléfono apareciera un detalle que diera alegría.</p>
<h2>Conoce a Bernie y Jean Pierre</h2><p>Bernie luce su pajarita azul en algunos ejemplos del estudio. Jean Pierre, un perro salchicha, también aparece en las muestras gratuitas.</p>
<h2>Ilustraciones revisadas</h2><p>El proceso combina herramientas de IA con revisión personal. En un pedido personalizado puedes señalar qué marcas o expresiones quieres reconocer en el resultado.</p>
<p>{link("gratis","Conocer a los perros en las muestras")} · {link("retratos","Ver retratos personalizados")} · {link("contact","Contactar con el estudio")}</p>"""
    if key == "contact":
        return f"""<h1>¿En qué podemos ayudarte?</h1><p>Escribe a <a class="button" href="mailto:contact@laifudreams.com">contact@laifudreams.com</a> para pedir ayuda con una descarga, un pedido o el acceso a tu biblioteca.</p>
<h2>Qué incluir en tu mensaje</h2><p>Indica el nombre del paquete o el número de pedido, el correo que usaste al pagar y lo que estabas intentando hacer. Si el problema es visual, puedes enviar una captura.</p>
<h2 id="accessibility-help">Accesibilidad</h2><p>Si algo te impide usar la página, indícanos en qué pantalla ocurre y con qué dispositivo o tecnología de asistencia.</p>
<p>{link("ayuda","Preguntas frecuentes")} · <a href="#formulario">Abrir el formulario de contacto</a></p>"""
    if key == "delivery":
        return f"""<h1>Cuándo recibes tus fondos</h1><h2>Paquetes listos para descargar</h2><p>Payhip muestra un enlace al pagar y lo envía también por correo. Descarga y abre el ZIP para ver los archivos de cada dispositivo.</p>
<h2>Pedidos personalizados</h2><ol><li>Elige el paquete y completa el pago.</li><li>Envía de una a tres fotos nítidas y señala las marcas que quieres conservar.</li><li>Recibirás una vista previa en 3–5 días hábiles después de confirmar el pago y recibir fotos utilizables. Se incluye una ronda de ajustes menores.</li><li>Los archivos finales se entregan en privado en los dos días hábiles posteriores a tu aprobación.</li></ol>
<h2>Si perdiste el enlace</h2><p>Entra en Mis fondos con el correo que usaste en Payhip. Si la descarga aún figura pendiente, abre el enlace del recibo. El código de seguimiento de un encargo personalizado es diferente del código para entrar en la biblioteca.</p>
{external("/my-wallpapers/sign-in?lang=es","Abrir Mis fondos","button")}
<h2>Regalos y problemas de descarga</h2><p>Consulta con el estudio si necesitas un retrato personalizado para una fecha concreta. Si no encuentras un archivo, revisa el correo no deseado y escribe con el nombre del paquete y tu correo de compra.</p>
<p>{link("contact","Pedir ayuda")} · {link("envios","Ver información sobre reembolsos")}</p>"""
    if key == "reviews":
        return f"""<h1>Opiniones y ejemplos de mascotas</h1><h2>Ruxpin y Nigel</h2><p>Dos perros de un mismo hogar pueden dar lugar a ilustraciones muy distintas. En la página original puedes ver fotos, ejemplos terminados y las opiniones en su idioma original.</p>
{external("/reviews","Ver las opiniones y ejemplos (en inglés)","button")} <p>{link("retratos","Ver opciones de retrato")}</p>"""
    if key == "journal":
        groups = (
            ("Fondos, colores y razas", ("aesthetic-dogs","animal-backgrounds","choose-wallpaper","cat-ideas","kawaii-puppies","corgi-ideas","german-shepherd","dachshund-minimal","golden-art","christmas-golden","dog-wallcovering")),
            ("Fotos, retratos y el estudio", ("before-order","dog-photo-wallpaper","bernie-photo","ruxpin-nigel","behind-laifudreams","founder-story")),
            ("Instalación y encuadre", ("iphone-android","device-sizes","screen-clock")),
            ("Convivir con tu perro", ("dog-love","poodle-coat","puppy-routine")),
        )
        sections = "".join(f"<section><h2>{heading}</h2>{reading_cards(entries, illustrated=True)}</section>" for heading,entries in groups)
        return f'<h1>Diario de LaifuDreams</h1><p class="lead">Historias de mascotas, ideas para tus fotos y consejos para personalizar tus pantallas.</p>{sections}<p>{link("guias","Ver las guías de uso")} · {external("/blog","Leer en inglés")}</p>'
    signals = (
        ("Te acompaña de una habitación a otra", "A veces quiere estar cerca mientras haces lo de siempre. Fíjate también en si puede descansar a ratos por su cuenta."),
        ("Te mira con una expresión tranquila", "Una mirada suave y un cuerpo relajado son distintos de una mirada fija con el cuerpo tenso."),
        ("Se apoya en ti", "Hay perros que buscan el contacto apoyando el hombro o sentándose junto a tu pierna. Deja que se acerque a su ritmo."),
        ("Te trae su juguete favorito", "Puede ser una invitación a jugar o una manera de compartir un momento contigo."),
        ("Elige dormir cerca", "Se acomoda donde puede descansar sin perderte de vista. Cada perro tiene sus preferencias de espacio y contacto."),
        ("Se alegra cuando vuelves", "Algunos corren a la puerta. Otros se acercan despacio y mueven la cola. Observa lo que es habitual en el tuyo."),
        ("Te busca con la mirada en los paseos", "Puede detenerse o voltear hacia ti antes de seguir explorando. Dale tiempo para olfatear y elegir hacia dónde mirar."),
        ("Se relaja en tu presencia", "Estirarse o dormirse cerca también puede ser una señal de comodidad, aunque no busque caricias."),
        ("Acude a ti cuando algo le sorprende", "Puedes darle tiempo y espacio y dejar que decida cuándo volver a explorar."),
        ("Elige tu compañía aunque no pase nada", "A veces el vínculo se nota en los momentos tranquilos: se queda a tu lado mientras lees, descansas o trabajas."),
    )
    entries = journal_gallery(key, 0) + "".join(
        f"<h2>{i}. {title}</h2><p>{body}</p>{journal_gallery(key, i)}"
        for i, (title, body) in enumerate(signals, 1)
    )
    return f"""<article><h1>10 señales de que tu perro te quiere</h1><p class="lead">Puedes reconocer el vínculo en lo que tu perro elige hacer contigo un día cualquiera. Observa su comportamiento habitual y el contexto de cada gesto.</p>
{journal_revision_byline(key)}
{entries}<h2>Cinco maneras de cuidar el vínculo</h2><ol><li>Déjalo elegir cuándo acercarse.</li><li>Juega a lo que le gusta.</li><li>Deja tiempo para olfatear durante el paseo.</li><li>Premia las conductas que quieres fomentar.</li><li>Respeta su descanso y su espacio.</li></ol>
<h2>¿Y si no le gustan las caricias?</h2><p>El contacto físico es solo una forma de compartir tiempo. Tu perro puede buscarte para jugar, caminar o simplemente estar cerca.</p>
<p>{link("journal","Volver al diario")} · {link("retratos","Lleva el rostro de tu perro a tu pantalla")}</p></article>"""


TRANSLATED_PRODUCTS = json.loads((Path(__file__).resolve().parent / "catalog.json").read_text(encoding="utf-8"))
if __package__:
    from .commerce import catalog_source
else:
    from commerce import catalog_source
TRANSLATED_PRODUCTS.setdefault("pez-betta-coral-bloom", {
    "en": "/product/betta-dreams-wallpaper-pack-coral-bloom-edition",
    "title": "Fondos de pez betta — Coral Bloom",
    "description": "Un pez betta coral con aletas fluidas, fondo malva y destellos turquesa. Incluye fondos para teléfono, tablet y escritorio, y un patrón cuadrado.",
    "name": "Betta Dreams — Coral Bloom",
    "group": "fish",
})
CATALOG = catalog_source(TRANSLATED_PRODUCTS)

EDITORIAL = {**ARTICLES, **JOURNAL, **GUIDES}
PILOT.pop("ragdoll")
PILOT.pop("corgi")
PILOT.update(EXTRA)
PILOT.update({key: record[:4] for key, record in FOLLOWUP.items()})
PILOT.update({key:record[:4] for key,record in EDITORIAL.items()})
PILOT["quiz"] = ("/es/quiz-de-mascotas", "/static/pet-lock-screen-quiz.html",
                 "Quiz de personalidad de tu mascota",
                 "Responde cinco preguntas y encuentra un estilo para el fondo de pantalla de tu mascota.")
for slug, row in TRANSLATED_PRODUCTS.items():
    segment = slug if slug.startswith("coleccion-") else "fondos-" + slug
    PILOT[slug] = ("/es/producto/" + segment, row["en"], row["title"], row["description"])
BY_PATH = {page[0]: key for key, page in PILOT.items()}
TRANSLATION_KEYS = frozenset((
    "bird-wallpapers", "fish-wallpapers",
    "inicio", "tienda", "retratos", "gifts", "ayuda", "preview", "lifetime", "animals", "bundles",
    "about", "contact", "delivery", "gratis", "guia", "quiz", "breeds", "art-guides",
    "journal", "guias", "dog-love", "licencia", "envios", "privacidad",
    *(k for k in FOLLOWUP if k not in {"videos-es", "dog-videos-es"}), *EDITORIAL, *TRANSLATED_PRODUCTS,
))


def link(key, text, cls=""):
    return f'<a class="{cls}" href="{PILOT[key][0]}">{text}</a>'


def external(path, text, cls=""):
    return f'<a class="{cls}" href="{HOST}{path}">{text}</a>'


def figures(kind, alt):
    return f'<img src="/es/assets/{kind}" alt="{escape(alt)}" width="960" height="960">'


def nav(key, mobile=False):
    current = ' aria-current="page"'

    def item(target,label):
        return f'<a href="{PILOT[target][0]}"{current if key == target else ""}>{label}</a>'

    def group(title,options):
        return f'<details class="es-nav-group"><summary>{title}</summary><div class="es-nav-links">{options}</div></details>'

    options = (
        item("inicio","Inicio") + item("preview","Vista previa") + item("retratos","Retratos")
        + group("Fondos", item("tienda","Tienda") + item("gratis","Fondos gratis") + item("daily-drop","Fondo del día") + item("lifetime","Pase de por vida"))
        + group("Explorar", item("journal","Diario") + item("quiz","Quiz de mascotas") + item("guias","Guías")
                + item("videos-es","Videos"))
        + item("ayuda","Ayuda")
    )
    body = f'<nav aria-label="Navegación principal">{options}</nav>'
    return f'<details class="mobile-nav"><summary>Menú</summary>{body}</details>' if mobile else body.replace("<nav ", '<nav class="desktop-nav" ', 1)


def catalog_path(slug):
    return "/es/producto/" + (slug if slug.startswith("coleccion-") else "fondos-" + slug)


def money(price):
    return f"{float(price):.2f}".replace(".", ",") + " USD"


def artwork(src, alt, lazy=True):
    loading = ' loading="lazy" decoding="async"' if lazy else ' fetchpriority="high" decoding="async"'
    return f'<img src="{escape(src, quote=True)}" alt="{escape(alt, quote=True)}"{loading}>'


def cover_image(src, alt, *, detail=False):
    if not src:
        return '<span class="es-cover-placeholder">Vista previa no disponible</span>'
    default = 960 if detail else 640
    if src.startswith("/static/products/") and "?" not in src:
        sizes = "(max-width: 620px) 90vw, 450px" if detail else "(max-width: 530px) 90vw, (max-width: 830px) 45vw, 355px"
        widths = (320, 640, 960) if detail else (320, 640)
        variants = ", ".join(f"{src}?w={width} {width}w" for width in widths)
        image = artwork(f"{src}?w={default}", alt, lazy=not detail)
        return image[:-1] + f' srcset="{escape(variants, quote=True)}" sizes="{sizes}">'
    return artwork(src, alt, lazy=not detail)


def product_card(slug):
    if slug not in CATALOG:
        return ""
    d = CATALOG[slug]
    url = catalog_path(slug)
    name = escape(d["name"])
    return f'''<article class="card" data-catalog-group="{escape(d["group"])}" data-ld-item-id="{d.get('id', '')}" data-ld-item-price="{escape(str(d['price']), quote=True)}">
<a class="es-card-cover" href="{url}" aria-label="Ver {escape(d["name"], quote=True)}" tabindex="-1">{cover_image(d["art"], "")}</a>
<div><h3><a href="{url}">{name}</a></h3><p>{escape(d["description"])}</p>
<p class="price">{money(d["price"])}</p></div></article>'''


CATALOG_LIST_GROUPS = {
    "tienda": None,
    "animals": {"dogs", "cats", "birds", "fish"},
    "bundles": {"bundles"},
    "gatos": {"cats"},
    "breeds": {"dogs"},
}


def catalog_entries(key):
    groups = CATALOG_LIST_GROUPS[key]
    entries = [(slug, item) for slug, item in CATALOG.items()
               if groups is None or item["group"] in groups]
    if key == "breeds":
        entries.sort(key=lambda entry: entry[1]["title"].casefold())
    return entries


def catalog_grid(key):
    cards = "".join(product_card(slug) for slug, _ in catalog_entries(key))
    return '<div class="grid catalog-grid ld-v4-catalog">' + cards + '</div>'


def storefront():
    return f'''<section class="es-shop-intro">
<h1>Paquetes de fondos de mascotas</h1>
<p class="lead">Encuentra tu raza favorita o descubre una colección para cambiar de fondo cuando quieras.</p>
<nav class="catalog-tabs" aria-label="Explorar el catálogo">{link("breeds","Buscar por raza","quiet")}
{link("gratis","Probar un fondo gratis","quiet")} {link("lifetime","Ver el pase de por vida","quiet")}</nav>
</section>
<div class="es-shop-catalog" id="es-shop-catalog">
<div class="es-shop-filters card padded" role="search" aria-label="Buscar fondos" hidden>
<label>Raza o nombre del paquete <input id="es-catalog-query" type="search" placeholder="Por ejemplo, caniche o husky" autocomplete="off"></label>
<label>Tipo de fondo <select id="es-catalog-category">
<option value="">Todos los fondos</option><option value="dogs">Perros</option><option value="cats">Gatos</option>
<option value="birds">Aves</option><option value="fish">Peces</option><option value="bundles">Colecciones</option></select></label>
<button type="button" class="quiet">Limpiar filtros</button>
</div>
<p class="es-shop-count" role="status" aria-atomic="true">{len(CATALOG)} paquetes y colecciones</p>
<p class="es-shop-empty" hidden>No encontramos fondos con esos filtros. Prueba otra raza o busca en todas las categorías.</p>
{catalog_grid("tienda")}
</div>
<p>{link("animals","Todos los fondos de animales")} · {link("gatos","Fondos de gatos")} · {link("bird-wallpapers","Fondos de aves")} · {link("fish-wallpapers","Fondos de peces")} · {link("bundles","Ver las colecciones")}</p>
<p>{link("retratos","¿Quieres un fondo con tu propia mascota?")}</p>'''


def translate_file_name(text):
    names = (
        ("One ZIP download with 5 PNG wallpapers featuring Storm on a blue snowflake background.", "Un ZIP con cinco fondos PNG de Storm sobre un fondo azul con copos de nieve."),
        ("For personal use.", "Para uso personal."),
        ("High-resolution download", "Descarga en alta resolución"),
        ("Seamless Square Master", "archivo maestro de patrón continuo cuadrado"),
        ("Seamless Square Pattern", "patrón cuadrado continuo"),
        ("Seamless square pattern", "Patrón cuadrado continuo"),
        ("Seamless Pattern", "patrón continuo"),
        ("Master Artwork", "imagen maestra para recortar"),
        ("4K Desktop", "escritorio 4K"), ("4K desktop wallpaper", "Fondo para escritorio 4K"),
        ("Desktop wallpaper", "Fondo para computadora"),
        ("Standard Phone", "teléfono estándar"), ("Large Phone", "teléfono de pantalla larga"),
        ("Tall phone wallpaper", "Fondo para teléfono de pantalla larga"),
        ("Tall Phone", "Teléfono de pantalla larga"), ("Phone wallpaper", "Fondo para teléfono"),
        ("Tablet wallpaper", "Fondo para tablet"), ("Phone", "teléfono"),
        ("Tablet", "tablet"), ("Bonus Square", "Cuadrado adicional"),
    )
    for old, new in names:
        text = text.replace(old, new)
    return text


def product(key):
    d = CATALOG[key]
    img = cover_image(d["art"], "Portada de " + d["name"], detail=True) if d["art"] else ""
    checkout = escape(d["buy"], quote=True)
    purchase = (
        f'<p class="note es-checkout-note" id="checkout-language">El pago seguro se realiza en Payhip. '
        'La pantalla de pago y el recibo pueden aparecer en inglés.</p>'
        f'<a class="button" href="{checkout}" aria-describedby="checkout-language">Continuar a Payhip</a>'
        if checkout else '<p class="note">Este fondo no está disponible para comprar por el momento.</p>'
    )
    if d['members'] or d['group'] == 'bundles':
        members = {item["en"]: (slug,item["name"]) for slug,item in CATALOG.items()}
        includes = "".join(
            f'<li><a href="{catalog_path(members[path][0])}">{escape(members[path][1])}</a></li>' if path in members
            else f'<li>{escape(label)}'
                 + (f' · <a href="{escape(path, quote=True)}" hreflang="en">Ver ficha en inglés</a>' if path else "")
                 + "</li>"
            for path, label in d.get("all_members", [(path, path) for path in d["members"]])
        )
        list_title = "Colecciones incluidas"
        notes = "Consulta cada colección para ver sus tamaños exactos y si su imagen cuadrada es un patrón continuo."
    else:
        includes = "".join(f"<li>{escape(translate_file_name(item))}</li>" for item in d["files"])
        list_title = "Archivos incluidos"
        notes = "Abre el ZIP y usa la versión para tu dispositivo. Comprueba el recorte con el reloj y los iconos visibles."
    preview_src = d["preview"]
    preview_resolver = current_app.extensions.get("ld_pack_preview") if has_request_context() else None
    if preview_resolver is not None:
        resolved = preview_resolver(d["product_record"])
        preview_src = resolved["src"] if resolved else ""
    preview = ('<section class="card padded" id="vista-en-dispositivos"><h2>Así se ve en distintos dispositivos</h2>'
               + artwork(preview_src, "Vista de " + d["name"] + " en distintos dispositivos")
               + "</section>") if preview_src else ""
    view_link = '<a class="quiet" href="#vista-en-dispositivos">Ver en dispositivos</a>' if preview else ""
    return f"""<nav class="es-breadcrumb" aria-label="Ruta de navegación">{link("inicio","Inicio")} / {link("tienda","Tienda")}</nav>
<div class="es-product-hero"><div class="es-product-copy"><p class="eyebrow">Descarga digital</p>
<h1>{escape(d["title"])}</h1><p class="lead">{escape(d["description"])}</p>
<p class="price">{money(d["price"])}</p>
<p class="es-product-delivery">{'Colección digital' if d['group'] == 'bundles' else 'Archivos digitales'} · Uso personal</p>
<div class="es-product-purchase">{purchase} {view_link}</div></div>
{f'<figure class="es-product-cover">{img}</figure>' if img else ''}</div>
{preview}
<section class="card padded"><h2>{list_title}</h2><ul>{includes}</ul><p>{notes}</p>
<p>{link("delivery","Instrucciones de descarga")} · {link("licencia","Licencia de uso personal")}</p>
<p class="note">Ilustración creada con ayuda de IA.</p></section>
<p>{link("tienda","Volver a todos los fondos")}</p>"""


def packages(checkout=False):
    cards = (
        ("pocket-star", "Pocket Star", "19,99 USD", "Una mascota, una pose y un JPG adaptado a tu teléfono.", "/static/ld-home-presentation-v1-wall.webp"),
        ("solo-star", "Solo Star", "29,99 USD", "Una mascota en una pose. Incluye dos tamaños de teléfono, tablet, escritorio 4K y un patrón continuo.", "/static/ld-home-presentation-v1-solo.webp"),
        ("whole-mood", "Whole Mood", "44,99 USD", "Una mascota en al menos cuatro poses distintas. Incluye los mismos cinco formatos de Solo Star.", "/static/ld-home-presentation-v1-whole.webp"),
    )
    checkout_links = {"pocket-star":"phone","solo-star":"single","whole-mood":"multi"}
    def action(key,label):
        if not checkout:
            return f'<a href="/es/retratos-personalizados-de-mascotas#{key}">Ver las opciones de {label}</a>'
        tier = checkout_links[key]
        configured = current_app.extensions.get("ld_custom_checkout") if has_request_context() else None
        if configured is not None and not configured(tier):
            return f'<p class="note">Este paquete no está disponible en línea por el momento. {link("contact", "Consúltanos")}</p>'
        return f'<a class="button" href="/go/payhip/custom/{tier}" aria-describedby="custom-checkout-language">Pedir {label} en Payhip</a>'
    return '<div class="grid package-grid">'+"".join(
        f'<article id="{key}" class="card"><figure>{artwork(pic if pic.startswith("/") else "/es/assets/"+pic,"Ejemplo de "+label)}</figure>'
        f'<div><h3>{label}</h3><p class="price">{price}</p><p>{info}</p>'
        f'{action(key,label)}</div></article>'
        for key,label,price,info,pic in cards
    )+'</div>'


def homepage_parts(legacy=False):
    before = artwork("/es/assets/bernie-foto.webp", "Foto original de Bernie, con pajarita azul.")
    featured = ("gato-ragdoll", "perro-caniche", "palomas", "perro-shiba-inu", "perro-cavalier", "coleccion-dog-dreams-volumen-2")
    parts = (
        ('hero', f"""
<link rel="stylesheet" href="/static/css/ld-demo-v2.css">
<section class="es-home-hero" aria-labelledby="es-home-title"><div class="es-hero-copy">
<h1 id="es-home-title">Tu mascota,<br><span>en tu pantalla.</span></h1>
<p class="lead">Tu foto favorita, ilustrada para tu teléfono.</p>
<div class="es-actions es-hero-actions"><a class="button" href="/preview-studio/beta?lang=es">Crear una vista previa gratis</a>
<!-- ld-shop-below-demo --></div>
<p class="note">Privada y con marca de agua. {link("privacidad","Privacidad")}.</p>
<!-- ld-demo-copy-v2 --></div>
<figure class="es-demo" aria-label="Compara la foto y el fondo de Bernie">
<figcaption>Bernie · De la foto al fondo</figcaption>
<div class="es-preview-pair">
<figure class="es-original">{before}<figcaption>Foto real</figcaption></figure>
<div class="es-phone">
<img src="/es/assets/bernie-ilustrado.webp" width="480" height="1040" alt="Fondo ilustrado de Bernie con pajarita azul" fetchpriority="high">
<img class="es-phone-original" src="/es/assets/bernie-foto.webp" width="560" height="746" alt="" aria-hidden="true">
<div class="es-phone-clock" aria-hidden="true"><small>Pantalla de bloqueo</small>12:25</div>
</div></div>
<div class="es-compare" hidden><label for="es-reveal">Comparar foto y fondo</label>
<div><span>Fondo</span><input id="es-reveal" type="range" min="0" max="100" value="0"><span>Foto</span></div></div>
<p class="note">Ejemplo en una pantalla de bloqueo</p>
<div class="ld-below-demo"><span>Pago seguro con Payhip</span><a href="#es-customer-proof">Ruxpin: antes y después</a></div>
{link("tienda","Ver paquetes de fondos","quiet")}
</figure></section>
"""),
        ('proof', f"""<section id="es-customer-proof" class="home-section"><h2>De sus fotos a sus fondos</h2>
<p>Ruxpin aparece en una versión crema, y Nigel tiene un diseño de otoño. La composición conjunta muestra cómo quedan dos mascotas en un mismo fondo.</p>
<div class="grid package-grid">
<figure class="ld-proof-before">{artwork("/static/ruxpin-spotlight/ruxpin-reveal-preview.jpg","Foto original de Ruxpin junto a su fondo de pantalla en tonos crema")}<figcaption>Ruxpin · Antes y después</figcaption></figure>
<figure>{artwork("/static/ruxpin-spotlight/nigel-autumn.webp","Fondo de otoño de Nigel")}<figcaption>Nigel · Otoño</figcaption></figure>
<figure>{artwork("/static/ruxpin-spotlight/both-dogs.webp","Ilustración conjunta de Ruxpin y Nigel")}<figcaption>Ruxpin y Nigel · Juntos</figcaption></figure>
</div>
<blockquote>«¡Son increíbles y me encanta el fondo en el que salen juntos!»</blockquote>
<p class="note">Laura J., dueña de Ruxpin y Nigel · Testimonio traducido del inglés</p>
</section>
"""),
        ('packages', f"""<section class="home-section"><h2>Elige tu fondo personalizado</h2><p>Del retrato para tu teléfono a un conjunto para varias pantallas.</p>{packages()}</section>
"""),
        ('check', f"""<section class="home-section card padded"><h2>Cómo saber si te gusta la vista previa</h2><p>Busca una expresión reconocible y revisa las marcas del pelaje. Prueba el encuadre con tu reloj y tus accesos directos. Si una oreja queda cortada, intenta una foto con más espacio alrededor.</p>{link("guias","Ver consejos para elegir tu foto")} · {link("guia","Conocer a Bernie y Jean Pierre")}</section>
"""),
        ('catalog', f"""<section class="home-section"><h2>Fondos de mascotas destacados</h2><p id="ld-home-gift-delivery"><strong>¿Necesitas un regalo pronto?</strong> Los paquetes listos para usar se descargan inmediatamente después del pago en Payhip. <a href="/es/contacto">Consulta los plazos de los pedidos personalizados antes de comprar</a> si lo necesitas para Navidad u otra fecha concreta.</p><div class="grid catalog-grid ld-v4-catalog">{''.join(product_card(k) for k in featured)}</div><p>{link("tienda","Ver el catálogo completo","button")}</p></section>
"""),
        ('daily', f"""<section class="home-section card padded"><h2>La mascota del día</h2><p>Descubre el fondo destacado de hoy en Daily Paw Drop.</p>{link("daily-drop","Ver el fondo del día","quiet")}</section>
"""),
        ('free-and-pass', f"""<section class="home-section"><h2>Elige un fondo y estrénalo hoy</h2><div class="grid">
<article class="card padded"><h3>Fondos gratis para probar</h3><p>Prueba cómo se ve una ilustración con el reloj y los iconos de tu dispositivo.</p>{link("gratis","Ver las muestras gratuitas")}</article>
<article class="card padded"><h3>Pase de por vida</h3><p>Pago único de 99 USD para acceder a los paquetes estándar elegibles de 3,99 USD, actuales y futuros, mientras LaifuDreams siga en funcionamiento. Los pedidos personalizados y los extras de las colecciones se venden por separado.</p>{link("lifetime","Conocer el pase")}</article></div></section>
"""),
        ('private-order', f"""<section class="home-section card padded"><h2>Tu ilustración y tu pedido, en privado</h2><p>Encuentra dónde enviar tus fotos y cómo consultar el estado de tu retrato.</p><a class="quiet" href="/es/retratos-personalizados-de-mascotas#ayuda-pedido">Ayuda con mi pedido</a> · <a href="/my-pet-dream?lang=es">Consultar mi pedido en privado</a></section>
"""),
        ('steps', f"""<section class="home-section card padded"><h2>Cómo se hace un pedido personalizado</h2><ol>
<li>Elige una foto nítida y prueba la vista previa si hay cupos.</li><li>Elige el paquete adecuado para tu dispositivo y sigue las instrucciones del pedido.</li>
<li>Usa el espacio privado del pedido para revisar tu ilustración y recibir el archivo terminado.</li></ol>
{link("retratos","Ver cómo encargar mi retrato","button")} {link("delivery","Consultar los plazos y la entrega","quiet")}</section>
"""),
        ('cat', f"""<section class="home-section"><h2>Los gatos también pueden ser protagonistas</h2><div class="split"><figure>{artwork("/static/your-pet-dreams/fluffy-20261008/phone.webp","Vista para teléfono del fondo de Fluffy, un gato ilustrado")}<figcaption>Fluffy · Personaje ficticio ilustrado con ayuda de IA</figcaption></figure><p>Busca un fondo ilustrado listo para descargar o elige una foto de tu gato para un retrato personalizado.</p></div>{link("gatos","Explorar los fondos de gatos")}</section>
"""),
        ('discovery', f"""<section class="home-section card padded"><h2>Explora más LaifuDreams</h2><p>{link("guias","Guías de fondos y fotos")} · {link("journal","Diario")} · {link("about","Acerca de la tienda")} · {link("ayuda","Preguntas frecuentes")}</p>
<p>{link("quiz","Quiz de personalidad")} · {link("videos-es","Colección de videos")}</p></section>
"""),
        ('guides', f"""<section class="home-section"><h2>Guías de arte y razas</h2><p>Aprende a elegir una foto, ajustar el recorte y preparar la pantalla para que el reloj deje ver a tu mascota.</p>{link("guias","Ver las guías")} · {link("guia","De la foto al fondo: Bernie y Jean Pierre")}</section>
"""),
        ('newsletter-teaser', f"""<section class="home-section card padded"><h2>Diseños nuevos en tu correo</h2><p>Consulta el boletín para recibir novedades del estudio y conocer las próximas colecciones.</p><a href="#newsletter-title">Suscribirme al boletín</a></section>"""),
    )
    if legacy:
        return parts
    by_name = dict(parts)
    order = ("hero", "proof", "packages", "check", "catalog", "daily", "private-order",
             "cat", "steps", "free-and-pass", "discovery", "guides", "newsletter-teaser")
    shared = {"proof", "packages", "check", "cat", "steps"}
    return tuple((name, "" if name in shared else by_name[name]) for name in order)


def homepage():
    return "".join(markup for _, markup in homepage_parts(legacy=True))


def journal_archive_cover(key):
    slug = PILOT[key][1].removeprefix("/blog/")
    href = escape(PILOT[key][0], quote=True)
    src = escape(journal_cover(slug), quote=True)
    return (f'<a class="ld-journal-cover" href="{href}" tabindex="-1" aria-hidden="true">'
            f'<img src="{src}" width="640" height="400" alt="" loading="lazy" decoding="async"></a>')


def journal_revision_byline(key):
    revision = JOURNAL_REVISIONS.get(key)
    if revision is None:
        return ""
    visible_date = f"{revision.day} de {SPANISH_MONTHS[revision.month - 1]} de {revision.year}"
    return (f'<p class="note">Actualizado el '
            f'<time datetime="{revision.isoformat()}">{visible_date}</time></p>')


def journal_gallery(key, section):
    slug = PILOT[key][1].removeprefix("/blog/")
    pictures = SPANISH_GALLERIES.get(slug, {}).get(section, ())
    if not pictures:
        return ""
    figures = "".join(
        f'<figure><img src="{escape(url, quote=True)}" width="{width}" height="{height}" '
        f'alt="{escape(alt, quote=True)}" loading="lazy" decoding="async"></figure>'
        for url, alt, width, height in pictures
    )
    return f'<div class="ld-journal-gallery">{figures}</div>'


def reading_cards(entries, *, illustrated=False):
    cards = "".join(
        f'<article class="card padded">{journal_archive_cover(key) if illustrated else ""}'
        f'<h3>{link(key, escape(PILOT[key][2]))}</h3>' 
        f'<p>{escape(PILOT[key][3])}</p></article>' for key in entries
    )
    return f'<div class="grid es-reading-cards">{cards}</div>'


def free_preview_answer():
    return """<section class="card padded" id="free-preview-before-buying" aria-labelledby="free-preview-question">
<h2 id="free-preview-question">¿Puedo ver una vista previa antes de comprar?</h2>
<p>Sí. Sube una foto de tu perro o gato para recibir gratis una vista previa con marca de agua. Puedes probarla sin comprar. Tu foto y la vista previa se mantienen en privado y no se publican. Un administrador de LaifuDreams puede verlas para comprobar la calidad o resolver problemas técnicos. Las copias activas caducan a los siete días. También puedes borrarlas cuando termine el proceso.</p>
<p><a class="button" href="/es/vista-previa">Probar la vista previa gratis</a></p>
</section>"""


def localized_article(key):
    _, _, title, lead, sections = EDITORIAL[key]
    guide = key in GUIDES
    hub = "guias" if guide else "journal"
    photos = ""  # Optional existing preview content precedes story images.
    if key == "dog-photo-wallpaper":
        photos = """<div class="grid proof">
<figure><img src="/es/assets/bernie-foto.webp" width="560" height="746" alt="Foto original de Bernie con su pajarita azul" loading="lazy" decoding="async"><figcaption>Foto original de Bernie</figcaption></figure>
<figure><img src="/es/assets/bernie-ilustrado.webp" width="480" height="1040" alt="Fondo ilustrado de Bernie sobre azul con huellas" loading="lazy" decoding="async"><figcaption>Fondo ilustrado para el teléfono</figcaption></figure>
</div>""" + free_preview_answer()
    details = "".join(f"<h2>{escape(heading)}</h2><p>{escape(text)}</p>" for heading,text in sections)

    if PILOT[key][1].removeprefix("/blog/") in SPANISH_GALLERIES:
        photos = journal_gallery(key, 0) + photos
        details = "".join(
            f"<h2>{escape(heading)}</h2><p>{escape(text)}</p>{journal_gallery(key, number)}"
            for number, (heading, text) in enumerate(sections, 1)
        )
    related = {
        "corgi-ideas": ("perro-corgi",),
        "german-shepherd": ("perro-pastor-aleman",),
        "golden-art": ("perro-golden-retriever",),
        "dachshund-minimal": ("perro-salchicha",),
        "cat-ideas": ("gatos",),
        "poodle-coat": ("perro-caniche",),
        "bernie-photo": ("guia", "photo-guide"),
        "ruxpin-nigel": ("retratos", "photo-guide"),
        "founder-story": ("about", "guia"),
        "dog-photo-wallpaper": ("photo-guide", "retratos"),
        "print-guide": ("licencia",),
        "crop-guide": ("gratis", "device-sizes"),
        "setup-guide": ("crop-guide", "device-sizes"),
    }.get(key, ("art-guides", "guias"))
    more = " · ".join(link(k,escape(PILOT[k][2])) for k in related)
    return f'<article class="es-journal-article"><p>{link(hub,"← Volver a las guías" if guide else "← Volver al diario")}</p><h1>{escape(title)}</h1><p class="lead">{escape(lead)}</p>{journal_revision_byline(key)}{photos}{details}<h2>Sigue explorando</h2><p>{more}</p></article>'


def content(key):
    if key in {"bird-wallpapers", "fish-wallpapers"}:
        return ""  # Rendered by the shared species template.
    if key in FOLLOWUP:
        return render_followup(key)
    if key in EDITORIAL:
        return localized_article(key)
    if key == "quiz":
        return quiz()
    supplied_pages = {
        "ayuda": faq, "gratis": free_samples, "lifetime": lifetime_pass, "guia": dogs_guide,
    }
    if key in supplied_pages:
        return supplied_pages[key]()
    if key in CATALOG:
        return product(key)
    if key in EXTRA:
        return extra_content(key)
    if key == "inicio":
        return homepage()
    if key == "tienda":
        return storefront()
    if key == "retratos":
        return f"""<section class="es-portrait-intro">
<h1>Retratos digitales personalizados de mascotas</h1>
<p class="lead">Convierte tu foto favorita de tu perro o gato en un fondo ilustrado.</p>
<div class="es-actions"><a class="button" href="/preview-studio/beta?lang=es">Probar una vista previa gratis</a>
<a class="quiet" href="#paquetes">Comparar paquetes</a> <a href="#ayuda-pedido">Ya hice mi pedido</a></div>
<div class="grid proof"><figure><img src="/es/assets/bernie-foto.webp" width="560" height="746" alt="Foto de Bernie con una pajarita azul."><figcaption>La foto de Bernie</figcaption></figure>
<figure><img src="/es/assets/bernie-ilustrado.webp" width="480" height="1040" alt="Ilustración de Bernie sobre un fondo azul con huellas."><figcaption>El fondo terminado</figcaption></figure></div></section>
{free_preview_answer()}
<section class="home-section" id="paquetes"><h2>Elige un paquete para tu mascota</h2>
<p id="custom-checkout-language" class="note es-checkout-note">Los precios están en USD. El pago seguro se realiza en Payhip. La pantalla de pago y el recibo pueden aparecer en inglés.</p>
{packages(checkout=True)}
<p>¿Quieres incluir varias mascotas? <a href="mailto:contact@laifudreams.com">Pide un presupuesto para Pet Family</a>.</p></section>
<section class="home-section card padded"><h2>De tu foto al fondo terminado</h2>
<ol class="es-order-steps">
<li><strong>Envía de una a tres fotos nítidas.</strong> Incluye la referencia de Payhip, el nombre de tu mascota y las marcas que quieres conservar. Para Pocket Star, indica también el modelo de tu teléfono.</li>
<li><strong>Revisa tu diseño.</strong> La vista previa del pedido suele llegar en 3–5 días hábiles tras confirmar el pago y recibir fotos utilizables. Tienes una ronda de ajustes menores.</li>
<li><strong>Recibe tus archivos.</strong> Te enviamos el fondo terminado en privado dentro de los dos días hábiles siguientes a tu aprobación.</li>
</ol>
<p>{link("delivery","Consultar la entrega")} · {link("privacidad","Cómo se usan tus fotos")}</p>
</section>
<section class="home-section card padded" id="ayuda-pedido"><h2>¿Ya compraste tu retrato?</h2>
<p>Usa la invitación de tu pedido para enviar tus fotos en privado. El código de seguimiento llega por separado y sirve para consultar el estado.</p>
<div class="es-actions"><a class="button" href="/your-pet-dreams/photos?lang=es">Subir fotos en privado</a>
<a class="quiet" href="/my-pet-dream?lang=es">Consultar mi pedido</a></div>
<p>Si falta la invitación o ya venció, escribe a <a href="mailto:contact@laifudreams.com">contact@laifudreams.com</a> desde el correo que usaste en Payhip. Incluye la referencia y el nombre del paquete.</p>
</section>"""
    pages = {
      "ayuda": f"""<h2>¿Qué recibo al comprar un paquete?</h2><p>Archivos digitales en los tamaños descritos en su ficha. Puedes elegir un fondo para teléfono, tablet o computadora según el paquete.</p>
<h2>¿Dónde aparece la descarga?</h2><p>Abre el recibo de Payhip o usa el correo que utilizaste al pagar en {external("/my-wallpapers/sign-in?lang=es","Mis fondos")}. Consulta la {link("envios","guía de descargas")} si necesitas ayuda.</p>
<h2>¿Puedo usar una foto de mi mascota?</h2><p>Sí. Consulta {link("retratos","los retratos personalizados")} para ver ejemplos y preparar la foto.</p>
<h2>¿Cómo pido ayuda?</h2><p>Escribe a <a href="mailto:contact@laifudreams.com">contact@laifudreams.com</a> con la información del pedido. Puedes adjuntar una captura del problema.</p>""",
      "envios": f"""<h2>Recibe tus archivos</h2><p>Los paquetes listos para usar se entregan por vía digital. Busca el correo de Payhip, descarga el ZIP y elige el archivo para tu dispositivo. Si no ves el correo, revisa la carpeta de correo no deseado.</p>
<h2 id="refunds">Problemas o reembolsos</h2><p>Contacta a <a href="mailto:contact@laifudreams.com">contact@laifudreams.com</a> desde el correo del pedido. Los plazos y condiciones aplicables figuran en {external("/terms#refunds","la política de reembolsos (en inglés)")}. Los pedidos personalizados tienen su propio proceso.</p>""",
      "licencia": f"""<h2>Usa los fondos en tus dispositivos</h2><p>La licencia es para uso personal. Puedes guardar el archivo y usarlo como fondo en tus dispositivos. Consulta la licencia antes de usar una imagen en un proyecto, hacer una publicación o compartir archivos.</p>
<h2>Distribución y venta</h2><p>Los paquetes no se pueden revender ni redistribuir. Consulta {external("/license","la licencia completa (en inglés)")} para conocer sus condiciones.</p>""",
      "privacidad": f"""<h2>Fotos de tu mascota</h2><p>Para solicitar una vista previa, usa una foto que tengas permiso para compartir. Evita incluir personas, documentos privados o datos innecesarios en la imagen.</p>
<h2>Privacidad, pagos y ayuda</h2><p>Consulta {external("/privacy","la política de privacidad completa (en inglés)")} para conocer cómo se manejan las fotos, los datos del sitio y las solicitudes de privacidad. El pago se gestiona en Payhip.</p>""",
    }
    return f"<h1>{PILOT[key][2]}</h1>{pages[key]}"


def alternates(key):
    spanish, english = PILOT[key][:2]
    if key in TRANSLATED_PRODUCTS:
        english = CATALOG[key]["en"]
    locales = (("es", spanish), ("en", english), ("x-default", english))
    return "".join(
        f'<link rel="alternate" hreflang="{lang}" href="{HOST}{path}">\n'
        for lang, path in locales
    )


# LD-AHREFS-STRUCTURED-DATA-20261213
def public_page_schema(key, canonical, title, description):
    if key == "inicio":
        return {**ORGANIZATION, "url": HOST + "/", "description": description,
                "logo": HOST + "/static/brand/apple-touch-icon.png",
                "email": "contact@laifudreams.com", "slogan": "Dreams for Life",
                "sameAs": OFFICIAL_PROFILES}

    if key == "ayuda":
        return {"@type": "FAQPage", "url": canonical, "inLanguage": "es",
                "mainEntity": [
                    {"@type": "Question", "name": question,
                     "acceptedAnswer": {"@type": "Answer", "text": answer}}
                    for question, answer in faq_items()
                ]}

    if key in CATALOG_LIST_GROUPS:
        products = catalog_entries(key)
        if products:
            return {"@type": "ItemList", "name": title, "url": canonical, "inLanguage": "es",
                    "itemListElement": [
                        {"@type": "ListItem", "position": position,
                         "name": item["title"] if key == "breeds" else item["name"],
                         "url": HOST + catalog_path(slug)}
                        for position, (slug, item) in enumerate(products, 1)
                    ]}
        return None

    if key in {"guias", "journal", "art-guides"}:
        return {"@type": "CollectionPage", "name": title, "description": description,
                "url": canonical, "inLanguage": "es"}

    if key in EDITORIAL or key in {"guia", "dog-love"} or (key in FOLLOWUP and FOLLOWUP[key][4]):
        article = {"@type": "Article", "headline": title, "description": description,
                   "inLanguage": "es", "mainEntityOfPage": canonical, "publisher": ORGANIZATION}
        revision = JOURNAL_REVISIONS.get(key)
        if revision:
            article["dateModified"] = revision.isoformat()
        return article

    return None


def seo(key):
    path, english, title, desc = PILOT[key]
    canonical = HOST + path
    art = CATALOG[key]["art"] if key in TRANSLATED_PRODUCTS else ""
    image = HOST + (OG_IMAGES.get(key) or art or "/es/assets/bernie-ilustrado.webp").split("?")[0]
    metadata = f'<link rel="canonical" href="{canonical}">\n'
    if key in TRANSLATION_KEYS:
        metadata += alternates(key)
    metadata += f'''<meta property="og:type" content="{'product' if key in CATALOG else 'website'}">
<meta property="og:locale" content="es_ES">
<meta property="og:url" content="{canonical}">
<meta property="og:title" content="{escape(title)}">
<meta property="og:description" content="{escape(desc)}">
<meta property="og:image" content="{escape(image, quote=True)}">'''
    if key in CATALOG:
        item = CATALOG[key]
        product_schema = {"@context":"https://schema.org","@type":"Product","name":title,
                         "description":item["description"],"image":image,"brand":{"@type":"Brand","name":"LaifuDreams"},
                         "offers":{"@type":"Offer","url":canonical,"price":item["price"],"priceCurrency":"USD"}}
        if not item["buy"]:
            product_schema.pop("offers")
        else:
            product_schema["offers"]["availability"] = "https://schema.org/InStock"
        if item.get("id") is not None:
            product_schema["sku"] = str(item["id"])
        breadcrumb = {"@context": "https://schema.org", "@type": "BreadcrumbList",
                      "itemListElement": [
                          {"@type": "ListItem", "position": index, "name": name, "item": HOST + url}
                          for index, (name, url) in enumerate(
                              (("Inicio", "/es/"), ("Tienda", "/es/tienda"), (title, path)), 1
                          )
                      ]}
        metadata += '<script type="application/ld+json">' + json.dumps(
            [product_schema, breadcrumb], ensure_ascii=False
        ).replace("<", "\\u003c") + '</script>'
    schema = public_page_schema(key, canonical, title, desc)
    if schema:
        metadata += '<script type="application/ld+json">' + json.dumps(
            {"@context": "https://schema.org", **schema}, ensure_ascii=False
        ).replace("<", "\\u003c") + '</script>'
    return metadata


def render(key, preview=True):
    _, english, title, desc = PILOT[key]
    home_script = '<script defer src="/es/assets/inicio-v1.js"></script>' if key == "inicio" else ''
    if key == "tienda":
        home_script = '<script defer src="/es/assets/catalogo-v1.js"></script>'
    if key == "daily-drop":
        home_script = '<script defer src="/es/assets/fondo-del-dia-v1.js"></script>'
    draft_meta = '<meta name="robots" content="noindex, nofollow">' if preview else seo(key)
    if key == "quiz":
        home_script = '<script defer src="/es/assets/quiz-es-v1.js"></script>'
    banner = '<div class="draft">Vista previa del piloto · Sin publicar</div>' if preview else ''
    return f'''<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} | LaifuDreams</title><meta name="description" content="{escape(desc)}">
{draft_meta}<link rel="stylesheet" href="/es/assets/piloto-v8.css"><script src="/es/assets/theme.js"></script>{home_script}
</head><body>{banner}<a class="skip" href="#principal">Saltar al contenido</a>
<header class="site-header"><div class="header-inner">
<a class="brand" href="/es/"><img src="/es/assets/logo.webp" width="42" height="42" alt=""><strong>LaifuDreams</strong></a>
{nav(key)}{nav(key, mobile=True)}
<a class="language" href="{HOST+english}" hreflang="en" lang="en">English</a>
</div></header><main id="principal">{content(key)}</main>
<footer><strong>LaifuDreams</strong><p>{link("ayuda","Preguntas frecuentes")} · {link("contact","Contacto")} · {link("delivery","Entrega")} · {link("lifetime","Pase de por vida")} · {link("journal","Diario")} · {link("quiz","Quiz de mascotas")} · {link("envios","Descargas y reembolsos")} · {link("licencia","Licencia")} · {link("privacidad","Privacidad")}</p></footer></body></html>'''


class Preview(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        if path in ("/","/es"):
            self.send_response(302)
            self.send_header("Location", "/es/")
            self.end_headers()
            return
        if path in BY_PATH:
            self.reply(render(BY_PATH[path]).encode(), "text/html; charset=utf-8")
            return
        if path.startswith("/es/assets/"):
            filename = path.removeprefix("/es/assets/")
            if filename == Path(filename).name and (ASSETS / filename).is_file():
                f = ASSETS / filename
                self.reply(f.read_bytes(), guess_type(f)[0] or "application/octet-stream")
                return
        self.send_error(404)

    def reply(self, content, content_type):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.end_headers()
        self.wfile.write(content)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5083)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Preview) as server:
        print(f"Vista previa: http://127.0.0.1:{args.port}/es/", flush=True)
        server.serve_forever()
