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

  // Start with the photo and count only time the comparison can actually be seen.
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const comparisons = [
    ['[data-ldp-comparison]', '.ldp-phone', '.ldp-photo-layer', null],
    ['.es-demo', '.es-phone', '.es-phone-original', null],
    ['[data-ypx-compare]', '.ypx-compare-screen', '.ypx-reveal-photo img', '.ypx-compare-control'],
  ];

  function visibleEnough(screen, banner) {
    const viewport = window.visualViewport;
    const left = viewport?.offsetLeft ?? 0;
    const top = viewport?.offsetTop ?? 0;
    const width = viewport?.width ?? document.documentElement.clientWidth;
    const height = viewport?.height ?? window.innerHeight;
    const rect = screen.getBoundingClientRect();
    const x1 = Math.max(rect.left, left);
    const x2 = Math.min(rect.right, left + width);
    const y1 = Math.max(rect.top, top);
    const y2 = Math.min(rect.bottom, top + height);
    if (x1 >= x2 || y1 >= y2) return false;

    let area = (x2 - x1) * (y2 - y1);
    if (banner && !banner.hidden) {
      const overlay = banner.getBoundingClientRect();
      const coveredWidth = Math.max(0, Math.min(x2, overlay.right) - Math.max(x1, overlay.left));
      const coveredHeight = Math.max(0, Math.min(y2, overlay.bottom) - Math.max(y1, overlay.top));
      area -= coveredWidth * coveredHeight;
    }
    const fitArea = Math.min(rect.width, width) * Math.min(rect.height, height);
    return fitArea > 0 && area >= fitArea * 0.72;
  }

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
      if (motion.matches || range.matches(':focus')) continue;

      const photo = screen.querySelector(photoSelector);
      const wallpaper = screen.querySelector('img');
      if (!photo || !wallpaper) continue;

      const listeners = new AbortController();
      const {signal} = listeners;
      let frame = 0;
      let prepared = false;
      let previousTime = null;
      let visibleTime = 0;
      let banner = null;
      const resize = 'ResizeObserver' in window ? new ResizeObserver(schedule) : null;

      function setValue(amount) {
        const value = String(amount);
        if (range.value === value) return;
        range.value = value;
        range.dispatchEvent(new Event('input', { bubbles: true }));
      }

      function stop(finish = false) {
        if (signal.aborted) return;
        cancelAnimationFrame(frame);
        resize?.disconnect();
        listeners.abort();
        if (finish && prepared) setValue(0);
      }

      function schedule() {
        if (!frame && !signal.aborted) frame = requestAnimationFrame(update);
      }

      function update(now) {
        frame = 0;
        if (document.hidden) {
          previousTime = null;
          return;
        }
        if (!banner) {
          banner = document.getElementById('dreams-consent');
          if (banner) resize?.observe(banner);
        }
        if (!prepared) {
          if (![photo, wallpaper].every(image => image.complete && image.naturalWidth)) return;
          prepared = true;
          setValue(100);
        }
        if (!visibleEnough(screen, banner)) {
          previousTime = null;
          return;
        }

        if (previousTime !== null) visibleTime += Math.min(now - previousTime, 50);
        previousTime = now;
        const progress = Math.min(1, Math.max(0, (visibleTime - 450) / 1750));
        const eased = progress * progress * (3 - 2 * progress);
        setValue(Math.round(100 * (1 - eased)));
        if (progress < 1) schedule();
        else stop();
      }

      for (const image of [photo, wallpaper]) {
        image.addEventListener('load', schedule, {signal});
        image.addEventListener('error', () => stop(true), {signal});
      }
      for (const event of ['pointerdown', 'keydown', 'focusin', 'input']) {
        range.addEventListener(event, interaction => {
          if (event !== 'input' || interaction.isTrusted) stop();
        }, {signal});
      }
      motion.addEventListener('change', () => { if (motion.matches) stop(true); }, {signal});
      window.addEventListener('scroll', schedule, {passive: true, signal});
      window.addEventListener('resize', schedule, {passive: true, signal});
      window.addEventListener('load', schedule, {once: true, signal});
      window.addEventListener('dreams:consent', schedule, {signal});
      window.visualViewport?.addEventListener('resize', schedule, {signal});
      window.visualViewport?.addEventListener('scroll', schedule, {passive: true, signal});
      document.addEventListener('visibilitychange', () => {
        previousTime = null;
        schedule();
      }, {signal});
      resize?.observe(screen);
      schedule();
    }
  }
})();
