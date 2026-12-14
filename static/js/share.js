(() => {
  "use strict";
  // Brevo embedded-form localization/configuration. Harmless on pages without the form.
  window.REQUIRED_CODE_ERROR_MESSAGE = "Please choose a country code";
  window.LOCALE = "en";
  window.EMAIL_INVALID_MESSAGE = window.SMS_INVALID_MESSAGE = "Please enter a valid email address and try again.";
  window.REQUIRED_ERROR_MESSAGE = "Please enter your email address to join the Dream List.";
  window.GENERIC_INVALID_MESSAGE = "Please enter a valid email address and try again.";
  window.INVALID_NUMBER = "Please enter a valid email address and try again.";
  window.INVALID_DATE = "Please enter a valid date";
  window.REQUIRED_MULTISELECT_MESSAGE = "Please select at least 1 option";
  window.translation = {common:{selectedList:"{quantity} list selected",selectedLists:"{quantity} lists selected",selectedOption:"{quantity} selected",selectedOptions:"{quantity} selected"}};
  window.AUTOHIDE = false;
  // Load signup providers only after interaction, never merely from scrolling.
  // The provider initializes on execution; CAPTCHA must be ready before it binds.
  const lazyForm = document.getElementById("sib-form");
  if (lazyForm) {
    const button = lazyForm.querySelector('button[type="submit"]');
    const notice = document.getElementById("newsletter-load-status");
    const fallback = document.getElementById("newsletter-load-fallback");
    let state = "idle";
    let preparing = null;
    function message(text) { if (notice) notice.textContent = text; }
    function script(url) {
      return new Promise((resolve, reject) => {
        const node = document.createElement("script");
        node.src = url;
        node.async = true;
        node.addEventListener("load", resolve, {once:true});
        node.addEventListener("error", () => reject(new Error("Signup script unavailable")), {once:true});
        document.head.appendChild(node);
      });
    }
    function prepare() {
      if (preparing || state === "failed") return preparing;
      state = "loading";
      lazyForm.setAttribute("aria-busy", "true");
      if (button) button.disabled = true;
      message("Preparing secure signup…");
      let timer;
      const timeout = new Promise((_, reject) => {
        timer = window.setTimeout(() => reject(new Error("Signup loading timed out")), 20000);
      });
      const providers = (async () => {
        await script("https://www.google.com/recaptcha/api.js?render=6LfCGdUtAAAAAPews21NIR7IMP4w05ZqDlQK9t-b&hl=en");
        if (!window.grecaptcha || typeof window.grecaptcha.ready !== "function") throw new Error("CAPTCHA unavailable");
        await new Promise(resolve => window.grecaptcha.ready(resolve));
        if (state === "failed") return;
        await script("https://sibforms.com/forms/end-form/build/main.js");
        if (lazyForm.getAttribute("novalidate") !== "true") throw new Error("Signup initialization failed");
      })();
      preparing = Promise.race([providers, timeout]).then(() => {
        if (state === "failed") return;
        state = "ready";
        lazyForm.dataset.newsletterReady = "true";
        message("Signup is ready.");
      }).catch(() => {
        state = "failed";
        message("Signup couldn’t load. Reload this page to try again, or open the signup page below.");
        if (fallback) fallback.hidden = false;
      }).finally(() => {
        window.clearTimeout(timer);
        lazyForm.removeAttribute("aria-busy");
        if (button) button.disabled = false;
      });
      return preparing;
    }
    lazyForm.addEventListener("focusin", prepare);
    lazyForm.addEventListener("pointerdown", prepare);
    // Guard native/Enter submission before provider validation and CAPTCHA exist.
    lazyForm.addEventListener("submit", event => {
      if (state === "ready") {
        const consent = lazyForm.querySelector('[name="OPT_IN"]');
        if (consent && consent.checked) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        message("Please agree to receive emails before joining the Dream List.");
        return;
      }
      event.preventDefault();
      event.stopImmediatePropagation();
      prepare();
    }, true);
  }

  // B6.3: Brevo successfully submits and resets the form, but its embedded UI can
  // leave the loader visible on strict-CSP hosts. Treat Brevo's post-success reset
  // as the completion signal and present LaifuDreams' own success state.
  const newsletterForm = document.getElementById("sib-form");
  if (newsletterForm) {
    const successPanel = document.getElementById("success-message");
    const errorPanel = document.getElementById("error-message");
    const submitButton = newsletterForm.querySelector('button[type="submit"]');
    const loader = submitButton ? submitButton.querySelector(".progress-indicator__icon") : null;
    let newsletterSubmitted = false;

    newsletterForm.addEventListener("submit", () => {
      newsletterSubmitted = true;
      if (successPanel) successPanel.style.display = "none";
      if (errorPanel) errorPanel.style.display = "none";
    });

    newsletterForm.addEventListener("reset", () => {
      if (!newsletterSubmitted) return;
      window.setTimeout(() => {
        newsletterSubmitted = false;
        if (loader) loader.style.display = "none";
        if (submitButton) submitButton.disabled = false;
        newsletterForm.style.display = "none";
        if (successPanel) {
          successPanel.style.display = "block";
          successPanel.setAttribute("role", "status");
          successPanel.setAttribute("aria-live", "polite");
        }
      }, 0);
    });
  }

  const roots = document.querySelectorAll("[data-share-controls]");
  if (!roots.length) return;
  function status(root, message) {
    const node = root.querySelector("[data-share-status]");
    if (!node) return;
    node.textContent = message;
    clearTimeout(node._timer);
    node._timer = setTimeout(() => { node.textContent = ""; }, 3500);
  }
  async function copy(value) {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(value); return;
    }
    const area = document.createElement("textarea");
    area.value = value; area.readOnly = true;
    area.style.position = "fixed"; area.style.opacity = "0";
    document.body.appendChild(area); area.select();
    const ok = document.execCommand("copy"); area.remove();
    if (!ok) throw new Error("copy failed");
  }
  roots.forEach((root) => {
    const url = root.dataset.shareUrl || "";
    const title = root.dataset.shareTitle || document.title;
    if (!url) return;
    const nativeButton = root.querySelector("[data-share-native]");
    const copyButton = root.querySelector("[data-share-copy]");
    const facebook = root.querySelector("[data-share-facebook]");
    const x = root.querySelector("[data-share-x]");
    if (facebook) facebook.href = "https://www.facebook.com/sharer/sharer.php?u=" + encodeURIComponent(url);
    if (x) x.href = "https://x.com/intent/post?url=" + encodeURIComponent(url) + "&text=" + encodeURIComponent(title);
    // LAIFUDREAMS-FACEBOOK-FALLBACK-V1
    if (facebook) {
      facebook.addEventListener('click', event => {
        if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        let help = root.querySelector('[data-facebook-help]');
        if (!help) {
          help = document.createElement('p');
          help.dataset.facebookHelp = '';
          help.setAttribute('role', 'status');
          help.setAttribute('aria-live', 'polite');
          root.appendChild(help);
        }
        const shareStatus = root.querySelector('[data-share-status]');
        if (shareStatus) { clearTimeout(shareStatus._timer); shareStatus.textContent = ''; }
        const opening = 'If Facebook opens without a share draft, paste the product link into a new post.';
        help.textContent = 'Opening Facebook. ' + opening;
        // Begin copying during the click gesture. Open synchronously so popup
        // blockers do not reject a window created after awaiting the clipboard.
        const copying = copy(url);
        try { window.open(facebook.href, '_blank', 'noopener,noreferrer'); }
        catch (_) { /* The persistent instructions and Copy Link remain usable. */ }
        copying.then(() => {
          help.textContent = 'Product link copied. ' + opening + ' If Facebook didn’t open, click the Facebook button again.';
        }).catch(() => {
          help.textContent = 'Automatic copying was unavailable. Use Copy Link, then paste into a new Facebook post. Product link: ' + url;
        });
      });
    }

    if (nativeButton) {
      if (!navigator.share) nativeButton.hidden = true;
      else nativeButton.addEventListener("click", async () => {
        try { await navigator.share({title, url}); }
        catch (e) { if (!e || e.name !== "AbortError") status(root, "Sharing is unavailable right now. Try Copy Link."); }
      });
    }
    if (copyButton) copyButton.addEventListener("click", async () => {
      try { await copy(url); status(root, "Link copied!"); }
      catch (_) { status(root, "Couldn’t copy automatically. Copy the page address from your browser."); }
    });
  });
})();

