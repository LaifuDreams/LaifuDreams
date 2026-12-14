"""Localized Journal articles and pet quiz for the Spanish storefront."""
from html import escape

ARTICLES = {
    "choose-wallpaper": (
        "/es/diario/como-elegir-un-fondo-de-mascota", "/blog/how-to-choose-pet-wallpaper",
        "Cómo elegir un fondo de mascota para cada pantalla",
        "Guía para elegir un fondo que combine con tu mascota, tu pantalla y tus iconos.",
        (
            ("Empieza por su personalidad", "Una pose tranquila queda bien en un retrato sencillo. Para una mascota juguetona, un patrón con varias poses puede expresar mejor su forma de ser."),
            ("Piensa en el dispositivo", "Una pantalla de teléfono es estrecha y alta. Una computadora suele ser mucho más ancha. Busca un conjunto con versiones distintas y revisa dónde quedará la cara en cada recorte."),
            ("Deja que se lean los iconos", "Prueba el fondo con tus iconos, widgets y reloj. Si se mezclan con el pelaje, busca un área más uniforme o cambia el encuadre. Comprueba la pantalla de inicio y la de bloqueo."),
            ("Elige una raza o tu propia mascota", "Un diseño listo para descargar sirve si te gusta una raza o una paleta. Un retrato personalizado permite conservar una mancha, una expresión o el accesorio que reconoces de inmediato."),
            ("Revisa qué incluye la ficha", "Antes de comprar, compara los formatos y tamaños incluidos. Una portada de producto muestra el diseño, pero el archivo descargable es el que debes usar como fondo."),
            ("Piensa en quien lo usará", "Si es un regalo, averigua qué dispositivo usa y si prefiere un retrato o un diseño repetido. Para uno personalizado, elige una foto que muestre bien las marcas del pelaje."),
        ),
    ),
    "before-order": (
        "/es/diario/antes-de-pedir-un-fondo-personalizado", "/blog/custom-pet-wallpapers-before-you-order",
        "Qué saber antes de pedir un fondo personalizado",
        "Cómo elegir una foto de referencia, revisar el parecido y decidir qué paquete pedir.",
        (
            ("Elige una foto de referencia clara", "Envía una imagen con luz uniforme y sin filtros fuertes. Procura que se vean los ojos, las orejas y las marcas distintivas. Si subes más de una, puedes indicar cuál debe guiar el retrato."),
            ("Cómo se crea el diseño", "La ilustración usa herramientas de IA y revisión personal. Un fondo de pantalla es una interpretación de la foto: el estilo puede suavizar o exagerar detalles de la cara y el pelaje."),
            ("Revisa la vista previa con calma", "Comprueba la expresión, la forma de las orejas, las manchas y la postura. Prueba el encuadre alrededor del reloj. Si algo importante cambia demasiado, explica qué detalle debe corregirse antes de aprobar."),
            ("Ten en cuenta la privacidad y los plazos", "Lee cómo se manejan las fotos antes de enviarlas. Las instrucciones de entrega distinguen la primera vista previa del archivo final que recibes después de aprobar."),
            ("Si quieres usarlo hoy", "Un paquete ya ilustrado se descarga después del pago. Un encargo personalizado requiere tiempo para revisar la foto, preparar la vista previa y aprobar el resultado."),
        ),
    ),
    "screen-clock": (
        "/es/diario/fondo-de-perro-y-reloj-de-bloqueo", "/blog/dog-wallpaper-lock-screen-clock",
        "Cómo elegir un fondo que deje espacio para el reloj",
        "Prueba el encuadre de un fondo de perro con el reloj, los widgets y tus notificaciones.",
        (
            ("Prueba con Bernie", "Si el reloj tapa las cejas o las orejas, desplaza el retrato hacia abajo o reduce el zoom. Busca una zona uniforme por encima de la cara para que destaquen los números."),
            ("Prueba con Jean Pierre", "En un retrato de cuerpo largo, una notificación puede cubrir el hocico o parte de la silueta. Antes de guardar, mira la pantalla con alguna notificación visible, además de la pantalla vacía."),
            ("Haz tres comprobaciones", "Abre el archivo vertical recomendado. Revisa la parte superior para el reloj y la inferior para las notificaciones. Bloquea el teléfono para confirmar que el resultado coincide con la vista previa."),
            ("Si el recorte sigue siendo difícil", "Usa una versión más alta o una copia de la imagen maestra para hacer tu propio recorte. También puedes probar las muestras gratuitas antes de comprar."),
        ),
    ),
    "iphone-android": (
        "/es/diario/poner-fondo-de-perro-en-iphone-y-android", "/blog/set-dog-wallpaper-on-iphone-android",
        "Cómo poner un fondo de perro en iPhone y Android",
        "Instala el archivo adecuado y ajusta la pantalla de inicio o de bloqueo.",
        (
            ("Antes de empezar", "Si recibiste un ZIP, extráelo y guarda uno de los archivos verticales donde tu teléfono lo pueda encontrar. Usa el fondo descargado, no una captura de la portada."),
            ("En iPhone", "En Ajustes, abre Fondo de pantalla y elige Añadir nuevo fondo de pantalla. Selecciona la imagen en Fotos, ajusta el encuadre y elige si quieres usar una pareja de fondos o personalizar por separado la pantalla de inicio."),
            ("En Android", "Busca Fondo de pantalla en Ajustes o mantén pulsado un espacio vacío de la pantalla de inicio. Elige la foto y aplica el fondo a la pantalla de bloqueo, a la de inicio o a las dos. Los nombres pueden variar según el teléfono."),
            ("Si amplía o recorta demasiado", "Prueba otro archivo para teléfono, reduce el zoom si tu dispositivo lo permite y vuelve a centrar la mascota. Si un formato no aparece en el selector, prueba la versión JPG, cuando esté incluida."),
            ("Usa dos fondos si te facilita la lectura", "Un retrato puede quedar bien en la pantalla de bloqueo. Para la pantalla de inicio, prueba una imagen más tranquila para distinguir las aplicaciones entre los iconos."),
        ),
    ),
    "device-sizes": (
        "/es/diario/tamanos-de-fondos-para-cada-pantalla", "/blog/phone-tablet-desktop-wallpaper-sizes",
        "Tamaños de fondos para teléfono, tablet y computadora",
        "Distingue resolución y proporción para elegir el archivo que mejor encaje.",
        (
            ("Resolución y proporción", "El tamaño en píxeles dice cuánto detalle contiene el archivo. La proporción entre ancho y alto determina cuánto debe recortar el dispositivo para llenar la pantalla."),
            ("Tamaños que verás en las fichas", "Muchos paquetes incluyen 1290 × 2796 y 1440 × 3200 para teléfono, 2048 × 2732 para tablet y 3840 × 2160 para escritorio 4K. Revisa la lista de archivos de cada ficha, porque no todos los paquetes son iguales."),
            ("Qué archivo elegir", "Empieza con el más cercano a la orientación y proporción de tu pantalla. Revisa el reloj o los iconos antes de guardar. Una imagen vertical ampliada en un monitor panorámico perderá parte del diseño."),
            ("Cuándo usar el archivo cuadrado", "Úsalo si quieres crear un recorte propio. Algunas fichas incluyen un patrón que puede repetirse sin saltos y otras una imagen maestra para recortar. Guarda el original para poder volver a intentarlo."),
            ("Cómo evitar que se vea borroso", "Selecciona el archivo original de la descarga en vez de una captura, una vista previa web o un archivo reducido por mensajería."),
        ),
    ),
}


def article(key):
    _, _, title, lead, sections = ARTICLES[key]
    body = "".join(f"<h2>{escape(heading)}</h2><p>{escape(text)}</p>" for heading,text in sections)
    return (f'<article class="es-journal-article"><p><a href="/es/diario">← Volver al diario</a></p>'
            f'<h1>{escape(title)}</h1><p class="lead">{escape(lead)}</p>{body}'
            '<p><a href="/es/fondos-gratis">Probar un fondo gratis</a> · '
            '<a href="/es/tienda">Explorar el catálogo</a></p></article>')


def quiz():
    return """<div id="layout" class="es-quiz">
<section class="hero split"><div><p class="eyebrow">Personalidad de tu mascota</p>
<h1>¿Qué fondo de pantalla le queda a tu mascota?</h1><p class="lead">Responde cinco preguntas sobre sus manías y descubre una idea para tu pantalla de bloqueo.</p></div>
<figure class="es-quiz-phone"><div id="phone"><img id="art" alt="" hidden><span id="art-fallback" aria-hidden="true">🐶</span></div>
<figcaption id="preview-caption">Vista previa de la ilustración</figcaption></figure></section>
<section class="card padded" aria-label="Quiz de personalidad">
<noscript><p>Activa JavaScript para hacer el quiz o <a href="/es/fondos-gratis">prueba una muestra gratis</a>.</p></noscript>
<form id="quiz" hidden>
<div class="es-quiz-counter"><span id="counter"></span><progress id="progress" max="5" aria-label="Progreso del quiz"></progress></div>
<h2 id="question" tabindex="-1"></h2><fieldset class="es-quiz-answers" id="answers" aria-labelledby="question"></fieldset>
<div class="es-quiz-buttons"><button class="quiet" id="back" type="button" hidden>Volver</button><button class="button" id="next" type="submit" disabled>Siguiente pregunta</button></div>
<p class="note">Sin registro ni foto.</p></form>
<section id="result" hidden aria-labelledby="result-title">
<p class="eyebrow">La personalidad de tu mascota</p><h2 id="result-title" tabindex="-1"></h2>
<p id="result-copy"></p><dl><dt id="style-name"></dt><dd id="style-copy"></dd></dl>
<p><a class="button" href="/es/retratos-personalizados-de-mascotas">Crear uno con mi mascota</a> <a class="quiet" href="/es/fondos-gratis">Probar un fondo gratis</a></p>
<div class="es-quiz-buttons"><button class="quiet" id="share" type="button">Compartir mi resultado</button><button class="quiet" id="restart" type="button">Volver a jugar</button></div>
<textarea id="share-text" aria-label="Copia el texto del resultado" readonly hidden></textarea><p id="share-status" role="status"></p></section>
</section>
<section class="card padded"><h2>Cómo usar tu resultado</h2><p>Piensa en cómo se comporta tu mascota en un día normal y elige lo que más se parece a sus costumbres. El resultado sugiere una combinación de colores y una forma de ilustrarla.</p><p>Cuando pruebes el fondo, comprueba que el reloj y las notificaciones no tapen los ojos ni las orejas.</p><a href="/es/diario/fondo-de-perro-y-reloj-de-bloqueo">Leer la guía para ajustar el reloj</a></section>
</div>"""
