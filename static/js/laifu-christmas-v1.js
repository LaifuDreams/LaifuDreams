/* Use the existing LaifuDreams consent adapter; no new tracker or identifiers. */
(() => {
  const allowed = () => navigator.globalPrivacyControl !== true && navigator.doNotTrack !== '1' && window.doNotTrack !== '1' && /(?:^|;\s*)consent_v1=v2\.a1\.m[01](?:;|$)/.test(document.cookie) && typeof window.gtag === 'function';
  const track = (name, params) => { if (allowed()) window.gtag('event', name, params); };
  document.querySelectorAll('[data-ldx-copy]').forEach(button => {
    if (!navigator.clipboard || !window.isSecureContext) return;
    button.hidden = false;
    button.addEventListener('click', async () => {
      const status = button.closest('.ldx-offer').querySelector('.ldx-copy-status');
      try { await navigator.clipboard.writeText(button.dataset.ldxCopy); status.textContent = 'Coupon copied!'; track('christmas_coupon_copy', {campaign:'christmas_2026'}); }
      catch { status.textContent = 'Copy the visible code DREAM50 manually.'; }
    });
  });
  document.querySelectorAll('[data-ldx-order]').forEach(a => a.addEventListener('click', () => track('christmas_order_click',{campaign:'christmas_2026',page_path:location.pathname})));
  document.querySelectorAll('[data-ldx-video]').forEach(v => {
    let started = false;
    v.addEventListener('play', () => { if (!started) { started = true; track('christmas_video_start',{video_id:'rNZC1FmYNow'}); } });
    v.addEventListener('ended', () => track('christmas_video_complete',{video_id:'rNZC1FmYNow'}));
  });
})();
