// Takes the service worker away from every browser that has one: see docs/how-to/release.md.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => event.waitUntil(self.registration.unregister()));
