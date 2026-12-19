// Keeps the app shell available so Soundpost opens instantly and installs as
// an app. The work itself happens on the server, so API calls always go to
// the network; there is no offline mode for analysis.
const SHELL = 'soundpost-shell-v1';
const FILES = ['./', 'static/styles.css', 'static/app.js', 'static/viewer.js',
  'static/vendor/three.module.min.js', 'static/vendor/OrbitControls.js', 'static/icons/icon-192.png'];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => c.addAll(FILES)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== SHELL).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin || url.pathname.includes('/api/')) return;
  // Network first, so a new version shows up at once; the cache is the fallback.
  e.respondWith(
    fetch(e.request).then((r) => {
      if (r.ok) { const copy = r.clone(); caches.open(SHELL).then((c) => c.put(e.request, copy)); }
      return r;
    }).catch(() => caches.match(e.request).then((r) => r || caches.match('./')))
  );
});
