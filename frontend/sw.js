// Service worker minimal : shell réseau d'abord pour éviter une UI périmée.
const CACHE = "snips-shell-v3";
const SHELL = ["/app/", "/app/index.html", "/app/manifest.webmanifest"];
self.addEventListener("install", e =>
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())));
self.addEventListener("activate", e => e.waitUntil((async () => {
  const keys = await caches.keys();
  await Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k)));
  await self.clients.claim();
})()));
self.addEventListener("fetch", e => {
  if (e.request.method !== "GET") return;              // ne pas cacher les actions
  const url = new URL(e.request.url);
  if (url.pathname.startsWith("/app/")) {              // shell : réseau, puis fallback cache
    e.respondWith((async () => {
      const cache = await caches.open(CACHE);
      try {
        const res = await fetch(e.request);
        cache.put(e.request, res.clone());
        return res;
      } catch (_) {
        const cached = await caches.match(e.request);
        if (cached) return cached;
        throw _;
      }
    })());
  }
  // tout le reste (API, lecteur) : réseau par défaut
});
