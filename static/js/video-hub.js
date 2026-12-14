/* Video Hub 2.0. No inline handlers; compatible with the site's CSP. */
document.addEventListener('DOMContentLoaded', () => {
  const grid = document.querySelector('#vh-grid');
  if (grid) {
    const cards = [...grid.querySelectorAll('.vh-card')];
    const filters = [...document.querySelectorAll('.vh-filter')];
    const search = document.querySelector('#vh-search');
    const more = document.querySelector('.vh-more');
    const status = document.querySelector('.vh-results');
    const empty = document.querySelector('.vh-no-results');
    let filter = 'all', count = 12;
    function render(focusNew = false) {
      const term = search.value.trim().toLocaleLowerCase();
      const matches = cards.filter(c => (filter === 'all' || c.dataset.category === filter) && c.dataset.search.includes(term));
      const previousVisible = cards.filter(c => !c.hidden);
      cards.forEach(c => { c.hidden = true; });
      matches.slice(0, count).forEach(c => { c.hidden = false; });
      more.hidden = matches.length <= count;
      empty.hidden = matches.length !== 0;
      status.textContent = `Showing ${Math.min(count, matches.length)} of ${matches.length} videos`;
      if (focusNew) {
        const firstNew = matches.slice(0, count).find(c => !previousVisible.includes(c));
        if (firstNew) firstNew.focus();
      }
    }
    filters.forEach(button => button.addEventListener('click', () => {
      filter = button.dataset.filter; count = 12;
      filters.forEach(b => { const active = b === button; b.classList.toggle('is-active', active); b.setAttribute('aria-pressed', String(active)); });
      render();
    }));
    search.addEventListener('input', () => { count = 12; render(); });
    more.addEventListener('click', () => { count += 12; render(true); });
    render();
  }
  const orientation = document.querySelector('.vh-orientation');
  const player = document.querySelector('.vh-player');
  const load = player?.querySelector('.vh-load-player');
  if (load) {
    load.hidden = false;
    load.addEventListener('click', () => {
      const frame = document.createElement('iframe');
      frame.title = player.dataset.title;
      frame.allow = 'accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share';
      frame.allowFullscreen = true;
      frame.referrerPolicy = 'strict-origin-when-cross-origin';
      frame.src = player.dataset.embed;
      player.replaceChildren(frame);
      frame.focus();
    }, { once: true });
  }
  if (orientation && player) {
    orientation.hidden = false;
    orientation.addEventListener('click', () => {
      orientation.setAttribute('aria-pressed', String(player.classList.toggle('vh-portrait')));
    });
  }
  document.querySelectorAll('.vh-wrap img').forEach(img => {
    let attempts = 0;
    const fallback = () => {
      if (!img.src.includes('i.ytimg.com/vi/')) return;
      if (attempts < 2) {
        img.src = img.src.replace(/\/(hqdefault|mqdefault|default)\.jpg$/, '/' + ['mqdefault', 'default'][attempts++] + '.jpg');
      } else { img.alt = 'Thumbnail unavailable — open to watch'; if (img.parentElement) img.parentElement.classList.add('is-unavailable'); }
    };
    img.addEventListener('error', fallback);
    if (img.complete && img.naturalWidth === 0) fallback();
  });
});
