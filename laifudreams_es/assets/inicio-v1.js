(() => {
  const control = document.getElementById('es-reveal');
  if (!control) return;
  const frame = control.closest('.es-demo');
  const render = () => {
    const amount = Number(control.value);
    frame.style.setProperty('--es-photo', amount + '%');
    control.setAttribute('aria-valuetext', amount === 0 ? 'Solo el fondo' : amount === 100 ? 'Solo la foto' : amount + '% de la foto');
  };
  control.closest('.es-compare').hidden = false;
  control.addEventListener('input', render);
  render();
})();
