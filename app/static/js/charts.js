(function () {
  'use strict';
  if (!window.Chart) return;
  const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  Chart.defaults.color = css('--muted'); Chart.defaults.borderColor = css('--line');
  const fmtE = v => new Intl.NumberFormat(SF.I.locale, { style: 'currency', currency: 'EUR' }).format(v);
  const label = (ts, long) => new Date(ts * 1000).toLocaleString(SF.I.locale, long ? { timeZone: SF.I.tz, day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' } : { timeZone: SF.I.tz, day: '2-digit', month: '2-digit' });

  async function getJSON(url) { const r = await fetch(url, { credentials: 'same-origin' }); if (!r.ok) throw new Error(r.status); return r.json(); }

  const fmtP = v => (v >= 0 ? '+' : '') + new Intl.NumberFormat(SF.I.locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(v) + ' %';

  // Bougies : corps = ouverture→clôture (barre flottante), mèche = plus haut/plus bas (plugin)
  const wick = { id: 'wick', afterDatasetsDraw(ch) {
    const ds = ch.data.datasets[0]; if (!ds || !ds.candles) return;
    const m = ch.getDatasetMeta(0), y = ch.scales.y, c = ch.ctx;
    c.save(); c.lineWidth = 1.5;
    m.data.forEach((bar, i) => { const k = ds.candles[i]; if (!k) return;
      c.strokeStyle = ds.backgroundColor[i]; c.beginPath();
      c.moveTo(bar.x, y.getPixelForValue(k[2])); c.lineTo(bar.x, y.getPixelForValue(k[3])); c.stroke(); });
    c.restore();
  } };

  function line(canvas, range, mode) {
    const ctx = canvas.getContext('2d');
    const sel = document.querySelector(`select[data-chart="${canvas.id}"]`);
    let chart, kind = '';
    async function load() {
      const cmp = sel && sel.value ? `&compare=${encodeURIComponent(sel.value)}` : '';
      const wantCandles = !cmp && mode && mode() === 'candles';
      const d = await getJSON(`${canvas.dataset.url}${canvas.dataset.url.includes('?') ? '&' : '?'}range=${range()}${cmp}${wantCandles ? '&candles=1' : ''}`);
      const pts = d.points;
      const k = d.normalized ? 'norm' : (d.candles && wantCandles ? 'candles' : 'line');
      if (chart && kind !== k) { chart.destroy(); chart = null; }
      kind = k;
      const xAxis = { ticks: { maxTicksLimit: window.innerWidth < 520 ? 3 : 6, maxRotation: 0 }, grid: { display: false } };
      if (k === 'norm') {   // deux courbes en % depuis le début de la période, alignées sur l'horodatage
        const xy = a => a.map(p => ({ x: p[0], y: p[1] }));
        const data = { datasets: [
          { label: canvas.dataset.symbol || SF.T('Portefeuille'), data: xy(pts), borderColor: css('--accent'), tension: .3, pointRadius: 0, borderWidth: 2 },
          { label: d.compare_label, data: xy(d.compare), borderColor: css('--accent2'), tension: .3, pointRadius: 0, borderWidth: 2 }] };
        if (chart) { chart.data = data; chart.update(); return; }
        chart = new Chart(ctx, { type: 'line', data, options: { responsive: true, maintainAspectRatio: false, parsing: false, interaction: { intersect: false, mode: 'nearest', axis: 'x' },
          plugins: { legend: { position: 'bottom', labels: { boxWidth: 10 } }, tooltip: { callbacks: { title: c => label(c[0].parsed.x, true), label: c => `${c.dataset.label}: ${fmtP(c.parsed.y)}` } } },
          scales: { x: { type: 'linear', ticks: { maxTicksLimit: window.innerWidth < 520 ? 3 : 6, maxRotation: 0, callback: v => label(v, true) }, grid: { display: false } }, y: { ticks: { callback: v => fmtP(v) } } } } });
        return;
      }
      if (k === 'candles') {
        const cs = d.candles, long = d.step < 86400;
        const up = css('--up'), dn = css('--down');
        const col = cs.map(c => c[4] >= c[1] ? up : dn);
        const data = { labels: cs.map(c => label(c[0], long)), datasets: [{ data: cs.map(c => [Math.min(c[1], c[4]), Math.max(c[1], c[4]) || c[1]]), candles: cs, backgroundColor: col, borderColor: col, borderWidth: 1, barPercentage: .7, categoryPercentage: 1 }] };
        const lo = Math.min(...cs.map(c => c[3])), hi = Math.max(...cs.map(c => c[2])), pad = (hi - lo) * .08 || hi * .01;
        if (chart) { chart.data = data; chart.options.scales.y.min = lo - pad; chart.options.scales.y.max = hi + pad; chart.update(); return; }
        chart = new Chart(ctx, { type: 'bar', data, plugins: [wick], options: { responsive: true, maintainAspectRatio: false, interaction: { intersect: false, mode: 'index' },
          plugins: { legend: { display: false }, tooltip: { callbacks: { label: c => { const q = c.dataset.candles[c.dataIndex];
            return [`${SF.T('Ouverture')} ${fmtE(q[1])}`, `${SF.T('Plus haut')} ${fmtE(q[2])}`, `${SF.T('Plus bas')} ${fmtE(q[3])}`, `${SF.T('Clôture')} ${fmtE(q[4])}`]; } } } },
          scales: { x: xAxis, y: { min: lo - pad, max: hi + pad, ticks: { callback: v => fmtE(v) } } } } });
        return;
      }
      const base = d.initial ?? (pts[0] && pts[0][1]);
      const last = pts.length ? pts[pts.length - 1][1] : 0;
      const col = base != null && last < base ? css('--down') : css('--up');
      const grad = ctx.createLinearGradient(0, 0, 0, canvas.clientHeight || 260);
      grad.addColorStop(0, col + '55'); grad.addColorStop(1, col + '00');
      const data = { labels: pts.map(p => label(p[0], true)), datasets: [{ data: pts.map(p => p[1]), borderColor: col, backgroundColor: grad, fill: true, tension: .3, pointRadius: pts.length < 30 ? 3 : 0, borderWidth: 2 }] };
      if (chart) { chart.data = data; chart.update(); return; }
      chart = new Chart(ctx, { type: 'line', data, options: { responsive: true, maintainAspectRatio: false, interaction: { intersect: false, mode: 'index' },
        plugins: { legend: { display: false }, tooltip: { callbacks: { label: c => fmtE(c.parsed.y) } } },
        scales: { x: xAxis, y: { ticks: { callback: v => fmtE(v) } } } } });
    }
    if (sel) sel.addEventListener('change', () => load().catch(() => {}));
    return load;
  }

  // Graphiques de courbes (portefeuille, joueur, actif) avec sélecteur de période
  document.querySelectorAll('canvas[data-url]').forEach(cv => {
    if (['alloc', 'fees', 'palloc', 'adm-users', 'adm-orders'].includes(cv.id)) return;
    let r = '7d';
    const seg = document.querySelector(`.seg[data-chart="${cv.id}"]`);
    let m = 'line';
    const load = line(cv, () => r, () => m);
    const typ = document.querySelector(`.seg[data-type="${cv.id}"]`);
    if (typ) typ.addEventListener('click', e => {
      const b = e.target.closest('button'); if (!b) return;
      typ.querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b));
      m = b.dataset.t; load().catch(() => {});
    });
    if (seg) seg.addEventListener('click', e => {
      if (e.target.tagName !== 'BUTTON') return;
      seg.querySelectorAll('button').forEach(b => b.classList.toggle('on', b === e.target));
      r = e.target.dataset.r; load();
    });
    load().catch(() => {});
    setInterval(() => { if (!document.hidden) load().catch(() => {}); }, 60000); // rafraîchissement dynamique
  });

  // Frais : barres par jour + courbe cumulée
  const fe = document.getElementById('fees');
  if (fe) {
    let chart;
    const load = async () => {
      const d = await getJSON(fe.dataset.url);
      const empty = document.getElementById('fees-empty');
      if (empty) empty.hidden = d.labels.length > 0;
      fe.parentElement.hidden = d.labels.length === 0;
      document.getElementById('fees-total').textContent = SF.T('Total : {t} ({p} % du capital)')
        .replace('{t}', fmtE(d.total)).replace('{p}', new Intl.NumberFormat(SF.I.locale, { maximumFractionDigits: 2 }).format(d.pct_of_capital));
      const data = { labels: d.labels, datasets: [
        { type: 'line', label: SF.T('Cumul des frais'), data: d.cumulative, borderColor: css('--accent2'), backgroundColor: css('--accent2'), tension: .25, yAxisID: 'y1', pointRadius: 3 },
        { type: 'bar', label: SF.T('Frais du jour'), data: d.daily, backgroundColor: css('--accent') + 'aa', borderRadius: 6, yAxisID: 'y' }] };
      if (chart) { chart.data = data; chart.update(); return; }
      chart = new Chart(fe, { data, options: { responsive: true, maintainAspectRatio: false, interaction: { intersect: false, mode: 'index' },
        plugins: { legend: { position: 'bottom', labels: { boxWidth: 10 } }, tooltip: { callbacks: { label: c => `${c.dataset.label}: ${fmtE(c.parsed.y)}` } } },
        scales: { x: { grid: { display: false } }, y: { beginAtZero: true, ticks: { callback: v => fmtE(v) } },
                  y1: { beginAtZero: true, position: 'right', grid: { display: false }, ticks: { callback: v => fmtE(v) } } } } });
    };
    load().catch(() => {}); setInterval(() => { if (!document.hidden) load().catch(() => {}); }, 60000);
  }

  // Admin : inscriptions / joueurs actifs, puis ordres / volume / frais par jour
  const au = document.getElementById('adm-users'), ao = document.getElementById('adm-orders');
  if (au && ao) {
    const base = { responsive: true, maintainAspectRatio: false, interaction: { intersect: false, mode: 'index' },
      plugins: { legend: { position: 'bottom', labels: { boxWidth: 10 } } } };
    const short = l => l.slice(5);
    const load = async () => {
      const d = await getJSON(au.dataset.url), labels = d.labels.map(short);
      const nf = new Intl.NumberFormat(SF.I.locale, { maximumFractionDigits: 0 });
      const u = { labels, datasets: [
        { type: 'line', label: SF.T('Joueurs'), data: d.players, borderColor: css('--accent2'), backgroundColor: css('--accent2'), tension: .25, yAxisID: 'y1', pointRadius: 2 },
        { type: 'bar', label: SF.T('Inscriptions'), data: d.signups, backgroundColor: css('--accent') + 'aa', borderRadius: 4, yAxisID: 'y' },
        { type: 'bar', label: SF.T('Joueurs actifs'), data: d.active, backgroundColor: css('--up') + 'aa', borderRadius: 4, yAxisID: 'y' }] };
      const o = { labels, datasets: [
        { type: 'line', label: SF.T('Volume'), data: d.volume, borderColor: css('--accent2'), backgroundColor: css('--accent2'), tension: .25, yAxisID: 'y1', pointRadius: 2 },
        { type: 'bar', label: SF.T('Ordres'), data: d.orders, backgroundColor: css('--accent') + 'aa', borderRadius: 4, yAxisID: 'y' },
        { type: 'bar', label: SF.T('Frais'), data: d.fees, backgroundColor: css('--gold') + 'aa', borderRadius: 4, yAxisID: 'y2' }] };
      const ax = (extra) => ({ x: { grid: { display: false }, ticks: { maxTicksLimit: window.innerWidth < 520 ? 4 : 8, maxRotation: 0 } }, y: { beginAtZero: true, ticks: { precision: 0 } },
        y1: { beginAtZero: true, position: 'right', grid: { display: false }, ticks: extra } });
      if (au._c) { au._c.data = u; au._c.update(); ao._c.data = o; ao._c.update(); return; }
      au._c = new Chart(au, { data: u, options: { ...base, scales: ax({ precision: 0 }) } });
      ao._c = new Chart(ao, { data: o, options: { ...base, scales: { ...ax({ callback: v => fmtE(v) }), y2: { display: false, beginAtZero: true } } } });
    };
    load().catch(() => {}); setInterval(() => { if (!document.hidden) load().catch(() => {}); }, 120000);
  }

  // Dashboard sans graphique : rafraîchit seulement les cartes de chiffres
  const st = document.getElementById('stats');
  if (st && st.dataset.url && !document.getElementById('alloc')) {
    const refresh = async () => {
      const d = await getJSON(st.dataset.url);
      const set = (id, t) => { const e = document.getElementById(id); if (e) e.textContent = t; };
      set('st-total', fmtE(d.total)); set('st-cash', fmtE(d.available ?? d.cash)); set('st-reserved', d.reserved > 0.005 ? SF.I.m['dont {r} réservés pour des achats programmés'].replace('{r}', fmtE(d.reserved)) : '');
      const p = document.getElementById('st-pnl');
      if (p) { p.textContent = `${fmtE(d.pnl)} (${d.pnl_pct >= 0 ? '+' : ''}${new Intl.NumberFormat(SF.I.locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(d.pnl_pct)} %)`; p.className = d.pnl >= 0 ? 'up' : 'down'; }
    };
    setInterval(() => { if (!document.hidden) refresh().catch(() => {}); }, 60000);
  }

  // Répartition + cartes de stats (dashboard)
  const al = document.getElementById('alloc');
  if (al) {
    const palette = ['#6366f1', '#22d3ee', '#34d399', '#fbbf24', '#f472b6', '#fb923c', '#a78bfa', '#60a5fa', '#4ade80', '#f87171'];
    let chart, mode = 'asset', last;
    const seg = document.getElementById('alloc-mode');
    if (seg) seg.addEventListener('click', e => {
      const b = e.target.closest('button[data-m]'); if (!b) return;
      mode = b.dataset.m; seg.querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b));
      if (last) draw(last);
    });
    const draw = d => {
      const items = (mode === 'market' ? d.by_market : d.allocation).filter(a => a.value > 0.005);
      const data = { labels: items.map(a => a.label), datasets: [{ data: items.map(a => a.value), backgroundColor: items.map((_, i) => palette[i % palette.length]), borderColor: css('--panel'), borderWidth: 2 }] };
      if (chart) { chart.data = data; chart.update(); } else
        chart = new Chart(al, { type: 'doughnut', data, options: { responsive: true, maintainAspectRatio: false, cutout: '62%',
          plugins: { legend: { position: 'bottom', labels: { boxWidth: 10 } }, tooltip: { callbacks: { label: c => `${c.label}: ${fmtE(c.parsed)}` } } } } });
    };
    const load = async () => {
      const d = await getJSON(al.dataset.url);
      last = d; draw(d);
      const set = (id, t) => { const e = document.getElementById(id); if (e) e.textContent = t; };
      set('st-total', fmtE(d.total)); set('st-cash', fmtE(d.available ?? d.cash)); set('st-reserved', d.reserved > 0.005 ? SF.I.m['dont {r} réservés pour des achats programmés'].replace('{r}', fmtE(d.reserved)) : '');
      const p = document.getElementById('st-pnl');
      if (p) { p.textContent = `${fmtE(d.pnl)} (${d.pnl_pct >= 0 ? '+' : ''}${new Intl.NumberFormat(SF.I.locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(d.pnl_pct)} %)`; p.className = d.pnl >= 0 ? 'up' : 'down'; }
    };
    load().catch(() => {}); setInterval(() => { if (!document.hidden) load().catch(() => {}); }, 60000);
  }

  // Répartition d'un profil public (données dans l'attribut, déjà filtrées côté serveur)
  const pa = document.getElementById('palloc');
  if (pa) {
    const palette = ['#6366f1', '#22d3ee', '#34d399', '#fbbf24', '#f472b6', '#fb923c', '#a78bfa', '#60a5fa'];
    const items = JSON.parse(pa.dataset.alloc || '[]').filter(a => a.value > 0.005);
    new Chart(pa, { type: 'doughnut', data: { labels: items.map(a => a.label), datasets: [{ data: items.map(a => a.value), backgroundColor: items.map((_, i) => palette[i % palette.length]), borderColor: css('--panel'), borderWidth: 2 }] },
      options: { responsive: true, maintainAspectRatio: false, cutout: '62%', plugins: { legend: { position: 'bottom', labels: { boxWidth: 10 } }, tooltip: { callbacks: { label: c => `${c.label}: ${fmtE(c.parsed)}` } } } } });
  }
})();
