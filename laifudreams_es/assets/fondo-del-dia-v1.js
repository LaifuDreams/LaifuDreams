(() => {
  const download = document.getElementById('es-paw-download');
  if (!download) return;

  function dailyPath(value, kind) {
    if (!value) return null;
    const url = new URL(value, location.origin);
    if (url.origin !== location.origin || url.search || url.hash) return null;
    const prefix = '/daily-paw-drop/' + kind + '/';
    if (!url.pathname.startsWith(prefix)) return null;
    const key = url.pathname.slice(prefix.length);
    return /^[a-z0-9-]+$/i.test(key) ? {path: url.pathname, key} : null;
  }

  async function showToday() {
    try {
      const result = await fetch('/daily-paw-drop', {credentials: 'omit', cache: 'no-store'});
      if (!result.ok) return;
      const doc = new DOMParser().parseFromString(await result.text(), 'text/html');
      const card = doc.querySelector('section#daily-paw-drop');
      if (!card) return;
      const file = dailyPath(card.querySelector('[data-paw-event="download"]')?.getAttribute('href'), 'download');
      const preview = dailyPath(card.querySelector('img.paw-drop-art')?.getAttribute('src'), 'preview');
      if (!file || !preview || file.key !== preview.key) return;

      const figure = document.getElementById('es-paw-figure');
      const image = document.getElementById('es-paw-image');
      image.addEventListener('load', () => { figure.hidden = false; }, {once: true});
      image.src = preview.path;
      download.href = file.path;
      download.download = '';
      download.textContent = 'Descargar gratis el fondo de hoy';
    } catch {
      // The existing English download page remains available if the request fails.
    }
  }

  showToday();
})();
