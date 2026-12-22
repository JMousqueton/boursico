(function () {
  'use strict';
  const csrf = () => document.querySelector('meta[name=csrf]').content;
  window.SF = { csrf };

  // Toasts (messages flash) : disparition automatique, clic pour fermer
  document.querySelectorAll('.toast').forEach(t => {
    const close = () => { t.classList.add('out'); setTimeout(() => t.remove(), 320); };
    t.querySelector('.toast-x').addEventListener('click', close);
    setTimeout(close, t.classList.contains('error') ? 9000 : 6000);
  });

  // Menu mobile
  const b = document.getElementById('burger'), nav = document.getElementById('nav');
  if (b) b.addEventListener('click', () => b.setAttribute('aria-expanded', nav.classList.toggle('open')));

  // Confirmation des actions sensibles (CSP : pas de onclick inline)
  document.addEventListener('submit', e => {
    const m = e.target.dataset && e.target.dataset.confirm;
    if (m && !confirm(m)) e.preventDefault();
  });

  const I = JSON.parse(document.getElementById('i18n').textContent);
  const T = k => I.m[k] || k;
  window.SF.I = I; window.SF.T = T;
  const fmt = (v, d = 2) => new Intl.NumberFormat(I.locale, { minimumFractionDigits: d, maximumFractionDigits: d }).format(v);

  // Estimation de l'ordre
  const price = document.getElementById('price'), qty = document.getElementById('qty');
  if (price && qty) {
    const upd = () => {
      const q = parseFloat(qty.value.replace(',', '.')), last = parseFloat(price.dataset.last), fee = parseFloat(price.dataset.fee);
      document.getElementById('estimate').textContent = q > 0
        ? T('Estimation : {a} € + {f} € de frais').replace('{a}', fmt(q * last)).replace('{f}', fmt(q * last * fee / 100)) : T('Estimation : —');
    };
    qty.addEventListener('input', upd);
  }

  // Marché : rafraîchissement des cours toutes les 60 s
  const mt = document.getElementById('market-table');
  if (mt) setInterval(async () => {
    if (document.hidden) return;
    try {
      const r = await fetch(mt.dataset.url, { credentials: 'same-origin' });
      if (!r.ok) return;
      (await r.json()).assets.forEach(a => {
        const p = mt.querySelector(`[data-price="${CSS.escape(a.symbol)}"]`), c = mt.querySelector(`[data-change="${CSS.escape(a.symbol)}"]`);
        if (!p) return;
        const nv = fmt(a.price) + '\u00a0€';
        if (p.textContent.trim() !== nv) { p.textContent = nv; p.classList.add('flash-up'); setTimeout(() => p.classList.remove('flash-up'), 1300); }
        if (c && a.change != null) { c.textContent = (a.change >= 0 ? '+' : '') + fmt(a.change) + '\u00a0%'; c.className = 'r ' + (a.change >= 0 ? 'up' : 'down'); }
      });
    } catch (_) {}
  }, 60000);
})();

document.querySelectorAll('select[data-autosubmit]').forEach(function(s){s.addEventListener('change',function(){s.form.submit();});});

// Fenêtre « Télécharger l'app » : seulement sur iPhone/iPad (Safari ou autre navigateur), une fois tous les 14 jours si fermée.
(function () {
  const box = document.getElementById('app-popup');
  if (!box) return;
  const ua = navigator.userAgent || '';
  const ios = /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
  if (!ios) return;
  try { const t = +localStorage.getItem('appPopupClosed') || 0; if (Date.now() - t < 14 * 864e5) return; } catch (_) {}
  setTimeout(() => { box.hidden = false; }, 1200);
  const close = () => { box.hidden = true; try { localStorage.setItem('appPopupClosed', String(Date.now())); } catch (_) {} };
  document.getElementById('app-popup-close').addEventListener('click', close);
  box.querySelector('a').addEventListener('click', close);
})();
