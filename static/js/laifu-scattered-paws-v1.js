(() => {
  'use strict';

  const main = document.querySelector('main');
  if (!main || document.body.classList.contains('ld-paw-wallpaper')) return;

  const regions = [main, ...document.querySelectorAll('footer.site-footer')];
  const ignored = [
    'audio', 'button', 'canvas', 'code', 'iframe', 'input', 'math', 'nav',
    'noscript', 'option', 'pre', 'script', 'select', 'style', 'svg', 'template',
    'textarea', 'video', '[aria-hidden="true"]', '[contenteditable]', '[role="button"]',
    '.button', '.btn', '.ld-paw-text'
  ].join(',');
  const patternedSections = 'main#main > .intro, main#layout > .hero';

  function paintText() {
    const styles = new WeakMap();
    const backdrops = new WeakMap();
    const changes = [];

    function styleFor(element) {
      if (!styles.has(element)) styles.set(element, getComputedStyle(element));
      return styles.get(element);
    }

    // Cards, labels, and other surfaces that already cover the pattern keep their own colors.
    function hasBackdrop(element) {
      if (element === document.body) return false;
      if (backdrops.has(element)) return backdrops.get(element);
      const style = styleFor(element);
      const fills = style.backgroundColor.match(/[\d.]+/g) || [];
      const painted = (fills.length === 3 || Number(fills[3]) >= 0.85)
        || (style.backgroundImage !== 'none' && !style.backgroundClip.includes('text'));
      const result = (painted && !element.matches(patternedSections)) || hasBackdrop(element.parentElement);
      backdrops.set(element, result);
      return result;
    }

    for (const region of regions) {
      const walker = document.createTreeWalker(region, NodeFilter.SHOW_TEXT);
      for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        if (!node.data.trim()) continue;
        const parent = node.parentElement;
        if (!parent || parent.closest(ignored) || hasBackdrop(parent)) continue;
        const style = styleFor(parent);
        if (style.backgroundClip.includes('text') || style.webkitTextFillColor === 'rgba(0, 0, 0, 0)') continue;
        const [red, green, blue] = (style.color.match(/[\d.]+/g) || []).map(Number);
        const isLight = 0.2126 * red + 0.7152 * green + 0.0722 * blue >= 165;
        changes.push({ node, isLight });
      }
    }

    for (const { node, isLight } of changes) {
      const match = /^(\s*)([\s\S]*?)(\s*)$/.exec(node.data);
      const [, before, words, after] = match;
      const span = document.createElement('span');
      span.className = isLight ? 'ld-paw-text ld-paw-text--light' : 'ld-paw-text';
      span.textContent = words;
      node.replaceWith(before, span, after);
    }
  }

  function observeText() {
    for (const region of regions) {
      observer.observe(region, { childList: true, characterData: true, subtree: true });
    }
  }

  // Video filters and the quiz update their own text after the page has loaded.
  const observer = new MutationObserver(() => {
    observer.disconnect();
    try {
      paintText();
    } finally {
      observeText();
    }
  });

  document.body.classList.add('ld-paw-wallpaper');
  try {
    paintText();
  } catch (error) {
    document.body.classList.remove('ld-paw-wallpaper');
    throw error;
  }
  observeText();
})();
