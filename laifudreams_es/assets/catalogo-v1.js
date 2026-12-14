(() => {
  const catalog = document.querySelector('#es-shop-catalog');
  if (!catalog) return;

  const filters = catalog.querySelector('.es-shop-filters');
  const input = filters.querySelector('input');
  const category = filters.querySelector('select');
  const reset = filters.querySelector('button');
  const status = catalog.querySelector('[role="status"]');
  const empty = catalog.querySelector('.es-shop-empty');
  const normalize = (text) => text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
  const products = Array.from(catalog.querySelectorAll('[data-catalog-group]'), (card) => ({
    card,
    group: card.dataset.catalogGroup,
    text: normalize(card.textContent),
  }));

  function update() {
    const terms = normalize(input.value).split(/\s+/).filter(Boolean);
    let visible = 0;
    for (const { card, group, text } of products) {
      const matches = (!category.value || category.value === group) &&
        terms.every((term) => text.includes(term));
      card.hidden = !matches;
      if (matches) visible += 1;
    }
    status.textContent = visible === 1 ? '1 resultado' : visible === products.length
      ? visible + ' paquetes y colecciones'
      : visible + ' resultados';
    empty.hidden = visible > 0;
  }

  input.addEventListener('input', update);
  category.addEventListener('change', update);
  reset.addEventListener('click', () => {
    input.value = '';
    category.value = '';
    update();
    input.focus();
  });
  filters.hidden = false;
  update();
})();
