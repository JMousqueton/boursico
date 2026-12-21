(function () {
  'use strict';
  const input = document.getElementById('q'), box = document.getElementById('results');
  if (!input) return;
  const rows = [...document.querySelectorAll('#market-table tbody tr')];
  let timer, seq = 0, items = [], sel = -1, loading = false, enterPending = false;
  input.form && input.form.addEventListener('submit', e => e.preventDefault()); // la recherche est dynamique, pas de rechargement

  const close = () => { box.hidden = true; sel = -1; };
  const go = async it => {
    if (it.url) { location.href = it.url; return; }
    try {
      const r = await fetch('/api/asset/add', { method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': SF.csrf() }, body: JSON.stringify({ symbol: it.symbol }) });
      const j = await r.json();
      if (!r.ok) throw new Error(j.error || SF.T('Ajout impossible'));
      location.href = j.url;
    } catch (e) { alert(e.message); }
  };
  const pick = () => {
    if (!items.length) return;
    const q = input.value.trim().toUpperCase();
    go(items[sel] || items.find(i => i.symbol === q) || items[0]);
  };
  const render = () => {
    if (loading) { const li = document.createElement('li'); li.textContent = SF.T('Recherche…'); box.replaceChildren(li); box.hidden = false; return; }
    if (!items.length) { const li = document.createElement('li'); li.textContent = SF.T('Aucun résultat.'); box.replaceChildren(li); box.hidden = false; return; }
    box.replaceChildren(...items.map((it, i) => {
      const li = document.createElement('li');
      if (i === sel) li.className = 'sel';
      const l = document.createElement('span'), b = document.createElement('b'), n = document.createElement('small');
      b.textContent = it.symbol; n.textContent = ' ' + it.name + ' · ' + it.market_label; l.append(b, n);
      li.append(l);
      if (!it.known) { const s = document.createElement('span'); s.className = 'new'; s.textContent = '+ ' + SF.T('Ajouter et trader'); li.append(s); }
      li.addEventListener('mousedown', e => { e.preventDefault(); go(it); });
      return li;
    }));
    box.hidden = false;
  };
  const filterTable = q => { const s = q.toLowerCase(); rows.forEach(r => r.hidden = !!s && !r.textContent.toLowerCase().includes(s)); };

  input.addEventListener('input', () => {
    const q = input.value.trim(); filterTable(q); clearTimeout(timer);
    if (!q) { ++seq; loading = false; return close(); }
    loading = true; render();
    timer = setTimeout(async () => {
      const my = ++seq;
      try {
        const r = await fetch('/api/search?q=' + encodeURIComponent(q), { credentials: 'same-origin' });
        if (!r.ok || my !== seq) return;
        items = (await r.json()).results; sel = -1; loading = false; render();
        if (enterPending) { enterPending = false; pick(); }
      } catch (_) { loading = false; }
    }, 250);
  });
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); if (loading || timer) { if (loading) { enterPending = true; return; } } pick(); return; }
    if (box.hidden || !items.length) return;
    if (e.key === 'ArrowDown') { sel = (sel + 1) % items.length; render(); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { sel = (sel - 1 + items.length) % items.length; render(); e.preventDefault(); }
    else if (e.key === 'Escape') close();
  });
  input.addEventListener('blur', () => setTimeout(close, 150));
  if (input.value) filterTable(input.value.trim());
})();

