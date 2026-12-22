// Service worker Boursico : affiche les notifications push et ouvre la bonne page au clic.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));

self.addEventListener('push', event => {
  let d = {};
  try { d = event.data ? event.data.json() : {}; } catch (e) { d = { body: event.data ? event.data.text() : '' }; }
  event.waitUntil(self.registration.showNotification(d.title || 'Boursico', {
    body: d.body || '', icon: '/static/img/icon-192.png', badge: '/static/img/badge-96.png',
    tag: d.tag || 'boursico', data: { url: d.url || '/notifications' },
  }));
});

self.addEventListener('notificationclick', event => {
  event.notification.close();
  const url = new URL((event.notification.data && event.notification.data.url) || '/notifications', self.location.origin).href;
  event.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(list => {
    for (const c of list) { if (c.url === url && 'focus' in c) return c.focus(); }
    for (const c of list) { if ('navigate' in c && 'focus' in c) return c.focus().then(() => c.navigate(url)); }
    return self.clients.openWindow(url);
  }));
});
