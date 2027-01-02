{% load static %}
/*
 * Tally service worker.
 *
 * Three jobs:
 *   1. On install, precache the app shell so Today loads instantly on revisit
 *      and offline.
 *   2. On fetch, serve from cache with stale-while-revalidate for GETs;
 *      navigation requests fall back to an offline page.
 *   3. Queue failed POSTs to /habits/<id>/entries/ in IndexedDB, then replay
 *      them on `sync` events (Chrome/Edge/Android). iOS Safari has no
 *      Background Sync API — entries stay queued until the user re-opens
 *      the app with network, at which point we flush on the next 'online' event.
 *
 * Served by a Django view at the origin root so its scope controls the whole app.
 */

const CACHE_VERSION = "tally-v3";
const PRECACHE_URLS = [
  "/today/",
  "/offline/",
  "{% static 'css/tokens.css' %}",
  "{% static 'css/components.css' %}",
  "{% static 'icons/tally-icon.svg' %}",
  "{% static 'icons/icon-192.png' %}",
  "{% static 'js/pwa.js' %}",
  "{% static 'js/glass.js' %}",
  "https://unpkg.com/htmx.org@2.0.3",
  "https://cdn.jsdelivr.net/npm/alpinejs@3.14.1/dist/cdn.min.js",
];

// ---------- Install: precache shell ----------
self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_VERSION).then((cache) =>
      cache.addAll(PRECACHE_URLS).catch((err) => {
        // Partial-precache tolerance: if one asset fails (CDN hiccup), cache
        // what we can and move on. The runtime cache will backfill.
        console.warn("[sw] precache partial failure:", err);
      }),
    ),
  );
  self.skipWaiting();
});

// ---------- Activate: nuke old caches ----------
self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((names) =>
      Promise.all(
        names.filter((n) => n !== CACHE_VERSION).map((n) => caches.delete(n)),
      ),
    ),
  );
  self.clients.claim();
});

// ---------- Fetch: SWR for GETs, offline page for failed nav ----------
self.addEventListener("fetch", (event) => {
  const req = event.request;

  // Entry logging goes through its own queued-POST handler.
  if (req.method === "POST" && req.url.includes("/entries/")) {
    event.respondWith(queueOrPost(req.clone()));
    return;
  }

  if (req.method !== "GET") return;

  // Navigation requests: try network first, fall back to cache, then offline.
  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req)
        .then((res) => {
          cachePut(req, res.clone());
          return res;
        })
        .catch(() =>
          caches.match(req).then((hit) => hit || caches.match("/offline/")),
        ),
    );
    return;
  }

  // Same-origin + CDN GETs: stale-while-revalidate.
  event.respondWith(
    caches.match(req).then((cached) => {
      const networkFetch = fetch(req)
        .then((res) => {
          cachePut(req, res.clone());
          return res;
        })
        .catch(() => cached);
      return cached || networkFetch;
    }),
  );
});

function cachePut(req, res) {
  if (!res || res.status !== 200 || res.type === "opaque") return;
  caches.open(CACHE_VERSION).then((c) => c.put(req, res));
}

// ---------- Offline entry queue (IndexedDB) ----------
const DB_NAME = "tally-outbox";
const STORE = "pending-entries";

function openDB() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = () =>
      req.result.createObjectStore(STORE, { keyPath: "id", autoIncrement: true });
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function enqueue(url, headers) {
  const db = await openDB();
  await new Promise((res, rej) => {
    const tx = db.transaction(STORE, "readwrite");
    tx.objectStore(STORE).add({ url, headers, queued_at: Date.now() });
    tx.oncomplete = res;
    tx.onerror = () => rej(tx.error);
  });
}

async function flush() {
  const db = await openDB();
  const items = await new Promise((res, rej) => {
    const tx = db.transaction(STORE, "readonly");
    const req = tx.objectStore(STORE).getAll();
    req.onsuccess = () => res(req.result);
    req.onerror = () => rej(req.error);
  });

  for (const item of items) {
    try {
      const res = await fetch(item.url, { method: "POST", headers: item.headers });
      if (res.ok) {
        await new Promise((r, j) => {
          const tx = db.transaction(STORE, "readwrite");
          tx.objectStore(STORE).delete(item.id);
          tx.oncomplete = r;
          tx.onerror = () => j(tx.error);
        });
      }
    } catch (err) {
      // Still offline. Stop and wait for the next sync event.
      return;
    }
  }
}

async function queueOrPost(req) {
  try {
    return await fetch(req);
  } catch (err) {
    const headers = {};
    for (const [k, v] of req.headers.entries()) headers[k] = v;
    await enqueue(req.url, headers);

    // On supporting platforms, ask for a sync event when we're back online.
    if ("sync" in self.registration) {
      try { await self.registration.sync.register("flush-entries"); } catch {}
    }

    // Return an opaque "queued" response so HTMX can swap something.
    return new Response(
      "<div class='habit-row' style='opacity:.6'>Queued — will log when online.</div>",
      { headers: { "Content-Type": "text/html; charset=utf-8" }, status: 202 },
    );
  }
}

self.addEventListener("sync", (event) => {
  if (event.tag === "flush-entries") event.waitUntil(flush());
});

// iOS fallback: no Background Sync. Flush when the window tells us it's online.
self.addEventListener("message", (event) => {
  if (event.data === "flush-entries") event.waitUntil(flush());
});

// ---------- Push: show the server's reminder / milestone notification ----------
self.addEventListener("push", (event) => {
  let payload = {};
  try { payload = event.data ? event.data.json() : {}; } catch (_) {}
  const title = payload.title || "Tally";
  const options = {
    body: payload.body || "",
    icon: "{% static 'icons/icon-192.png' %}",
    badge: "{% static 'icons/tally-icon.svg' %}",
    data: { url: payload.url || "/today/" },
    tag: payload.tag || "tally-reminder",
  };
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = event.notification.data && event.notification.data.url || "/today/";
  event.waitUntil(
    clients.matchAll({ type: "window", includeUncontrolled: true }).then((wins) => {
      for (const w of wins) {
        if (w.url.endsWith(target) && "focus" in w) return w.focus();
      }
      return clients.openWindow(target);
    }),
  );
});
