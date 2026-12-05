/* Service worker for both installed apps. Its only job is to show a friendly page
   when there is no connection. Nothing else is stored on the phone: pages, code
   and above all booking data always come fresh from the server. */
"use strict";

const CACHE = "offline-v10"; // change the number if a file below changes
const OFFLINE = "/static/offline.html";
const FILES = [OFFLINE, "/static/style.css", "/static/icons/app-192.png"];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(FILES)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((names) => Promise.all(names.filter((n) => n !== CACHE).map((n) => caches.delete(n))))
      .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin
      || url.pathname.startsWith("/api/")) {
    return; // the browser handles it as usual
  }
  if (request.mode === "navigate") {
    event.respondWith(fetch(request).catch(() => caches.match(OFFLINE)));
  } else if (FILES.includes(url.pathname)) {
    event.respondWith(fetch(request).catch(() => caches.match(request)));
  }
});
