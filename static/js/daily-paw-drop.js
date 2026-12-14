(() => {
  const drop = document.querySelector('#daily-paw-drop');
  if (drop) {
    const {pet, product, slug, day, deadline, shareUrl} = drop.dataset;
    const expires = Date.parse(deadline);
    const count = drop.querySelector('[data-paw-count]');
    const next = drop.querySelector('[data-paw-next]');
    const status = drop.querySelector('[data-paw-status]');
    const share = drop.querySelector('[data-paw-share]');
    const sent = new Set();

    function event(action, method) {
      if (!window.DreamsConsent?.get()?.analytics || typeof window.gtag !== 'function') return;
      const key = method ? action + ':' + method : action;
      if (sent.has(key)) return;
      sent.add(key);
      const params = {featured_pet: pet, product_id: product, product_slug: slug, placement: 'homepage', drop_date: day};
      if (method) params.method = method;
      window.gtag('event', 'daily_paw_drop_' + action, params);
    }

    function countdown() {
      const seconds = Math.ceil((expires - Date.now()) / 1000);
      if (seconds <= 0) {
        count.hidden = true;
        next.textContent = 'The next wallpaper is ready. ';
        const refresh = document.createElement('a');
        refresh.href = '/#daily-paw-drop';
        refresh.textContent = 'Refresh to see the new drop';
        refresh.addEventListener('click', () => window.location.reload());
        next.append(refresh);
        const button = drop.querySelector('[data-paw-event="download"]');
        button.removeAttribute('download');
        button.href = refresh.href;
        button.textContent = 'See the new wallpaper';
        return false;
      }
      const units = [Math.floor(seconds / 3600), Math.floor(seconds % 3600 / 60), seconds % 60];
      count.textContent = units.map(unit => String(unit).padStart(2, '0')).join(':');
      count.hidden = false;
      return true;
    }

    if (Number.isFinite(expires) && countdown()) {
      const timer = setInterval(() => {
        if (!countdown()) clearInterval(timer);
      }, 1000);
    }

    drop.addEventListener('click', click => {
      const target = click.target.closest('[data-paw-event]');
      if (!target) return;
      if (target.dataset.pawEvent === 'download' && Date.now() >= expires) {
        click.preventDefault();
        window.location.reload();
        return;
      }
      event(target.dataset.pawEvent, target.dataset.pawMethod);
    });

    share.hidden = !navigator.share && !navigator.clipboard;
    share.addEventListener('click', async () => {
      try {
        if (navigator.share) {
          await navigator.share({title: 'Daily Paw Drop | LaifuDreams', text: 'Today’s free ' + pet + ' wallpaper', url: shareUrl});
          event('share', 'native');
        } else {
          await navigator.clipboard.writeText(shareUrl);
          status.textContent = 'Link copied.';
          event('share', 'copy_link');
        }
      } catch (error) {
        if (error.name === 'AbortError') return;
        if (navigator.clipboard) {
          try {
            await navigator.clipboard.writeText(shareUrl);
            status.textContent = 'Link copied.';
            event('share', 'copy_link');
            return;
          } catch (_) { /* The visible social links are still available. */ }
        }
        status.textContent = 'Use one of the social links to share this drop.';
      }
    });

    let seen = !('IntersectionObserver' in window);
    if (!seen) {
      const observer = new IntersectionObserver(entries => {
        if (!entries.some(entry => entry.isIntersecting)) return;
        seen = true;
        event('view');
        observer.disconnect();
      });
      observer.observe(drop);
    }
    if (seen) event('view');
    window.addEventListener('dreams:consent', () => {
      // The existing consent script emits its initial event before exposing
      // DreamsConsent, so defer the lookup until that script has finished.
      queueMicrotask(() => { if (seen) event('view'); });
    });
  }

  for (const button of document.querySelectorAll('[data-copy-caption]')) {
    button.hidden = false;
    button.addEventListener('click', async () => {
      const field = document.getElementById(button.dataset.copyCaption);
      const status = document.querySelector('[data-caption-status]');
      try {
        await navigator.clipboard.writeText(field.value);
        status.textContent = 'Caption copied.';
      } catch (_) {
        field.focus();
        field.select();
        status.textContent = 'Caption selected. Use your device’s copy command.';
      }
    });
  }
})();
