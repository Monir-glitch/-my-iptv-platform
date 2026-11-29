/* My IPTV PWA service worker.
   Deliberately does not cache authenticated API responses or private playlists. */
self.addEventListener('install', event => self.skipWaiting());
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', event => {
  const url = new URL(event.request.url);
  if (event.request.method !== 'GET') return;
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/p/')) return;
  // Network-only: always fetch the latest admin UI and avoid storing private data.
});
