(function () {
  'use strict';
  const box = document.getElementById('push-box');
  if (!box) return;
  const btn = document.getElementById('push-toggle'), test = document.getElementById('push-test'), st = document.getElementById('push-status');
  const M = box.dataset;
  const say = t => { st.textContent = t; };
  const supported = 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
  const post = (url, body) => fetch(url, { method: 'POST', credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': SF.csrf() }, body: JSON.stringify(body || {}) }).then(r => r.json().then(j => ({ ok: r.ok, j })));
  const b64 = s => { const p = '='.repeat((4 - s.length % 4) % 4), r = atob((s + p).replace(/-/g, '+').replace(/_/g, '/')); return Uint8Array.from(r, c => c.charCodeAt(0)); };

  if (!supported) { btn.disabled = true; say(M.unsupported); return; }

  async function current() {
    const reg = await navigator.serviceWorker.register('/sw.js', { scope: '/' });
    await navigator.serviceWorker.ready;
    return { reg, sub: await reg.pushManager.getSubscription() };
  }
  async function refresh() {
    const { sub } = await current();
    const on = !!sub && Notification.permission === 'granted';
    btn.textContent = on ? M.off : M.on; btn.dataset.on = on ? '1' : '';
    test.hidden = !on;
    say(Notification.permission === 'denied' ? M.denied : (on ? M.enabled : ''));
  }
  btn.addEventListener('click', async () => {
    btn.disabled = true;
    try {
      const { reg, sub } = await current();
      if (btn.dataset.on) {
        if (sub) { await post('/push/unsubscribe', { endpoint: sub.endpoint }); await sub.unsubscribe(); }
      } else {
        if (await Notification.requestPermission() !== 'granted') { say(M.denied); return; }
        const k = await fetch('/push/key', { credentials: 'same-origin' }).then(r => r.json());
        const s = sub || await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64(k.key) });
        const r = await post('/push/subscribe', s.toJSON());
        if (!r.ok) { say(r.j.error || M.error); return; }
      }
      await refresh();
    } catch (e) { say(M.error); } finally { btn.disabled = false; }
  });
  test.addEventListener('click', async () => { const r = await post('/push/test'); say(r.ok && r.j.sent ? M.sent : M.error); });
  refresh().catch(() => say(M.error));
})();
