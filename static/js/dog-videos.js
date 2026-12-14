(() => {
  'use strict';
  const player = document.getElementById('dog-player');
  const load = document.getElementById('dog-load-player');
  const wide = document.getElementById('dog-wide-player');
  if (!player || !load || !wide) return;
  load.hidden = false;
  wide.hidden = false;
  load.addEventListener('click', () => {
    if (player.querySelector('iframe')) return;
    const frame = document.createElement('iframe');
    frame.title = 'LaifuDreams dog videos — YouTube playlist';
    frame.allow = 'accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share; fullscreen';
    frame.allowFullscreen = true;
    frame.referrerPolicy = 'strict-origin-when-cross-origin';
    frame.src = player.dataset.embed;
    frame.tabIndex = 0;
    player.replaceChildren(frame);
    frame.focus();
  });
  wide.addEventListener('click', () => {
    const layout = document.querySelector('.dog-cinema-layout');
    const active = layout.classList.toggle('is-wide');
    wide.setAttribute('aria-pressed', String(active));
    wide.textContent = active ? 'Portrait player' : 'Wide player';
  });
})();
