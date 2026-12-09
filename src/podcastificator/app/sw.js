// Lets the browser install the web UI as an app. Nothing is cached but the page shown when the local
// server is not running and its icon: every request goes to the server first, and a page load that
// fails gets offline.html.
const CACHE = "podcastificator-v1";
const OFFLINE = "/app/offline.html";
const KEPT = [OFFLINE, "/app/icon.svg"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(KEPT)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  if (e.request.mode === "navigate") {
    e.respondWith(fetch(e.request).catch(() => caches.match(OFFLINE)));
  } else if (KEPT.includes(new URL(e.request.url).pathname)) {
    e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
  }
});
