// QuoteChaser: small progressive enhancements. Every page works without this file.
(function () {
  "use strict";
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const csrf = () => ($('meta[name="csrf-token"]') || {}).content || "";

  // Mobile navigation
  $$("[data-nav-toggle]").forEach((b) => b.addEventListener("click", () => document.body.classList.toggle("nav-open")));
  const scrim = $(".scrim");
  if (scrim) scrim.addEventListener("click", () => document.body.classList.remove("nav-open"));

  // Confirm before destructive actions, then show a loading state on submit
  $$("form").forEach((form) => {
    form.addEventListener("submit", (e) => {
      const msg = form.getAttribute("data-confirm");
      if (msg && !window.confirm(msg)) { e.preventDefault(); return; }
      const btn = e.submitter || $('button[type="submit"]', form);
      if (btn && !btn.hasAttribute("data-no-loading")) {
        btn.classList.add("is-loading");
        if (!$(".spinner", btn)) btn.insertAdjacentHTML("afterbegin", '<span class="spinner" aria-hidden="true"></span>');
        setTimeout(() => btn.classList.remove("is-loading"), 15000);
      }
    });
  });

  // Toasts fade away on their own
  $$(".toast").forEach((t) => {
    const close = () => t.remove();
    const btn = $("button", t);
    if (btn) btn.addEventListener("click", close);
    if (!t.classList.contains("error")) setTimeout(close, 6000);
  });

  // Clickable table rows
  $$("tr[data-href]").forEach((tr) => tr.addEventListener("click", (e) => {
    if (e.target.closest("a, button, form, input, select")) return;
    window.location = tr.getAttribute("data-href");
  }));

  // WhatsApp: record that the chat was opened. It is never recorded as sent.
  $$("a[data-wa-record]").forEach((a) => a.addEventListener("click", () => {
    const body = new FormData();
    body.append("csrf_token", csrf());
    fetch(a.getAttribute("data-wa-record"), { method: "POST", body, credentials: "same-origin" }).then((r) => {
      const note = a.closest("[data-wa-wrap]") && $("[data-wa-note]", a.closest("[data-wa-wrap]"));
      if (r.ok && note) note.hidden = false;
    }).catch(() => {});
  }));

  // Quote form: choose an existing customer or enter a new one
  const pick = $("#customer_id");
  if (pick) {
    const fresh = $("#new-customer");
    const sync = () => { if (fresh) fresh.hidden = pick.value !== ""; };
    pick.addEventListener("change", sync);
    sync();
  }

  // Logo preview before upload
  const logo = $("#logo");
  if (logo) logo.addEventListener("change", () => {
    const f = logo.files && logo.files[0];
    const img = $("#logo-preview");
    if (f && img) { img.src = URL.createObjectURL(f); img.hidden = false; }
  });

  // Copy-to-clipboard buttons
  $$("[data-copy]").forEach((b) => b.addEventListener("click", () => {
    const el = $(b.getAttribute("data-copy"));
    if (!el) return;
    navigator.clipboard.writeText(el.value || el.textContent).then(() => {
      const old = b.textContent; b.textContent = "Copied"; setTimeout(() => (b.textContent = old), 1500);
    });
  }));
})();
