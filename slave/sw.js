/* Service worker minimal: bikin halaman bisa "Add to Home screen" dan tetap
   terbuka saat Wi-Fi sempat putus. Aset diambil network-first supaya versi
   terbaru dari master selalu dipakai. */
'use strict';

// Naikkan versi setiap kali perilaku cache berubah, lalu hapus cache lama.
const CACHE = 'gigacam-v2';

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) =>
  event.waitUntil(
    caches
      .keys()
      .then((names) => Promise.all(names.filter((name) => name !== CACHE).map((name) => caches.delete(name))))
      .then(() => self.clients.claim())
  )
);

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/mjpeg/')) return;

  event.respondWith(
    fetch(request)
      .then((response) => {
        // Simpan hanya jawaban asli dari master. Jawaban 4xx/5xx dan redirect
        // (mis. ke port HTTPS lain) jangan di-cache, supaya halaman tidak
        // terkunci pada alamat master yang sudah tidak dipakai.
        const cacheable =
          response &&
          response.ok &&
          !response.redirected &&
          response.type === 'basic' &&
          url.origin === self.location.origin;
        if (cacheable) {
          const copy = response.clone();
          caches.open(CACHE).then((cache) => cache.put(request, copy)).catch(() => {});
        }
        return response;
      })
      .catch(() =>
        caches.match(request).then((hit) => {
          if (hit) return hit;
          throw new Error('Tidak ada versi offline untuk ' + request.url);
        })
      )
  );
});
