(() => {
  "use strict";
  // Brevo embedded-form localization/configuration. Harmless on pages without the form.
  window.REQUIRED_CODE_ERROR_MESSAGE = "Selecciona un código de país";
  window.LOCALE = "es";
  window.EMAIL_INVALID_MESSAGE = window.SMS_INVALID_MESSAGE = "Introduce un correo válido y vuelve a intentarlo.";
  window.REQUIRED_ERROR_MESSAGE = "Introduce tu correo para suscribirte al boletín.";
  window.GENERIC_INVALID_MESSAGE = "Introduce un correo válido y vuelve a intentarlo.";
  window.INVALID_NUMBER = "Introduce un correo válido y vuelve a intentarlo.";
  window.INVALID_DATE = "Introduce una fecha válida";
  window.REQUIRED_MULTISELECT_MESSAGE = "Selecciona al menos una opción";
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
      message("Preparando la suscripción segura…");
      let timer;
      const timeout = new Promise((_, reject) => {
        timer = window.setTimeout(() => reject(new Error("Signup loading timed out")), 20000);
      });
      const providers = (async () => {
        await script("https://www.google.com/recaptcha/api.js?render=6LfCGdUtAAAAAPews21NIR7IMP4w05ZqDlQK9t-b&hl=es");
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
        message("Ya puedes suscribirte.");
      }).catch(() => {
        state = "failed";
        message("No se pudo cargar el formulario. Recarga la página o usa el enlace de suscripción.");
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
        message("Acepta recibir correos para suscribirte al boletín.");
        return;
      }
      event.preventDefault();
      event.stopImmediatePropagation();
      prepare();
    }, true);
  }


})();
