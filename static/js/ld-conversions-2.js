/* Public storefront interactions. Never read form fields or send hrefs. */
(() => {
  'use strict';
  const script = document.currentScript;
  if (!script || window.ldConversionLoaded) return;
  window.ldConversionLoaded = true;

  function productItem(id, rawPrice) {
    if (!/^\d+$/.test(id || '') || !/^[0-9]+(?:\.[0-9]{1,2})?$/.test(rawPrice || '')) return null;
    return {item_id: id, price: Number(rawPrice), quantity: 1};
  }
  const itemId = script.dataset.productId || '';
  const product = productItem(itemId, script.dataset.price);
  const packages = {
    phone: {item_id: 'pocket_star', price: 19.99, quantity: 1},
    single: {item_id: 'solo_star', price: 29.99, quantity: 1},
    multi: {item_id: 'whole_mood', price: 44.99, quantity: 1},
  };
  const payhipPackages = {
    z3cps: {item_id: 'lifetime_pass', price: 99, quantity: 1},
    S2nEY: packages.phone, Gtzko: packages.single, s4Ccu: packages.multi,
  };
  const hosts = new Set(['shop.laifudreams.com', 'payhip.com', 'www.payhip.com']);
  const recent = new Map();
  const allowed = () => window.DreamsConsent?.get().analytics === true
    && !!document.getElementById('dreams-ga4') && typeof window.gtag === 'function';

  function emit(name, item, extra = {}) {
    if (!allowed()) return false;
    const key = name + '|' + (item?.item_id || '');
    const now = Date.now();
    if (now - (recent.get(key) || 0) < 1500) return false;
    recent.set(key, now);
    const data = item ? {currency: 'USD', value: item.price, items: [item]} : {};
    window.gtag('event', name, {...data, ...extra});
    return true;
  }

  let viewed = false;
  function view() {
    if (product && !viewed) viewed = emit('view_item', product);
  }
  window.addEventListener('dreams:consent', view);
  view();

  function onClick(event) {
    const link = event.target.closest?.('a[href]');
    if (!link || !allowed() || event.defaultPrevented) return;
    const url = new URL(link.href, location.href);
    if (url.origin === location.origin) {
      if (link.classList.contains('ld-switch')) {
        emit('language_switch', null, {target_language: link.lang === 'es' ? 'es' : 'en'});
        return;
      }
      const custom = /^\/go\/payhip\/custom\/(phone|single|multi)$/.exec(url.pathname);
      if (custom) {
        emit('select_item', packages[custom[1]], {item_list_name: 'custom_pet_art'});
        emit('begin_checkout', packages[custom[1]]);
      }
      else if (product && url.pathname === '/go/payhip/product/' + itemId) emit('begin_checkout', product);
      else if (url.pathname === '/preview-studio/beta') emit('preview_studio_open');
      else if (/^\/(?:daily-paw-drop\/download|free-wallpapers\/download)\//.test(url.pathname)
               || (link.hasAttribute('download') && url.pathname.startsWith('/static/'))) {
        emit('free_wallpaper_download_click');
      } else if (url.pathname.startsWith('/product/') || url.pathname.startsWith('/es/producto/')) {
        const card = link.closest('[data-ld-item-id]');
        const selected = card && productItem(card.dataset.ldItemId, card.dataset.ldItemPrice);
        if (selected) emit('select_item', selected, {item_list_name: 'wallpaper_catalog'});
        else emit('wallpaper_selection');
      }
      return;
    }
    if (url.protocol !== 'https:' || !hosts.has(url.hostname)) return;
    const key = url.pathname === '/buy'
      ? url.searchParams.get('link') : /^\/b\/([A-Za-z0-9_-]+)\/?$/.exec(url.pathname)?.[1];
    if (!key || !/^[A-Za-z0-9_-]{1,80}$/.test(key)) return;
    const item = payhipPackages[key] || product;
    if (item) emit('begin_checkout', item);
  }
  document.addEventListener('submit', event => {
    const form = event.target;
    if (form.id === 'sib-form' && form.dataset.newsletterReady === 'true' && !event.defaultPrevented) {
      emit('newsletter_submit');
    }
  });
  document.addEventListener('click', onClick);
  document.addEventListener('auxclick', event => { if (event.button === 1) onClick(event); });
})();

