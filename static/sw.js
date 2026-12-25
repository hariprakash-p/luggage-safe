/* sw.js - a "service worker": a small script the browser keeps running
   between our pages and the network. It lets the offline page open even
   when there is no network at all.

   Rule: always try the network first. Only if that fails, use the copy that
   offline.js saved when the staff pressed "Download trip". */

self.addEventListener("install", function () { self.skipWaiting(); });
self.addEventListener("activate", function (event) {
  event.waitUntil(self.clients.claim());   // start working without a reload
});

async function answer(request) {
  try {
    return await fetch(request);
  } catch (noNetwork) {
    const saved = await caches.match(request);
    if (saved) return saved;
    // Any other staff page: show the offline page instead of a browser error.
    // Passenger pages (/p/...) are left alone.
    const path = new URL(request.url).pathname;
    if (request.mode === "navigate" && !path.startsWith("/p/")) {
      const offlinePage = await caches.match("/offline");
      if (offlinePage) return offlinePage;
    }
    throw noNetwork;
  }
}

self.addEventListener("fetch", function (event) {
  if (event.request.method === "GET") event.respondWith(answer(event.request));
});
