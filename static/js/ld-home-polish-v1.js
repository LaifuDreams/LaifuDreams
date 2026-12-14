(() => {
  const footer = document.querySelector('#ld-foot');
  if (footer) {
    const wide = matchMedia('(min-width: 769px)');
    const groups = footer.querySelectorAll('details.ld-foot-group');
    function setFooterLayout() {
      groups.forEach(group => { group.open = wide.matches; });
    }
    setFooterLayout();
    wide.addEventListener('change', setFooterLayout);

    // The consent adapter may execute before or after this deferred script.
    function attachConsentLayout() {
      const settings = footer.querySelector('.dreams-cookie-settings');
      const slot = footer.querySelector('.ld-foot-utility');
      if (settings && slot && settings.parentNode !== slot) slot.appendChild(settings);
      const banner = document.getElementById('dreams-consent');
      if (!banner) return false;
      if (!('ResizeObserver' in window)) return true;
      const clearance = new ResizeObserver(() => {
        const height = Math.ceil(banner.getBoundingClientRect().height);
        document.body.style.setProperty('--ld-consent-clearance', (height + 18) + 'px');
      });
      clearance.observe(banner);
      return true;
    }
    if (!attachConsentLayout()) {
      const observer = new MutationObserver(() => {
        if (attachConsentLayout()) observer.disconnect();
      });
      observer.observe(document.body, { childList: true });
      addEventListener('load', () => observer.disconnect(), { once: true });
    }
  }

  const range = document.querySelector('#ldp-reveal, #es-reveal');
  if (!range) return;
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  if (motion.matches || !('IntersectionObserver' in window)) return;
  const stage = range.closest('.ldp-stage, .es-demo');
  if (!stage) return;

  let stopped = false;
  let frame = 0;
  let timer = 0;
  function value(amount) {
    range.value = String(amount);
    range.dispatchEvent(new Event('input', { bubbles: true }));
  }
  function stop(finish) {
    if (stopped) return;
    stopped = true;
    clearTimeout(timer);
    cancelAnimationFrame(frame);
    inView.disconnect();
    if (finish) value(0);
  }
  const inView = new IntersectionObserver(entries => {
    if (stopped || !entries.some(entry => entry.isIntersecting)) return;
    inView.disconnect();
    const original = stage.querySelector('.ldp-photo-layer, .es-phone-original');
    const start = () => {
      if (stopped || document.hidden || range.matches(':focus')) return;
      value(100);
      timer = setTimeout(() => {
        const startTime = performance.now();
        function sweep(now) {
          const elapsed = Math.min(1, (now - startTime) / 1150);
          const easing = elapsed * elapsed * (3 - 2 * elapsed);
          value(Math.round(100 * (1 - easing)));
          if (elapsed < 1) frame = requestAnimationFrame(sweep);
        }
        frame = requestAnimationFrame(sweep);
      }, 500);
    };
    if (original && !original.complete) original.addEventListener('load', start, { once: true });
    else if (!original || original.naturalWidth) start();
  }, { threshold: .25 });
  for (const event of ['pointerdown', 'keydown', 'focusin']) {
    range.addEventListener(event, () => stop(false), { once: true });
  }
  motion.addEventListener('change', () => { if (motion.matches) stop(true); });
  document.addEventListener('visibilitychange', () => { if (document.hidden) stop(true); });
  inView.observe(stage);
})();
