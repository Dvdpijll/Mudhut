// Makes Mudhut installable as an app: registers the service worker and offers an Install button.
// Browsers only allow this over https (or on localhost); elsewhere the button simply never appears.
(() => {
  document.addEventListener("error", (event) => {
    if (event.target instanceof HTMLImageElement && event.target.hasAttribute("data-avatar")) event.target.remove();
  }, true);
  const button = document.getElementById("install-app");
  const standalone = () => window.matchMedia?.("(display-mode: standalone)").matches || navigator.standalone === true;
  const ios = () => /iphone|ipad|ipod/i.test(navigator.userAgent) && /safari/i.test(navigator.userAgent) && !/crios|fxios|edgios|fbav|instagram/i.test(navigator.userAgent) && !window.MSStream;
  let deferred = null;

  try { if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {}); } catch { /* not allowed here */ }
  if (!button || standalone()) return;

  window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); deferred = e; button.hidden = false; });
  window.addEventListener("appinstalled", () => { deferred = null; button.hidden = true; });
  // iPhones never fire the event: show the button and explain the two taps instead.
  if (ios()) button.hidden = false;

  button.onclick = async () => {
    if (deferred) {
      deferred.prompt();
      try { await deferred.userChoice; } catch { /* closed */ }
      deferred = null; button.hidden = true;
    } else if (ios()) {
      alert("To install Mudhut on this device: tap the Share button in Safari, then Add to Home Screen.");
    }
  };
})();
