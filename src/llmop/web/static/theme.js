// Sets <html data-theme="light|dark"> before the first paint.
// The choice made with the theme button is kept in localStorage ("llmop-theme");
// without one the page follows the operating system (prefers-color-scheme).
(function () {
  "use strict";
  var KEY = "llmop-theme";
  var root = document.documentElement;
  var media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function stored() {
    try {
      var v = window.localStorage.getItem(KEY);
      return v === "light" || v === "dark" ? v : null;
    } catch (e) {
      return null;
    }
  }

  function apply() {
    root.dataset.theme = stored() || (media && media.matches ? "dark" : "light");
  }

  apply();
  if (media && media.addEventListener) media.addEventListener("change", apply);

  window.llmopTheme = {
    get: function () { return root.dataset.theme; },
    toggle: function () {
      var next = root.dataset.theme === "dark" ? "light" : "dark";
      try { window.localStorage.setItem(KEY, next); } catch (e) { /* private mode: not kept */ }
      root.dataset.theme = next;
      return next;
    },
  };
})();
