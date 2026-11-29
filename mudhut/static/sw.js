// Mudhut's service worker. It exists so the browser will install Mudhut as an app and so the app
// opens with something to show when the network is down. It never keeps anything private:
// the API, sign-in, maps and every page are always fetched live.
const VERSION = "__VERSION__";
const CACHE = `mudhut-${VERSION}`;
const OFFLINE = "/offline.html";

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.add(new Request(OFFLINE, { cache: "reload" }))).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k.startsWith("mudhut-") && k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (event) => {
  const req = event.request, url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== self.location.origin) return;
  // Pages: always the live one; only if the network is gone, the offline note.
  if (req.mode === "navigate") {
    // a reverse proxy answers 502-504 when Mudhut is down: show our note, not the proxy's page
    event.respondWith(fetch(req).then((res) => (res.status >= 502 && res.status <= 504 ? caches.match(OFFLINE) : res)).catch(() => caches.match(OFFLINE)));
    return;
  }
  // Scripts, styles and icons come with a ?v=<hash> in the address, so a given address never changes:
  // keeping them is safe and makes the app open instantly. Anything else (API, maps) is not touched.
  if (url.pathname.startsWith("/static/") && url.searchParams.has("v")) {
    event.respondWith(caches.open(CACHE).then(async (cache) => {
      const hit = await cache.match(req);
      if (hit) return hit;
      const res = await fetch(req);
      if (res.ok) event.waitUntil(cache.put(req, res.clone()));
      return res;
    }));
  }
});

// ---- notifications (Settings > Notifications on this device) ---------------------------------------------------------
self.addEventListener("push", (event) => {
  let d = {};
  try { d = event.data ? event.data.json() : {}; } catch { d = { body: event.data ? event.data.text() : "" }; }
  event.waitUntil(self.registration.showNotification(d.title || "Mudhut", {
    body: d.body || "",
    tag: d.tag || undefined,            // the same kind of alert replaces the previous one instead of piling up
    icon: "/static/icon-192.png",
    data: { url: d.url || "/" },
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = (event.notification.data && event.notification.data.url) || "/";
  event.waitUntil((async () => {
    const all = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const c of all) {
      if (new URL(c.url).origin === self.location.origin && "focus" in c) return c.focus();
    }
    return self.clients.openWindow(url);
  })());
});
