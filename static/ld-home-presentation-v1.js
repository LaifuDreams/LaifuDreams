(() => {
  const comparison = document.querySelector('[data-ldp-comparison]');
  if (!comparison) return;
  const controls = comparison.querySelector('.ldp-compare');
  const range = comparison.querySelector('input[type="range"]');
  if (!controls || !range) return;
  const update = () => {
    const photo = range.valueAsNumber;
    comparison.style.setProperty('--ldp-split', photo + '%');
    comparison.style.setProperty('--ldp-seam', photo > 0 && photo < 100 ? '1' : '0');
    range.setAttribute('aria-valuetext', photo === 0 ? 'Wallpaper only' :
      photo === 100 ? 'Original photo only' : photo + '% original photo, ' + (100 - photo) + '% wallpaper');
  };
  range.addEventListener('input', update);
  update();
  controls.hidden = false;
})();
