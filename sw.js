// The Pages build replaces this token when any public file changes.
const scope = new URL(self.registration.scope);
const prefix = 'cafe-shell:' + scope.pathname + ':';
const version = prefix + 'b89c1c902cf0fd0c';
const urls = ['index.html', 'manifest.webmanifest', 'icon-192.png', 'icon-512.png',
              'maskable.png', 'apple-touch-icon.png'].map(name => new URL(name, scope).href);

self.addEventListener('install', event => {
  event.waitUntil((async () => {
    const cache = await caches.open(version);
    await cache.addAll(urls.map(url => new Request(url, {cache: 'reload'})));
  })());
});

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) {
      if (key.startsWith(prefix) && key !== version) await caches.delete(key);
    }
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== scope.origin) return;
  url.search = '';
  const key = url.href === scope.href ? urls[0] : url.href;
  // Never cache device data or queue commands, even if the controller is offline.
  if (!urls.includes(key)) return;
  event.respondWith((async () => {
    const cache = await caches.open(version);
    const hit = await cache.match(key);
    if (hit) return hit;
    const response = await fetch(key);
    if (response.ok) await cache.put(key, response.clone());
    return response;
  })());
});
