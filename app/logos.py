"""Logos des actions et cryptos via logo.dev.

Les images sont récupérées côté serveur (la clé secrète ne quitte jamais le serveur et la CSP reste `img-src 'self'`),
mises en cache sur disque, puis servies par /logo/<symbole>. Sans logo disponible : pastille de lettres (SVG).
"""
import hashlib
import logging
import re
import threading
import time
from html import escape
from pathlib import Path

from flask import Blueprint, Response, abort, current_app, send_file
from markupsafe import Markup

from .db import get_db

log = logging.getLogger("finsim.logos")
bp = Blueprint("logos", __name__)
RETRY_AFTER = 7 * 86400          # nouvelle tentative quand aucun logo n'a été trouvé
MAX_BYTES = 300_000
_locks, _guard = {}, threading.Lock()


def _dir():
    d = Path(current_app.config["LOGO_DIR"])
    d.mkdir(parents=True, exist_ok=True)
    return d


def _key(symbol):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", symbol)


def _get(url, cfg, **kw):
    import requests
    return requests.get(url, timeout=5, verify=not cfg["LOCALMODE"], **kw)


def _png(r):
    return r.status_code == 200 and r.headers.get("content-type", "").startswith("image/") and 0 < len(r.content) <= MAX_BYTES


def fetch_logo(asset, cfg):
    """Retourne les octets PNG du logo, ou None. Ordre : ticker/crypto logo.dev, puis recherche du domaine par nom."""
    pk, sk = cfg.get("LOGO_DEV_PK"), cfg.get("LOGO_DEV_SK")
    if not pk:
        return None
    params = {"token": pk, "size": 64, "format": "png", "fallback": "404"}
    try:
        if asset["kind"] == "crypto":
            path = "crypto/" + asset["symbol"].split("-")[0].lower()
        else:
            path = "ticker/" + asset["symbol"]
        r = _get("https://img.logo.dev/" + path, cfg, params=params)
        if _png(r):
            return r.content
        if sk:   # repli : domaine trouvé par le nom de la société
            s = _get("https://api.logo.dev/search", cfg, params={"q": asset["name"]}, headers={"Authorization": "Bearer " + sk})
            if s.status_code == 200 and s.json():
                dom = s.json()[0].get("domain", "")
                if re.fullmatch(r"[A-Za-z0-9.-]{3,100}", dom):
                    r = _get("https://img.logo.dev/" + dom, cfg, params=params)
                    if _png(r):
                        return r.content
    except Exception as e:  # noqa: BLE001 - réseau indisponible : on affichera la pastille
        log.warning("logo %s: %s", asset["symbol"], e)
    return None


def placeholder(symbol, name=""):
    h = int(hashlib.md5(symbol.encode()).hexdigest()[:6], 16) % 360
    txt = re.sub(r"[^A-Za-z0-9]", "", symbol.split("-")[0].split(".")[0])[:2].upper() or "?"
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" fill="hsl({h},55%,42%)"/>'
           f'<text x="32" y="41" font-family="Arial,sans-serif" font-size="26" font-weight="700" fill="#fff" text-anchor="middle">{escape(txt)}</text></svg>')
    return Response(svg, mimetype="image/svg+xml", headers={"Cache-Control": "public, max-age=3600"})


@bp.get("/logo/<path:symbol>")   # public : les profils publics sont visibles sans compte ; seuls les actifs connus sont servis
def logo(symbol):
    a = get_db().execute("SELECT symbol,name,kind FROM assets WHERE symbol=?", (symbol,)).fetchone()
    if not a:
        abort(404)   # uniquement les actifs connus : la route ne peut pas servir de proxy ouvert
    d, k = _dir(), _key(a["symbol"])
    f, none = d / f"{k}.png", d / f"{k}.none"
    if f.exists():
        return send_file(f, mimetype="image/png", max_age=7 * 86400)
    if none.exists() and time.time() - none.stat().st_mtime < RETRY_AFTER:
        return placeholder(a["symbol"], a["name"])
    with _guard:
        lock = _locks.setdefault(k, threading.Lock())
    with lock:   # un seul téléchargement simultané par actif
        if f.exists():
            return send_file(f, mimetype="image/png", max_age=7 * 86400)
        data = fetch_logo(a, current_app.config)
        if data:
            f.write_bytes(data)
            none.unlink(missing_ok=True)
            return send_file(f, mimetype="image/png", max_age=7 * 86400)
        if current_app.config.get("LOGO_DEV_PK"):
            none.touch()
    return placeholder(a["symbol"], a["name"])


def logo_tag(symbol, size=22):
    from flask import url_for
    return Markup('<img class="logo" src="{}" alt="" width="{}" height="{}" loading="lazy">').format(
        url_for("logos.logo", symbol=symbol), size, size)
