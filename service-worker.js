// Bump this when the app shell changes so installed copies pick up the new files.
const CACHE = 'ipo-tracker-v2';
const SHELL = ['./', './index.html', './manifest.json', './icon.svg'];

self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(SHELL)));
  self.skipWaiting();
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
  );
  self.clients.claim();
});

self.addEventListener('fetch', event => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);

  // Third-party APIs (e.g. InvestorGain fallback): let the browser handle them.
  if (url.origin !== self.location.origin) return;

  // Pages and data files: network first so updates show up immediately,
  // cached copy only when offline (fix #2).
  const networkFirst = req.mode === 'navigate' || url.pathname.includes('/data/') ||
                       url.pathname.endsWith('/') || url.pathname.endsWith('.html');
  if (networkFirst) {
    event.respondWith(
      fetch(req).then(res => {
        if (res.ok) {
          const copy = res.clone();
          caches.open(CACHE).then(c => c.put(url.pathname, copy));
        }
        return res;
      }).catch(() => caches.match(url.pathname).then(r => r || caches.match('./index.html')))
    );
    return;
  }

  // Icons, manifest: cache first.
  event.respondWith(caches.match(req).then(cached => cached || fetch(req)));
});
