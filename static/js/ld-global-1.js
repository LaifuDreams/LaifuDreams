(() => {
  const header = document.querySelector('#ld-mast');
  if (!header) return;
  const menus = Array.from(header.querySelectorAll('details'));
  document.addEventListener('click', event => {
    for (const menu of menus) {
      if (!menu.contains(event.target)) menu.open = false;
    }
  });
  header.addEventListener('keydown', event => {
    if (event.key !== 'Escape') return;
    const menu = event.target.closest('details[open]');
    if (menu) {
      menu.open = false;
      menu.querySelector('summary').focus();
      event.preventDefault();
    }
  });
  header.addEventListener('focusout', event => {
    if (event.relatedTarget && !header.contains(event.relatedTarget)) {
      for (const menu of menus) menu.open = false;
    }
  });
})();
