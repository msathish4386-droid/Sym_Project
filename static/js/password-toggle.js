// Adds a show/hide "eye" button to every password field on the page.
// Purely presentational: it only switches the input between type="password" and type="text".
(() => {
  "use strict";
  const EYE = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" ' +
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/>' +
    '<circle cx="12" cy="12" r="3"/></svg>';
  const EYE_OFF = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" ' +
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8' +
    'a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/>' +
    '<line x1="1" y1="1" x2="23" y2="23"/></svg>';

  function attach(input) {
    if (input.dataset.passwordToggle) return;
    input.dataset.passwordToggle = "1";

    const group = document.createElement("div");
    group.className = "input-group password-group";
    input.parentNode.insertBefore(group, input);
    group.appendChild(input);

    const button = document.createElement("button");
    button.type = "button"; // never submits the form
    button.className = "btn btn-outline-secondary password-toggle";
    button.setAttribute("aria-label", "Show password");
    button.setAttribute("aria-pressed", "false");
    button.title = "Show password";
    button.innerHTML = EYE;
    group.appendChild(button);

    button.addEventListener("click", () => {
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      button.innerHTML = show ? EYE_OFF : EYE;
      const label = show ? "Hide password" : "Show password";
      button.setAttribute("aria-label", label);
      button.setAttribute("aria-pressed", String(show));
      button.title = label;
      input.focus({ preventScroll: true });
    });

    // Hide the password again when the form is submitted, so it isn't left visible
    // on screen and the browser's password manager still recognises the field.
    if (input.form) input.form.addEventListener("submit", () => { input.type = "password"; });
  }

  document.querySelectorAll('input[type="password"]').forEach(attach);
})();
