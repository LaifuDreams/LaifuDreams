"use strict";

(() => {
  const page = document.querySelector(".ypx");
  if (!page) return;

  const tabList = page.querySelector(".ypx-tabs");
  const tabs = [...tabList.querySelectorAll("[data-ypx-tab]")];
  const panels = tabs.map((tab) => document.getElementById(tab.dataset.ypxTab));

  function selectTab(index, focus = false) {
    tabs.forEach((tab, i) => {
      const selected = i === index;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      panels[i].hidden = !selected;
    });
    if (focus) tabs[index].focus();
  }

  tabList.setAttribute("role", "tablist");
  tabs.forEach((tab, index) => {
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", panels[index].id);
    panels[index].setAttribute("role", "tabpanel");
    panels[index].setAttribute("aria-labelledby", tab.id);
    panels[index].querySelector("h3").hidden = true;
    tab.addEventListener("click", () => selectTab(index));
    tab.addEventListener("keydown", (event) => {
      let next;
      if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
      if (event.key === "ArrowLeft") next = (index - 1 + tabs.length) % tabs.length;
      if (event.key === "Home") next = 0;
      if (event.key === "End") next = tabs.length - 1;
      if (next === undefined) return;
      event.preventDefault();
      selectTab(next, true);
    });
  });
  selectTab(0);
  tabList.hidden = false;

  function revealAnchor() {
    const id = window.location.hash.slice(1);
    if (!id) return;
    const target = document.getElementById(id);
    if (!target || !page.contains(target)) return;
    for (let node = target; node && node !== page; node = node.parentElement) {
      if (node instanceof HTMLDetailsElement) node.open = true;
    }
  }
  window.addEventListener("hashchange", revealAnchor);
  revealAnchor();

  const sticky = page.querySelector(".ypx-sticky");
  const hero = page.querySelector(".ypx-hero-copy");
  const cards = page.querySelector(".ypx-packages");
  const closing = page.querySelector(".ypx-close");
  const help = page.querySelector(".ypx-good-to-know");

  function updateSticky() {
    const partiallyVisible = (element) => {
      const rect = element.getBoundingClientRect();
      return rect.bottom > 0 && rect.top < window.innerHeight;
    };
    sticky.classList.toggle("ypx-sticky-active",
      hero.getBoundingClientRect().bottom <= 0 && ![cards, closing, help].some(partiallyVisible));
  }
  if ("IntersectionObserver" in window) {
    const observer = new IntersectionObserver(updateSticky);
    [hero, cards, closing, help].forEach((item) => observer.observe(item));
    window.addEventListener("resize", updateSticky, {passive: true});
    updateSticky();
  }
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

  page.querySelectorAll("[data-ypx-compare]").forEach((card) => {
    const controls = card.querySelector(".ypx-compare-control");
    const range = controls.querySelector("input");
    const screen = card.querySelector(".ypx-compare-screen");
    let animationFrame;
    let used = false;

    function show(percent) {
      screen.style.setProperty("--ypx-reveal", percent + "%");
      screen.toggleAttribute("data-split", percent > 0 && percent < 100);
    }

    function update() {
      const percent = Number(range.value);
      show(percent);
      range.setAttribute("aria-valuetext",
        percent === 0 ? "Wallpaper only" : percent === 100 ? "Original photo only" : percent + "% original photo");
    }

    function stopDemo() {
      used = true;
      window.cancelAnimationFrame(animationFrame);
      update();
    }

    range.addEventListener("input", stopDemo);
    range.addEventListener("focus", stopDemo);
    range.addEventListener("pointerdown", stopDemo);
    reducedMotion.addEventListener?.("change", (event) => {
      if (event.matches) stopDemo();
    });
    update();
    controls.hidden = false;

    if (!card.hasAttribute("data-ypx-auto") || reducedMotion.matches || !("IntersectionObserver" in window)) return;
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting || entry.intersectionRatio < 0.62) return;
      observer.disconnect();
      if (used || reducedMotion.matches) return;
      let start;
      function frame(time) {
        start ??= time;
        const progress = Math.min((time - start) / 1500, 1);
        show(52 * Math.sin(Math.PI * progress) ** 2);
        if (progress < 1 && !used) animationFrame = window.requestAnimationFrame(frame);
        else update();
      }
      animationFrame = window.requestAnimationFrame(frame);
    }, {threshold: 0.62});
    observer.observe(card);
  });
})();
