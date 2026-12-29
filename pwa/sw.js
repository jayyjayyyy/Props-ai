const CACHE = "better-bets-pwa-v2";
const SHELL = ["/", "/pwa/styles.css", "/pwa/app.js", "/manifest.json", "/static/icon.png"];
const BOARD_PATHS = ["/api/board", "/api/explore"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim())
  );
});

function isBoardApi(url) {
  return BOARD_PATHS.some((p) => url.pathname === p);
}

function isShellAsset(url) {
  const path = url.pathname;
  return path === "/" || path.endsWith(".html") || path.endsWith(".js") || path.endsWith(".css")
    || path === "/manifest.json" || path.startsWith("/pwa/") || path.startsWith("/static/");
}

async function putBoard(request, response) {
  const cache = await caches.open(CACHE);
  const savedAt = new Date().toISOString();
  const headers = new Headers(response.headers);
  headers.set("X-Saved-At", savedAt);
  headers.set("X-Offline-Cache", "1");
  const body = await response.clone().blob();
  await cache.put(request, new Response(body, { status: response.status, statusText: response.statusText, headers }));
  await cache.put("/api/board-meta", new Response(JSON.stringify({ saved_at: savedAt, url: request.url }), {
    headers: { "Content-Type": "application/json", "X-Saved-At": savedAt },
  }));
}

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;

  if (url.pathname.startsWith("/api/")) {
    event.respondWith((async () => {
      try {
        const resp = await fetch(event.request);
        if (resp.ok && isBoardApi(url) && event.request.method === "GET") {
          event.waitUntil(putBoard(event.request, resp.clone()));
        }
        return resp;
      } catch (err) {
        const cache = await caches.open(CACHE);
        const hit = await cache.match(event.request)
          || await cache.match("/api/board?sport=All")
          || await cache.match("/api/board")
          || await cache.match("/api/explore");
        if (hit) return hit;
        return new Response(JSON.stringify({
          offline: true,
          rows: [],
          n: 0,
          note: "Offline and no saved board yet.",
        }), { status: 503, headers: { "Content-Type": "application/json" } });
      }
    })());
    return;
  }

  if (isShellAsset(url) || event.request.mode === "navigate") {
    event.respondWith((async () => {
      try {
        const resp = await fetch(event.request);
        if (resp.ok) {
          const copy = resp.clone();
          const cache = await caches.open(CACHE);
          await cache.put(event.request, copy);
        }
        return resp;
      } catch (err) {
        const hit = await caches.match(event.request);
        return hit || caches.match("/");
      }
    })());
    return;
  }

  event.respondWith(
    caches.match(event.request).then((hit) => hit || fetch(event.request).then((resp) => {
      const copy = resp.clone();
      caches.open(CACHE).then((cache) => cache.put(event.request, copy));
      return resp;
    }).catch(() => caches.match("/")))
  );
});
