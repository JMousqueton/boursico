"""Notifications push web (Web Push / VAPID) : service worker, abonnements par appareil, envoi depuis game.notify().

Les clés VAPID sont générées au premier usage dans instance/vapid_private.pem (ou VAPID_PRIVATE_KEY_FILE) ; la clé publique est
déduite et servie à /push/key. Un abonnement refusé par le service de push (404/410) est supprimé automatiquement.
"""
import base64
import json
import logging
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from flask import Blueprint, current_app, g, jsonify, request, send_from_directory

from .db import get_db
from .i18n import t
from .security import check_csrf, limit, login_required

bp = Blueprint("push", __name__)
log = logging.getLogger("finsim.push")
MAX_PER_USER = 10
_vapid = None
_lock = threading.Lock()


def _key_path():
    from .config import ROOT
    import os
    return Path(os.environ.get("VAPID_PRIVATE_KEY_FILE") or ROOT / "instance" / "vapid_private.pem")


def vapid():
    """Clé VAPID (créée au besoin). Retourne (instance Vapid, clé publique base64url)."""
    global _vapid
    with _lock:
        if _vapid is None:
            from cryptography.hazmat.primitives import serialization
            from py_vapid import Vapid
            p = _key_path()
            if p.exists():
                v = Vapid.from_file(str(p))
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                v = Vapid()
                v.generate_keys()
                v.save_key(str(p))
                p.chmod(0o600)
            pub = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
            _vapid = (v, base64.urlsafe_b64encode(pub).rstrip(b"=").decode())
        return _vapid


def _subject():
    from email.utils import parseaddr
    addr = parseaddr(current_app.config["MAIL_FROM"])[1]
    return "mailto:" + (addr or "no-reply@localhost")


def _valid_endpoint(e):
    u = urlparse(e or "")
    return u.scheme == "https" and bool(u.hostname) and len(e) < 1000


def apns_enabled():
    """Push Apple actif seulement si le compte Apple Developer est configuré dans .env (sinon : jamais d'appel vers Apple)."""
    return bool(current_app.config.get("APNS_ENABLED"))


# ------------------------------------------------------------------ envoi Apple (APNs, HTTP/2 + jeton JWT ES256)
APNS_HOSTS = {"production": "api.push.apple.com", "sandbox": "api.sandbox.push.apple.com"}
_apns_jwt = (0, "")  # (créé à, jeton) : Apple veut un jeton renouvelé toutes les 20 à 60 min
_apns_lock = threading.Lock()


def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def apns_token(cfg, now=None):
    """Jeton d'authentification APNs (ES256, clé .p8), réutilisé 50 minutes."""
    global _apns_jwt
    now = int(now or time.time())
    with _apns_lock:
        if _apns_jwt[1] and now - _apns_jwt[0] < 3000:
            return _apns_jwt[1]
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
        key = serialization.load_pem_private_key(Path(cfg["key_file"]).read_bytes(), password=None)
        head = _b64(json.dumps({"alg": "ES256", "kid": cfg["key_id"]}, separators=(",", ":")).encode())
        claims = _b64(json.dumps({"iss": cfg["team_id"], "iat": now}, separators=(",", ":")).encode())
        r, s_ = decode_dss_signature(key.sign(f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256())))
        tok = f"{head}.{claims}.{_b64(r.to_bytes(32, 'big') + s_.to_bytes(32, 'big'))}"
        _apns_jwt = (now, tok)
        return tok


def _send_apns(devs, payload, cfg, db_path):
    """Envoie aux appareils iOS. Supprime les jetons que Apple déclare invalides (410, ou 400 BadDeviceToken / 403 non)."""
    import httpx
    dead = []
    try:
        tok = apns_token(cfg)
    except Exception:  # noqa: BLE001 - clé illisible : on journalise, le jeu continue
        log.exception("apns jwt")
        return
    headers = {"authorization": f"bearer {tok}", "apns-topic": cfg["bundle_id"], "apns-push-type": "alert",
               "apns-priority": "10", "apns-expiration": str(int(time.time()) + 3600)}
    clients = {}
    try:
        for d in devs:
            host = cfg.get("host") or APNS_HOSTS.get(d["env"], APNS_HOSTS["production"])
            c = clients.get(host)
            if c is None:
                c = clients[host] = httpx.Client(base_url=f"https://{host}", http2=True, timeout=10)
            body = {"aps": {"alert": {"title": payload["title"], "body": payload["bodies"].get(d["lang"]) or payload["bodies"]["fr"]},
                            "sound": "default", "thread-id": "boursico"}, "url": payload["url"]}
            try:
                r = c.post(f"/3/device/{d['token']}", headers=headers, json=body)
            except Exception:  # noqa: BLE001
                log.exception("apns")
                continue
            if r.status_code == 200:
                continue
            reason = ""
            try:
                reason = r.json().get("reason", "")
            except ValueError:
                pass
            if r.status_code == 410 or reason in ("BadDeviceToken", "Unregistered", "DeviceTokenNotForTopic"):
                dead.append(d["token"])
            else:
                log.warning("apns échoué (%s) : %s", r.status_code, reason)
    finally:
        for c in clients.values():
            c.close()
    if dead:
        import sqlite3
        try:
            c = sqlite3.connect(db_path, timeout=10)
            c.executemany("DELETE FROM apns_devices WHERE token=?", [(d,) for d in dead])
            c.commit(); c.close()
        except sqlite3.Error:
            log.exception("nettoyage apns")


def _apns_cfg():
    c = current_app.config
    return {"key_id": c["APNS_KEY_ID"], "team_id": c["APNS_TEAM_ID"], "key_file": c["APNS_KEY_FILE"],
            "bundle_id": c["APNS_BUNDLE_ID"], "host": c.get("APNS_HOST") or ""}


# ------------------------------------------------------------------ envoi
def _send(subs, payload, subject, key, db_path, devs=(), apns=None):
    """Thread d'envoi : n'utilise ni requête ni contexte Flask. Supprime les abonnements expirés."""
    from pywebpush import WebPushException, webpush
    if devs and apns:
        _send_apns(devs, payload, apns, db_path)
    dead = []
    for s in subs:
        body = json.dumps({"title": payload["title"], "url": payload["url"], "tag": payload["tag"],
                           "body": payload["bodies"].get(s["lang"]) or payload["bodies"]["fr"]})
        try:
            webpush(subscription_info={"endpoint": s["endpoint"], "keys": {"p256dh": s["p256dh"], "auth": s["auth"]}},
                    data=body, vapid_private_key=key, vapid_claims={"sub": subject}, ttl=3600, timeout=10)
        except WebPushException as e:
            code = getattr(e.response, "status_code", None)
            if code in (404, 410):
                dead.append(s["endpoint"])
            else:
                log.warning("push échoué (%s) : %s", code, e)
        except Exception:  # noqa: BLE001 - un push ne doit jamais bloquer le jeu
            log.exception("push")
    if dead:
        import sqlite3
        try:
            c = sqlite3.connect(db_path, timeout=10)
            c.executemany("DELETE FROM push_subscriptions WHERE endpoint=?", [(d,) for d in dead])
            c.commit(); c.close()
        except sqlite3.Error:
            log.exception("nettoyage push")


def notify_user(db, user_id, texts, url=None, wait=False):
    """Envoie une notification push à tous les appareils du joueur. texts = {"fr": ..., "en": ...}. Retourne le nombre d'appareils."""
    subs = [dict(r) for r in db.execute("SELECT endpoint,p256dh,auth,lang FROM push_subscriptions WHERE user_id=?", (user_id,))]
    # Apple : jamais d'appel vers Apple si le compte Developer n'est pas configuré dans .env
    devs = [dict(r) for r in db.execute("SELECT token,env,lang FROM apns_devices WHERE user_id=?", (user_id,))] if apns_enabled() else []
    if not subs and not devs:
        return 0
    key = vapid()[0] if subs else None
    payload = {"title": "Boursico", "url": url or "/notifications", "bodies": texts, "tag": f"bsc-{int(time.time() // 5)}"}
    args = (subs, payload, _subject(), key, current_app.config["DATABASE"], devs, _apns_cfg() if devs else None)
    if wait:
        _send(*args)
    else:
        threading.Thread(target=_send, args=args, daemon=True).start()
    return len(subs) + len(devs)


# ------------------------------------------------------------------ routes
@bp.get("/sw.js")
def service_worker():
    resp = send_from_directory(current_app.static_folder + "/js", "sw.js", mimetype="text/javascript")
    resp.headers["Service-Worker-Allowed"] = "/"
    return resp


@bp.get("/push/key")
@login_required
def public_key():
    return jsonify(key=vapid()[1])


@bp.post("/push/subscribe")
@login_required
@limit("push_sub", 20, 600)
def subscribe():
    check_csrf()
    d = request.get_json(silent=True) or {}
    keys = d.get("keys") or {}
    if not (_valid_endpoint(d.get("endpoint")) and keys.get("p256dh") and keys.get("auth")
            and len(keys["p256dh"]) < 200 and len(keys["auth"]) < 100):
        return jsonify(error=t("Abonnement invalide.")), 400
    db = get_db()
    n = db.execute("SELECT COUNT(*) FROM push_subscriptions WHERE user_id=? AND endpoint<>?", (g.user["id"], d["endpoint"])).fetchone()[0]
    if n >= MAX_PER_USER:
        return jsonify(error=t("Trop d'appareils abonnés.")), 400
    # l'endpoint est unique : un appareil qui change de compte est réattribué
    db.execute("INSERT INTO push_subscriptions(user_id,endpoint,p256dh,auth,lang,created_at) VALUES (?,?,?,?,?,?) "
               "ON CONFLICT(endpoint) DO UPDATE SET user_id=excluded.user_id, p256dh=excluded.p256dh, auth=excluded.auth, lang=excluded.lang",
               (g.user["id"], d["endpoint"], keys["p256dh"], keys["auth"], g.lang, int(time.time())))
    return jsonify(ok=True)


@bp.post("/push/unsubscribe")
@login_required
def unsubscribe():
    check_csrf()
    d = request.get_json(silent=True) or {}
    get_db().execute("DELETE FROM push_subscriptions WHERE user_id=? AND endpoint=?", (g.user["id"], d.get("endpoint") or ""))
    return jsonify(ok=True)


@bp.post("/push/test")
@login_required
@limit("push_test", 5, 300)
def test():
    check_csrf()
    n = notify_user(get_db(), g.user["id"], {"fr": "Les notifications push fonctionnent sur cet appareil.",
                                             "en": "Push notifications work on this device."}, "/profile")
    return jsonify(sent=n)
