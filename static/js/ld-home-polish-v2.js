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

  // All public photo-to-wallpaper comparisons use this one-shot reveal.
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const comparisons = [
    ['[data-ldp-comparison]', '.ldp-phone', '.ldp-photo-layer', null],
    ['.es-demo', '.es-phone', '.es-phone-original', null],
    ['[data-ypx-compare]', '.ypx-compare-screen', '.ypx-reveal-photo img', '.ypx-compare-control'],
  ];

  for (const [selector, screenSelector, photoSelector, controlsSelector] of comparisons) {
    for (const stage of document.querySelectorAll(selector)) {
      const range = stage.querySelector('input[type="range"]');
      const screen = stage.querySelector(screenSelector);
      if (!range || !screen) continue;
      if (controlsSelector) {
        const controls = stage.querySelector(controlsSelector);
        if (!controls) continue;
        const render = () => {
          const amount = range.valueAsNumber;
          screen.style.setProperty('--ypx-reveal', amount + '%');
          screen.toggleAttribute('data-split', amount > 0 && amount < 100);
          range.setAttribute('aria-valuetext', amount === 0 ? 'Wallpaper only' :
            amount === 100 ? 'Original photo only' : amount + '% original photo');
        };
        range.addEventListener('input', render);
        render();
        controls.hidden = false;
      }
      if (motion.matches || !('IntersectionObserver' in window)) continue;

      const photo = screen.querySelector(photoSelector);
      const wallpaper = screen.querySelector('img');
      if (!photo || !wallpaper) continue;
      let stopped = false;
      let started = false;
      let visible = false;
      let frame = 0;
      const listeners = new AbortController();
      const {signal} = listeners;
      const setValue = amount => {
        const value = String(amount);
        if (range.value === value) return;
        range.value = value;
        range.dispatchEvent(new Event('input', { bubbles: true }));
      };
      function stop(finish = false) {
        if (stopped) return;
        stopped = true;
        observer.disconnect();
        cancelAnimationFrame(frame);
        listeners.abort();
        if (finish && started) setValue(0);
      }
      function start() {
        if (stopped || started || !visible || document.hidden || motion.matches) return;
        if ([photo, wallpaper].some(image => !image.complete || !image.naturalWidth)) return;
        started = true;
        setValue(100);
        const startTime = performance.now();
        function sweep(now) {
          const progress = Math.min(1, Math.max(0, (now - startTime - 450) / 1750));
          const eased = progress * progress * (3 - 2 * progress);
          setValue(Math.round(100 * (1 - eased)));
          if (progress < 1) frame = requestAnimationFrame(sweep);
          else stop();
        }
        frame = requestAnimationFrame(sweep);
      }
      const observer = new IntersectionObserver(([entry]) => {
        visible = entry.isIntersecting && entry.intersectionRatio >= 0.3;
        if (visible) start();
        else if (started) stop(true);
      }, { threshold: 0.3 });
      photo.addEventListener('load', start, {signal});
      wallpaper.addEventListener('load', start, {signal});
      for (const event of ['pointerdown', 'keydown', 'focusin', 'input']) {
        range.addEventListener(event, interaction => {
          if (event !== 'input' || interaction.isTrusted) stop();
        }, {signal});
      }
      motion.addEventListener('change', () => { if (motion.matches) stop(true); }, {signal});
      document.addEventListener('visibilitychange', () => {
        if (document.hidden && started) stop(true);
        else start();
      }, {signal});
      observer.observe(screen);
    }
  }
})();
