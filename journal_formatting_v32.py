"""Safe Markdown formatting for LaifuDreams Journal block text."""
import html
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit
import markdown
from markupsafe import Markup

_ALLOWED = {'p','strong','em','a','h3','h4','hr','table','thead','tbody','tr','th','td','code','br','ul','ol','li','blockquote'}

class _Cleaner(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out=[]
    def handle_starttag(self, tag, attrs):
        if tag not in _ALLOWED: return
        safe=[]
        if tag == 'a':
            href=next((v for k,v in attrs if k=='href'),None)
            if href and not any(ord(c)<32 for c in href):
                scheme=urlsplit(href).scheme.lower()
                if scheme in ('http','https') or (not scheme and not href.startswith('//')):
                    safe.append(' href="'+html.escape(href,quote=True)+'"')
                    safe.append(' rel="noopener noreferrer"')
        self.out.append('<'+tag+''.join(safe)+'>')
    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag,attrs)
    def handle_endtag(self, tag):
        if tag in _ALLOWED and tag not in {'hr','br'}: self.out.append('</'+tag+'>')
    def handle_data(self, data): self.out.append(html.escape(data))
    def handle_entityref(self, name): self.out.append(html.escape(html.unescape('&'+name+';')))
    def handle_charref(self, name): self.out.append(html.escape(html.unescape('&#'+name+';')))

def render_markdown(value):
    source=html.escape(str(value or ''),quote=False)
    raw=markdown.markdown(source,extensions=['tables','sane_lists'],output_format='html')
    cleaner=_Cleaner();cleaner.feed(raw);cleaner.close()
    return Markup(''.join(cleaner.out))

def render_inline(value):
    # A numeric heading prefix is text here, not a Markdown list marker.
    source = re.sub(r'^([ \t]*[0-9]+)\.(?=[ \t]|$)', r'\1\\.', str(value or ''))
    rendered = str(render_markdown(source))
    if rendered.startswith('<p>') and rendered.endswith('</p>'):
        rendered=rendered[3:-4]
    return Markup(rendered)
