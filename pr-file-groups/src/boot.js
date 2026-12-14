// The only script GitHub gets on every page. It watches for navigation to a
// pull request's changed files and only then asks the extension to load the
// panel, so every other GitHub page carries no extra work.
(function () {
  "use strict";
  const PR_FILES = /^\/[^/]+\/[^/]+\/pull\/\d+\/(files|changes)/;
  let requested = false;
  let last = "";

  function check() {
    if (location.href === last) return;
    last = location.href;
    const app = globalThis.PRFileGroupsApp;
    if (app) return app.navigate();
    if (requested || !PR_FILES.test(location.pathname)) return;
    requested = true;
    chrome.runtime.sendMessage({ type: "prfg-load" }).catch(() => (requested = false));
  }

  // Same-document navigations (GitHub's router uses pushState); the
  // Navigation API fires for those, popstate for back and forward.
  if (globalThis.navigation) navigation.addEventListener("navigatesuccess", check);
  addEventListener("popstate", check);
  document.addEventListener("turbo:load", check);
  check();
})();
