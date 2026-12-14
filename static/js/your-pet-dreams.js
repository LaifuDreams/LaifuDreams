'use strict';
(() => {
  const pocketStarCheckout = document.querySelector('[data-pocket-star-checkout]');
  pocketStarCheckout?.addEventListener('click', event => {
    if (event.defaultPrevented || !window.DreamsConsent?.get().analytics ||
        !document.getElementById('dreams-ga4') || typeof window.gtag !== 'function') return;

    const eventParams = { item_id: 'pocket_star' };
    const query = new URLSearchParams(window.location.search);
    for (const key of ['utm_source', 'utm_medium', 'utm_campaign', 'utm_content']) {
      const value = query.get(key);
      if (value && /^[a-zA-Z0-9 _.,~+\-]{1,100}$/.test(value)) eventParams[key] = value;
    }
    window.gtag('event', 'pocket_star_payhip_click', eventParams);
  });

  const dialog = document.getElementById('ypd-image-dialog');
  if (dialog && typeof dialog.showModal === 'function') {
    const full = document.getElementById('ypd-image-full');
    const caption = document.getElementById('ypd-image-caption');
    let opener;
    document.querySelectorAll('[data-ypd-enlarge]').forEach(link => {
      link.addEventListener('click', event => {
        event.preventDefault();
        opener = link;
        const image = link.querySelector('img');
        full.src = link.href;
        full.alt = image.alt;
        caption.textContent = image.alt;
        dialog.showModal();
      });
    });
    dialog.querySelector('button').addEventListener('click', () => dialog.close());
    dialog.addEventListener('click', event => {
      const bounds = dialog.getBoundingClientRect();
      if (event.target === dialog && (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom)) dialog.close();
    });
    dialog.addEventListener('close', () => { if (opener) opener.focus(); });
  }
  const form = document.getElementById('ypd-intake');
  if (!form) return;
  form.addEventListener('submit', event => {
    event.preventDefault();
    if (!form.reportValidity()) return;
    const values = new FormData(form);
    const labels = [
      ['pet_name', 'Pet name'], ['pet_age', 'Age'], ['pet_breed', 'Species / breed / mix'],
      ['pack', 'Pack'], ['appearance', 'Appearance'], ['collar_color', 'Collar or accessory color (if any)'],
      ['collar_style', 'Collar style (if applicable)'], ['theme', 'Theme'], ['features', 'Important features'],
      ['personality', 'Expression / personality'], ['poses', 'Poses / avoid'], ['notes', 'Photo notes / other details']
    ];
    const body = ['Your Pet Dreams enquiry / photo details', '', 'Order reference (if already paid):', '',
      ...labels.map(([key, label]) => label + ': ' + String(values.get(key) || '').trim()),
      '', 'I will attach 1–3 clear original photos in this email.'];
    const href = 'mailto:contact@laifudreams.com?subject=' + encodeURIComponent('Your Pet Dreams — ' + String(values.get('pet_name') || '').trim()) + '&body=' + encodeURIComponent(body.join('\n'));
    document.getElementById('ypd-intake-status').textContent = 'Opening your email draft. Attach your photos and review it before sending. If your email app does not open, copy these answers to contact@laifudreams.com.';
    window.location.href = href;
  });
  // Keep the button inert without JavaScript; avoid sending answers in a GET URL.
  form.querySelector('button').type = 'submit';
})();
