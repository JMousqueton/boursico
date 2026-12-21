(function () {
  'use strict';
  if (!window.PublicKeyCredential) return;
  const b64 = {
    dec: s => { s = s.replace(/-/g, '+').replace(/_/g, '/'); s += '='.repeat((4 - s.length % 4) % 4); return Uint8Array.from(atob(s), c => c.charCodeAt(0)).buffer; },
    enc: buf => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, ''),
  };
  const post = async (url, body) => {
    const r = await fetch(url, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': SF.csrf() }, body: JSON.stringify(body || {}) });
    const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(j.error || SF.T('Erreur')); return j;
  };
  const err = m => { const e = document.getElementById('pk-error'); if (e) { e.textContent = m; e.hidden = false; } };

  const add = document.getElementById('pk-add');
  if (add) {
    add.hidden = false;
    add.addEventListener('click', async () => {
      try {
        const o = await post('/passkeys/register/options');
        o.challenge = b64.dec(o.challenge); o.user.id = b64.dec(o.user.id);
        (o.excludeCredentials || []).forEach(c => c.id = b64.dec(c.id));
        const c = await navigator.credentials.create({ publicKey: o });
        await post('/passkeys/register/verify', { name: document.getElementById('pk-name').value, credential: {
          id: c.id, rawId: b64.enc(c.rawId), type: c.type, authenticatorAttachment: c.authenticatorAttachment, clientExtensionResults: c.getClientExtensionResults(),
          response: { clientDataJSON: b64.enc(c.response.clientDataJSON), attestationObject: b64.enc(c.response.attestationObject), transports: c.response.getTransports ? c.response.getTransports() : [] } } });
        location.reload();
      } catch (e) { err(e.name === 'NotAllowedError' ? SF.T('Opération annulée.') : `${e.name}: ${e.message}`); }
    });
  }

  const login = document.getElementById('pk-login');
  if (login) {
    login.hidden = false;
    login.addEventListener('click', async () => {
      try {
        const o = await post('/passkeys/login/options');
        o.challenge = b64.dec(o.challenge);
        const c = await navigator.credentials.get({ publicKey: o });
        const j = await post('/passkeys/login/verify', { next: login.dataset.next, credential: {
          id: c.id, rawId: b64.enc(c.rawId), type: c.type, authenticatorAttachment: c.authenticatorAttachment, clientExtensionResults: c.getClientExtensionResults(),
          response: { clientDataJSON: b64.enc(c.response.clientDataJSON), authenticatorData: b64.enc(c.response.authenticatorData), signature: b64.enc(c.response.signature),
            userHandle: c.response.userHandle ? b64.enc(c.response.userHandle) : null } } });
        location.href = j.redirect;
      } catch (e) { err(e.name === 'NotAllowedError' ? SF.T('Opération annulée.') : `${e.name}: ${e.message}`); }
    });
  }
})();
