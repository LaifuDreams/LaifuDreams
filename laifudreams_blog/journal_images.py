"""Thumbnails and translated body images shared by both Journal archives."""
from pathlib import Path
import re


COVER_ROOT = Path(__file__).resolve().parent.parent / "static" / "journal-covers-v1"
COVER_URL = "/static/journal-covers-v1/"
SAFE_IMAGE = re.compile(r"/(?:blog-assets|static)/(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_.-]+\.(?:webp|png|jpe?g)(?:\?w=\d+)?", re.I)
SAFE_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def journal_cover(slug, post=None):
    # New English posts can use the first image saved with their entry.
    if SAFE_SLUG.fullmatch(slug) and (COVER_ROOT / (slug + ".webp")).is_file():
        return COVER_URL + slug + ".webp"
    if post:
        for number, block in enumerate(post.get("blocks") or (), 1):
            sources = []
            if block.get("type") == "h2":
                for item in (post.get("section_images") or {}).get(block.get("text"), ()):
                    if isinstance(item, dict) and item.get("file"):
                        sources.append(f"/blog-assets/articles/{slug}/{item['file']}")
            if block.get("type") == "image":
                sources.append(block.get("src"))
            for item in (post.get("image_groups") or {}).get(str(number), ()):
                if isinstance(item, dict):
                    sources.append(item.get("src"))
            for url in sources:
                if isinstance(url, str) and SAFE_IMAGE.fullmatch(url):
                    return url
    return "/static/keyword-gap/breed-guides-hero-v2-small.webp"


SPANISH_GALLERIES = {'aesthetic-dog-wallpapers': {1: (('/static/products/golden-retriever-puppy-dreams-dd179dec.webp?w=640',
                                   'Colección de fondos con un cachorro golden retriever ilustrado.',
                                   640,
                                   849),)},
 'animal-background-wallpapers': {1: (('/static/products/golden-retriever-puppy-dreams-dd179dec.webp?w=640',
                                       'Fondos ilustrados con un cachorro golden retriever.',
                                       640,
                                       849),
                                      ('/static/products/ragdoll-dreams-fluffy-edition-755d665f.webp?w=640',
                                       'Fondos ilustrados con un gato ragdoll de ojos azules.',
                                       640,
                                       640))},
 'behind-laifudreams-custom-pet-wallpapers': {1: (('/static/journal-covers-v1/behind-laifudreams-custom-pet-wallpapers.webp',
                                                   'Foto original de Bernie junto al fondo ilustrado para su '
                                                   'teléfono.',
                                                   640,
                                                   400),)},
 'bernie-photo-to-wallpaper': {1: (('/blog-assets/bernie-photo-to-wallpaper/bernie-photo.jpg',
                                    'Foto de referencia de Bernie, con pajarita a cuadros y cejas color canela.',
                                    1086,
                                    1448),
                                   ('/blog-assets/bernie-photo-to-wallpaper/bernie-portrait.jpg',
                                    'Retrato ilustrado de Bernie, con sus marcas y su pajarita.',
                                    1086,
                                    1448)),
                               3: (('/blog-assets/bernie-photo-to-wallpaper/bernie-wallpaper.jpg',
                                    'Fondo vertical de Bernie sentado, con espacio azul sobre la cabeza.',
                                    709,
                                    1536),
                                   ('/blog-assets/bernie-photo-to-wallpaper/bernie-mockup.jpg',
                                    'Simulación del fondo de Bernie en un teléfono.',
                                    864,
                                    1536)),
                               4: (('/blog-assets/bernie-photo-to-wallpaper/fluffy-reference.jpg',
                                    'Imagen de referencia de Fluffy, con ojos azules y una franja blanca en la '
                                    'cara.',
                                    896,
                                    896),
                                   ('/blog-assets/bernie-photo-to-wallpaper/fluffy-pattern.jpg',
                                    'Patrón ilustrado de Fluffy en distintas poses.',
                                    1254,
                                    1254))},
 'christmas-golden-retriever-puppy-wallpapers': {0: (('/static/journal-covers-v1/christmas-golden-retriever-puppy-wallpapers.webp',
                                                      'Ilustración editorial de un cachorro golden retriever con '
                                                      'elementos navideños.',
                                                      640,
                                                      400),),
                                                 2: (('/static/products/golden-retriever-puppy-dreams-dd179dec.webp?w=640',
                                                      'Colección ilustrada Golden Retriever Puppy Dreams.',
                                                      640,
                                                      849),)},
 'corgi-phone-wallpapers': {4: (('/static/products/wallpaper-pack-preview-Iwv1C-v1.jpg?w=640',
                                 'Fondos turquesa de Corgi Dreams mostrados en un monitor, teléfono y tableta, '
                                 'junto al diseño cuadrado.',
                                 640,
                                 1138),)},
 'custom-pet-wallpapers-before-you-order': {1: (('/blog-assets/articles/personalized-dog-wallpapers-ruxpin-nigel/ruxpin-reveal-preview.jpg',
                                                 'Foto original de Ruxpin junto a su fondo terminado en tonos '
                                                 'crema.',
                                                 386,
                                                 500),)},
 'cute-aesthetic-cat-wallpapers': {1: (('/static/products/ragdoll-dreams-fluffy-edition-755d665f.webp?w=640',
                                        'Fondos ilustrados de gatos ragdoll de la colección Fluffy Edition.',
                                        640,
                                        640),)},
 'cute-kawaii-puppy-wallpapers': {1: (('/static/products/golden-retriever-puppy-dreams-dd179dec.webp?w=640',
                                       'Fondos con un cachorro golden retriever ilustrado en un estilo tierno.',
                                       640,
                                       849),)},
 'do-poodles-shed': {0: (('/static/products/poodle-dreams-wallpaper-pack-590fb3ac.webp?w=640',
                          'Caniches de pelaje rizado en tonos crema, albaricoque y chocolate.',
                          640,
                          640),)},
 'dog-print-wallpaper-for-homes': {1: (('/static/journal-editorial/dog-silhouette-wallcovering.webp',
                                        'Papel pintado color crema con siluetas de perros azul marino, detrás de '
                                        'una consola de madera.',
                                        1024,
                                        1024),),
                                   3: (('/static/journal-editorial/dog-wallcovering-samples.webp',
                                        'Muestras de papel pintado con perros junto a tela, madera y tarjetas de '
                                        'pintura.',
                                        1024,
                                        1024),)},
 'dog-wallpaper-lock-screen-clock': {1: (('/static/journal-covers-v1/dog-wallpaper-lock-screen-clock.webp',
                                          'Retrato ilustrado de Bernie en formato vertical con espacio para el '
                                          'reloj.',
                                          640,
                                          400),)},
 'german-shepherd-wallpapers': {1: (('/static/journal-editorial/german-shepherd-meadow.webp',
                                     'Pastor alemán sentado en un prado bajo un cielo abierto.',
                                     1024,
                                     1024),),
                                3: (('/static/journal-editorial/german-shepherd-framed-art.webp',
                                     'Ilustración enmarcada de un pastor alemán sobre un escritorio.',
                                     1024,
                                     1024),)},
 'golden-retriever-art': {1: (('/static/products/golden-retriever-dreams-wallpaper-pack-7b7cd259.webp?w=640',
                               'Fondos ilustrados de perros golden retriever adultos.',
                               640,
                               636),),
                          2: (('/static/products/golden-retriever-puppy-dreams-dd179dec.webp?w=640',
                               'Colección de fondos ilustrados con un cachorro golden retriever.',
                               640,
                               849),)},
 'how-to-choose-pet-wallpaper': {1: (('/static/journal-covers-v1/how-to-choose-pet-wallpaper.webp',
                                      'Ejemplos de fondos ilustrados de Bernie y Jean Pierre.',
                                      640,
                                      400),)},
 'minimalist-dachshund-wallpapers': {2: (('/static/products/dachshund-dreams-wallpaper-pack-vol-1-4e409ffd.webp?w=640',
                                          'Vista de la colección Dachshund Dreams, con fondos ilustrados de '
                                          'perros salchicha.',
                                          640,
                                          640),)},
 'personalized-dog-wallpapers-ruxpin-nigel': {0: (('/blog-assets/articles/personalized-dog-wallpapers-ruxpin-nigel/ruxpin-reveal-preview.jpg',
                                                   'Foto original de Ruxpin junto a su fondo para teléfono en '
                                                   'tonos crema.',
                                                   386,
                                                   500),),
                                              1: (('/blog-assets/articles/personalized-dog-wallpapers-ruxpin-nigel/ruxpin-cream-preview.jpg',
                                                   'Fondo ilustrado de Ruxpin en tonos crema.',
                                                   230,
                                                   500),
                                                  ('/blog-assets/articles/personalized-dog-wallpapers-ruxpin-nigel/ruxpin-garden-preview.jpg',
                                                   'Ruxpin en la versión con motivos de jardín.',
                                                   230,
                                                   500)),
                                              2: (('/blog-assets/articles/personalized-dog-wallpapers-ruxpin-nigel/nigel-autumn.webp',
                                                   'Fondo de Nigel en una paleta otoñal.',
                                                   258,
                                                   560),
                                                  ('/blog-assets/articles/personalized-dog-wallpapers-ruxpin-nigel/nigel-garden.webp',
                                                   'Nigel en la versión con motivos de jardín.',
                                                   258,
                                                   560)),
                                              3: (('/blog-assets/articles/personalized-dog-wallpapers-ruxpin-nigel/both-dogs.webp',
                                                   'Ruxpin y Nigel juntos en un solo fondo.',
                                                   258,
                                                   560),)},
 'phone-tablet-desktop-wallpaper-sizes': {1: (('/static/journal-covers-v1/phone-tablet-desktop-wallpaper-sizes.webp',
                                               'El fondo de Bernie en formatos vertical, para tableta y '
                                               'panorámico.',
                                               640,
                                               400),)},
 'puppy-schedule': {1: (('/static/journal-covers-v1/puppy-schedule.webp',
                         'Cachorro golden retriever junto a su cama, un tazón de agua y una pelota.',
                         640,
                         400),)},
 'set-dog-wallpaper-on-iphone-android': {1: (('/static/journal-covers-v1/set-dog-wallpaper-on-iphone-android.webp',
                                              'Fondo vertical de Bernie en formato para teléfono.',
                                              640,
                                              400),)},
 'signs-your-dog-loves-you': {0: (('/static/your-pet-dreams/bernie-photo.webp',
                                   'Bernie al aire libre, con las patas delanteras blancas y marcas color canela '
                                   'sobre los ojos.',
                                   1200,
                                   675),),
                              10: (('/static/your-pet-dreams/jean-photo.webp',
                                    'Jean Pierre, un perro salchicha de hocico canoso, al lado de una silla al '
                                    'aire libre.',
                                    675,
                                    1200),)},
 'turn-your-dogs-photo-into-a-phone-wallpaper': {1: (('/static/ruxpin-spotlight/ruxpin-reveal-preview.jpg',
                                                      'Foto de referencia de Ruxpin al lado de su fondo terminado '
                                                      'en tonos crema.',
                                                      386,
                                                      500),
                                                     ('/blog-assets/articles/turn-your-dogs-photo-into-a-phone-wallpaper/tan-dog-closeup-reference.webp',
                                                      'Primer plano de Jean Pierre en interiores, con ojos '
                                                      'oscuros y orejas caídas.',
                                                      709,
                                                      765),
                                                     ('/blog-assets/articles/turn-your-dogs-photo-into-a-phone-wallpaper/tan-dog-side-profile-reference.webp',
                                                      'Foto de perfil de Jean Pierre al aire libre, con el hocico '
                                                      'largo y la oreja caída.',
                                                      980,
                                                      1270)),
                                                 2: (('/blog-assets/articles/turn-your-dogs-photo-into-a-phone-wallpaper/tan-dog-sunlight-example.webp',
                                                      'Jean Pierre descansa al sol sobre el césped, con los ojos '
                                                      'entrecerrados.',
                                                      1500,
                                                      1011),),
                                                 3: (('/blog-assets/articles/turn-your-dogs-photo-into-a-phone-wallpaper/tan-dachshund-wallpaper-mockup.webp',
                                                      'Ilustración de Jean Pierre en un teléfono, con corazones, '
                                                      'huellas y estrellas.',
                                                      864,
                                                      1536),),
                                                 4: (('/blog-assets/articles/turn-your-dogs-photo-into-a-phone-wallpaper/black-tan-dog-photo-example.webp',
                                                      'Bernie tumbado, con sus cejas claras, el hocico pálido y '
                                                      'las patas delanteras blancas.',
                                                      1400,
                                                      788),
                                                     ('/blog-assets/articles/turn-your-dogs-photo-into-a-phone-wallpaper/blue-dog-pattern-example.webp',
                                                      'Patrón azul inspirado en Bernie, con perros ilustrados, '
                                                      'corazones y huellas.',
                                                      720,
                                                      405))},
 'why-i-created-laifudreams': {1: (('/blog-assets/articles/why-i-created-laifudreams/bernie.jpg',
                                    'Bernie, un perro negro, canela y blanco, al aire libre en el parque.',
                                    975,
                                    1300),
                                   ('/blog-assets/articles/why-i-created-laifudreams/jean-pierre.jpg',
                                    'Jean Pierre, un perro salchicha color canela, en el parque.',
                                    975,
                                    1300))}}
