// Service worker minimal : cache du shell, réseau pour le reste (§18).
const CACHE = "snips-shell-v1";
const SHELL = ["/app/", "/app/index.html", "/app/manifest.webmanifest"];
self.addEventListener("install", e =>
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())));
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", e => {
  if (e.request.method !== "GET") return;              // ne pas cacher POST/audio
  const url = new URL(e.request.url);
  if (url.pathname.startsWith("/app/")) {              // shell : cache-first
    e.respondWith(caches.match(e.request).then(r => r || fetch(e.request)));
  }
  // tout le reste (API, audio) : réseau par défaut
});
