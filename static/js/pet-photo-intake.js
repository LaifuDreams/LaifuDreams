"use strict";

const codeField = document.getElementById("upload-code");
const invite = window.location.hash.slice(1);
if (codeField && /^[A-Za-z0-9_-]{43}$/.test(invite)) {
  codeField.value = invite;
  window.history.replaceState(null, "", window.location.pathname);
}
