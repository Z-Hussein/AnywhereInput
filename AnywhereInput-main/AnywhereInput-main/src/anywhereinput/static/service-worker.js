/*
 * AnywhereInput service worker - caches the app shell only.
 *
 * Never caches API responses, WebSocket traffic or token-bearing URLs:
 * the page URL can contain ?token=..., so navigations are stored under '/'.
 */
const CACHE_NAME = 'anywhereinput-shell-v1';

self.addEventListener('install', () => {
    self.skipWaiting();
});

self.addEventListener('activate', (event) => {
    event.waitUntil(
        caches
            .keys()
            .then((keys) =>
                Promise.all(
                    keys
                        .filter((key) => key !== CACHE_NAME)
                        .map((key) => caches.delete(key))
                )
            )
            .then(() => self.clients.claim())
    );
});

self.addEventListener('fetch', (event) => {
    const request = event.request;
    if (request.method !== 'GET') return;

    const url = new URL(request.url);
    if (url.origin !== self.location.origin) return;

    // Dynamic data must never be cached.
    if (
        url.pathname.startsWith('/api/') ||
        url.pathname === '/health' ||
        url.pathname === '/ws' ||
        url.pathname.startsWith('/ws/')
    ) {
        return;
    }

    // The page itself: network-first so updates are picked up, cache offline.
    if (request.mode === 'navigate') {
        event.respondWith(
            fetch(request)
                .then((response) => {
                    if (response.ok) {
                        const copy = response.clone();
                        // Store under a token-free key - request.url may have ?token=.
                        caches.open(CACHE_NAME).then((cache) => cache.put('/', copy));
                    }
                    return response;
                })
                .catch(() => caches.match('/'))
        );
        return;
    }

    // Static shell assets: stale-while-revalidate so updates roll in without
    // serving stale code forever.
    if (url.pathname.startsWith('/static/')) {
        event.respondWith(
            caches.match(request).then((cached) => {
                const network = fetch(request)
                    .then((response) => {
                        if (response.ok) {
                            const copy = response.clone();
                            caches
                                .open(CACHE_NAME)
                                .then((cache) => cache.put(request, copy));
                        }
                        return response;
                    })
                    .catch(() => cached);
                return cached || network;
            })
        );
    }
});
