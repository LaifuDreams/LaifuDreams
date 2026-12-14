
(() => {
  'use strict';
  const root = document.documentElement;
  const system = window.matchMedia('(prefers-color-scheme: dark)');
  const key = 'laifudreams-theme';
  const choices = ['system', 'light', 'dark'];
  const normalize = value => choices.includes(value) ? value : 'system';
  const read = () => {
    try { return normalize(localStorage.getItem(key)); } catch { return 'system'; }
  };
  let choice = read();
  let control;
  function render() {
    root.dataset.ldTheme = choice === 'system' ? (system.matches ? 'dark' : 'light') : choice;
    if (control) control.value = choice;
    const themeColor = document.querySelector('meta[name="theme-color"]');
    if (themeColor && themeColor.dataset.ldOriginalColor === undefined) {
      themeColor.dataset.ldOriginalColor = themeColor.content;
    }
    if (themeColor) {
      themeColor.content = root.dataset.ldTheme === 'dark' ? '#1c1422' : themeColor.dataset.ldOriginalColor;
    }
  }
  render();
  system.addEventListener('change', render);
  window.addEventListener('storage', event => {
    if (event.key === key || event.key === null) {
      choice = read();
      render();
    }
  });
  document.addEventListener('DOMContentLoaded', () => {
    const mount = document.querySelector('.site-header .header-inner, .ps-brand');
    if (!mount) return;
    const label = document.createElement('label');
    label.className = 'ld-theme-picker';
    const title = document.createElement('span');
    const es = root.lang === 'es';
    title.textContent = es ? 'Tema' : 'Theme';
    control = document.createElement('select');
    control.setAttribute("aria-label", title.textContent);
    const labels = es ? ['Sistema', 'Claro', 'Oscuro'] : ['System', 'Light', 'Dark'];
    choices.forEach((name, index) => control.add(new Option(labels[index], name)));
    control.addEventListener('change', () => {
      choice = normalize(control.value);
      try { localStorage.setItem(key, choice); } catch {}
      render();
    });
    label.append(title, control);
    mount.append(label);
    render();
  });
})();
