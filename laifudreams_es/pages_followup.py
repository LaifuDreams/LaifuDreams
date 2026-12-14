"""Spanish art, gift, breed and video resources."""
from html import escape

PAGES = {
    "portrait-styles": ("/es/retratos-de-perros-estilos", "/artist-dog-portraits", "Retratos de perros: compara estilos digitales", "Compara tres tratamientos para una misma foto y descubre qué rasgos puedes conservar.", (
        ("Tres formas de interpretar una foto", "Un retrato dibujado de colores vivos resalta la silueta, la acuarela suaviza los bordes y el estilo de cuento aporta sombras delicadas. Compara los ojos, las orejas y las marcas en cada estilo."),
        ("De la foto al retrato", "Revisa el ejemplo de Bernie para ver cómo se conservaron sus cejas y su pajarita. El fondo y la paleta pueden cambiar sin perder esos detalles."),
        ("Antes de elegir", "Decide si quieres un retrato de cerca o varias poses y dónde usarás el archivo. Envía una foto bien iluminada y explica qué rasgo quieres reconocer en la vista previa."),
    )),
    "painted-portraits": ("/es/retratos-de-perros-pintados", "/dog-painted-portraits", "Retratos de perros: lienzo o arte digital", "Cómo elegir entre un retrato para la pared y un fondo con acabado pictórico.", (
        ("Para colgar en la pared", "Si quieres un cuadro físico, pregunta por el soporte, las medidas, el acabado y el envío. Mide el lugar donde irá antes de elegir el tamaño."),
        ("Para tu pantalla", "LaifuDreams ofrece archivos digitales. Para un aspecto pictórico, prueba la acuarela o un estilo de cuento y deja espacio para el reloj y los accesos directos."),
        ("Prepara tu referencia", "Elige una foto con los ojos enfocados. Si el pelo cambia de color según la luz, añade otra foto e indica cuál representa mejor a tu perro."),
    )),
    "bichon-poodle": ("/es/fondos-bichon-y-caniche", "/bichon-poodle", "Bichón y caniche: nombres y fondos de pantalla", "Una introducción al poochon y una ilustración gratuita en tonos durazno.", (
        ("Aclara qué significa el nombre", "Poochon y bichpoo suelen usarse para un cruce de bichón frisé y caniche. Son nombres comunes, y no describen por sí solos la apariencia exacta de un perro."),
        ("Elige lo que destaque en el retrato", "Las orejas, el contraste alrededor de los ojos y la textura de los rizos son más útiles que la etiqueta de la raza. Mira cómo cambia la silueta cuando el pelo se recorta corto."),
        ("Prueba el fondo en tonos durazno", "Coloca el reloj en una zona uniforme. Si las orejas quedan cerca del borde, aleja el encuadre para conservar el contorno."),
    )),
    "bichon-mix": ("/es/fondos-cruce-bichon-frise-y-caniche", "/bichon-frise-poodle-mix", "Fondos de cruce de bichón frisé y caniche", "Ideas para dibujar la textura del pelo y una muestra en rosa empolvado.", (
        ("Empieza por la textura", "Una ilustración de pelo ondulado necesita trazos distintos de un manto rizado. Fíjate en el pelo alrededor del hocico y en cómo caen las orejas en la foto."),
        ("Prueba el rosa empolvado", "Un fondo suave separa el pelo claro de la pantalla. Al guardarlo, revisa el contraste del reloj antes de decidir si lo dejas sobre el fondo o sobre la mascota."),
        ("Si quieres un fondo personalizado", "Envía una foto con luz uniforme e indica si quieres conservar el corte, el color de las orejas o el contorno de la nariz."),
    )),
    "cross-name": ("/es/nombres-de-cruces-de-caniche", "/dog-breed-bichon-poodle-cross", "Cruces de caniche: cómo distinguir los nombres", "Poochon, cavapoo, cockapoo y maltipoo, y cómo se relacionan con sus razas de origen.", (
        ("Relaciona el nombre con los progenitores", "Poochon o bichpoo suele referirse a bichón frisé con caniche. Cavapoo corresponde a cavalier king charles spaniel con caniche. Cockapoo combina cocker spaniel y caniche; maltipoo combina maltés y caniche."),
        ("Para una ilustración, parte de la silueta", "Aunque dos perros compartan un nombre, las orejas y el manto pueden verse muy distintos. Toma el contorno de la foto como referencia antes de elegir colores o adornos."),
    )),
    "white-poochon": ("/es/fondo-poochon-blanco", "/poochon-white", "Fondo lila de poochon blanco", "Una ilustración de pelo claro y cómo revisar su recorte.", (
        ("Un fondo con contraste suave", "El lila puede separar el contorno de un perro blanco sin oscurecer toda la pantalla. Revisa que el hocico y las orejas sigan distinguiéndose en el teléfono."),
        ("Revisa el archivo completo", "Prueba la ilustración vertical con el reloj visible. Si una oreja queda fuera, recorta una copia y deja margen en los bordes."),
    )),
    "cavoodle": ("/es/que-es-un-cavoodle", "/what-is-a-cavoodle-dog", "¿Qué es un cavoodle? Un fondo de cavapoo", "Por qué se usan dos nombres y cómo destacar las marcas del pelaje.", (
        ("Cavoodle y cavapoo", "Los dos nombres se usan para el cruce entre cavalier king charles spaniel y caniche. El término puede variar según el lugar."),
        ("Que se vean las marcas", "Comprueba el contraste entre el fondo, las orejas y las manchas de la cara. Mueve los iconos menos usados a otra pantalla si tapan un detalle que quieres ver."),
    )),
    "spoodle": ("/es/que-es-un-spoodle", "/what-is-a-spoodle", "¿Qué es un spoodle? Un fondo de cockapoo", "Los dos nombres del cruce y cómo encuadrar sus orejas.", (
        ("Spoodle y cockapoo", "Ambos nombres se usan para cruces de cocker spaniel y caniche. El nombre cambia más fácilmente que los rasgos individuales de cada perro."),
        ("Deja aire alrededor de las orejas", "Con orejas largas, separa un poco el retrato del borde. Usa la vista previa del teléfono para comprobar que el reloj tampoco quede encima de los ojos."),
    )),
    "gift-after-loss": ("/es/un-regalo-para-quien-perdio-a-su-perro", "/gift-for-someone-who-lost-a-dog", "Un regalo para alguien que perdió a su perro", "Ideas discretas y palabras sencillas para acompañar a alguien que está de duelo.", (
        ("En los primeros días", "Una nota breve y la oferta de llevar una comida pueden ayudar más que un regalo que la persona tenga que abrir o usar en ese momento."),
        ("Antes de elegir un retrato", "Pregunta si quiere ver fotos o recibir un recuerdo. También puedes ofrecerte a guardar una copia de una foto importante para cuando quiera retomarla."),
        ("Qué puedes decir", "Menciona al perro por su nombre si lo conocías. Un mensaje sencillo como «Me acuerdo de cuando se acercaba a saludar. Estoy pensando en ti» deja espacio para responder cuando pueda."),
    )),
    "memorial-gifts": ("/es/ideas-de-regalos-en-memoria-de-un-perro", "/gifts-for-person-whose-dog-died", "Ideas de regalos en memoria de un perro", "Opciones a partir de una foto, desde un gesto sencillo hasta un recuerdo más elaborado.", (
        ("Tres maneras de usar la misma foto", "Puedes compartirla en privado con una nota, ofrecer una copia impresa o preguntar si le gustaría encargar un retrato. Deja que elija el momento y el formato."),
        ("Usa algo que ya forma parte de su vida", "Un marco que ya tiene o un álbum familiar pueden ser mejores lugares para el recuerdo que un objeto nuevo. Un archivo digital también le da la opción de decidir cuándo verlo."),
        ("Si estás lejos", "Envía una nota o una historia breve. Antes de mandar un regalo, pregunta si quiere recibirlo y cuándo le viene bien."),
    )),
    "daily-drop": ("/es/fondo-del-dia", "/daily-paw-drop", "Fondo gratis de la mascota del día", "Descarga el fondo para teléfono del Daily Paw Drop de LaifuDreams.", ()),
    "videos-es": ("/es/videos", "/videos", "Videos de mascotas de LaifuDreams", "Una selección de clips de mascotas, juegos y transformaciones en fondos.", ()),
    "dog-videos-es": ("/es/videos-de-perros", "/dog-videos", "Videos de perros y fondos de pantalla", "Una selección de aventuras de perros, juegos de razas e ilustraciones.", ()),
}

SAMPLES = {
    "bichon-poodle": "bichon-poodle",
    "bichon-mix": "bichon-frise-poodle-mix",
    "cross-name": "dog-breed-bichon-poodle-cross",
    "white-poochon": "poochon-white",
    "cavoodle": "cavoodle-dog",
    "spoodle": "spoodle",
}
CLIPS = (
    ("personalized-christmas-pet-wallpaper", "Un regalo inspirado en su mascota", "rNZC1FmYNow-christmas-v1.jpg"),
    ("which-dog-breed-are-you-part-1", "¿Qué raza de perro eres? Parte 1", "MKONtPESE2E.jpg"),
    ("which-dog-breed-are-you-part-2", "¿Qué raza de perro eres? Parte 2", "HQ0E1fkN3Ao.jpg"),
    ("which-dog-breed-are-you-part-3", "¿Qué raza de perro eres? Parte 3", "PtbnjGBwBD4.jpg"),
    ("bernie-called-shotgun-and-ended-up-as-my-lock-screen-want-one-of-your-pet", "Bernie terminó en mi pantalla de bloqueo", "gJ6j_wAlPEo.jpg"),
    ("this-dachshund-found-his-own-wallpaper", "Un perro salchicha descubrió su propio fondo", "h2Y1AjO3jtY.jpg"),
    ("would-your-dog-recognize-himself", "¿Tu perro se reconocería en la pantalla?", "yvo9zb2ZoUY.jpg"),
)


def render_followup(key):
    _, _, title, lead, sections = PAGES[key]
    heading=f"<h1>{escape(title)}</h1><p class=\"lead\">{escape(lead)}</p>"
    if key in {"videos-es","dog-videos-es"}:
        clips=CLIPS if key=="videos-es" else CLIPS[1:]
        cards="".join(
            f'<article class="card"><img src="/static/video-index-thumbnails/{pic}" alt="" width="480" height="360" loading="lazy">'
            f'<div><h2>{escape(name)}</h2><a href="/videos/{slug}" hreflang="en">Ver video y ficha en inglés</a></div></article>'
            for slug,name,pic in clips
        )
        hub="/videos" if key=="videos-es" else "/dog-videos"
        return heading+f'<p>Las fichas originales y el audio o texto de algunos clips están en inglés.</p><div class="grid">{cards}</div><p><a href="{hub}" hreflang="en">Ver la colección completa en inglés</a> · <a href="/es/quiz-de-mascotas">Hacer el quiz en español</a></p>'
    if key=="daily-drop":
        return heading+'''<section class="hero split" id="es-paw-drop"><div><h2>Descarga la ilustración de hoy</h2><p>Fondo vertical para teléfono de 1080 × 2340 píxeles en JPG, para uso personal.</p><p>La ilustración cambia a medianoche, hora del Este de EE. UU.</p>
<a class="button" id="es-paw-download" href="/daily-paw-drop">Abrir la página del fondo de hoy en inglés</a></div>
<figure id="es-paw-figure" hidden><img id="es-paw-image" width="1080" height="2340" alt="Vista previa del fondo de pantalla de hoy"></figure></section>
<h2>Úsalo en tu teléfono</h2><p>Guarda la imagen y escoge la foto en los ajustes de fondo. Revisa que el rostro no quede tapado por el reloj.</p>
<p><a href="/es/guias/poner-fondo-en-telefono-tablet-computadora">Cómo poner un fondo de pantalla</a> · <a href="/es/fondos-gratis">Más descargas gratuitas</a></p>'''
    sample=""
    if key in SAMPLES:
        item=SAMPLES[key]
        sample=f'<figure class="es-followup-sample"><img src="/static/keyword-gap/{item}-wallpaper-preview.webp" alt="{escape(title,quote=True)}" loading="lazy"><figcaption><a href="/static/keyword-gap/{item}-wallpaper.webp" download>Descargar el fondo gratuito</a></figcaption></figure>'
    body="".join(f"<h2>{escape(topic)}</h2><p>{escape(text)}</p>" for topic,text in sections)
    links=('/es/fondos-de-perros/razas','Explorar las razas') if key in SAMPLES else ('/es/retratos-personalizados-de-mascotas','Ver las opciones de retrato')
    return f'<article class="es-journal-article">{heading}{sample}{body}<p><a href="{links[0]}">{links[1]}</a> · <a href="/es/guias-de-arte-de-mascotas">Más guías de arte</a></p></article>'
