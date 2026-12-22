"""API JSON v1 pour l'application iOS (et tout autre client).

Authentification : en-tête `Authorization: Bearer <jeton>`. Le jeton s'obtient avec le même code à 8 chiffres reçu par email que
sur le site (POST /api/v1/auth/code puis /auth/verify). Les cookies de session ne sont JAMAIS acceptés ici, donc pas de CSRF possible ;
la base ne garde que l'empreinte SHA-256 des jetons. Les messages d'erreur sont traduits selon `Accept-Language`.
"""
import hashlib
import json
import re
import secrets
import time
from functools import wraps

from flask import Blueprint, current_app, g, jsonify, request

from . import auth as web_auth, features, game, hours
from .db import audit, get_db, get_setting
from .i18n import t
from .security import client_ip, is_admin_email, limit
from .tz import valid_zones

bp = Blueprint("api_v1", __name__, url_prefix="/api/v1")
TOKEN_TTL = 90 * 86400          # expiration glissante : repoussée à chaque usage
TOKEN_PREFIX = "bsc_"
MARKETS = ("FR", "US", "DE", "UK", "CRYPTO")


# ------------------------------------------------------------------ helpers
def err(msg, status=400, **extra):
    return jsonify(error=msg, **extra), status


def body():
    return request.get_json(silent=True) or {}


def _thash(token):
    return hashlib.sha256(token.encode()).hexdigest()


@bp.before_request
def authenticate():
    """Seul le jeton Bearer authentifie : tout cookie de session est ignoré (et aucun n'est émis)."""
    from flask import session
    session.modified = False
    g.user, g.is_admin = None, False
    h = request.headers.get("Authorization", "")
    if h.startswith("Bearer " + TOKEN_PREFIX):
        db, now = get_db(), int(time.time())
        row = db.execute("SELECT id AS tid, user_id, expires_at FROM api_tokens WHERE token_hash=?", (_thash(h[7:].strip()),)).fetchone()
        if row and row["expires_at"] > now:
            u = db.execute("SELECT * FROM users WHERE id=? AND is_active=1", (row["user_id"],)).fetchone()
            if u:
                g.user, g.token_id = u, row["tid"]
                g.is_admin = is_admin_email(u["email"])
                db.execute("UPDATE api_tokens SET last_used=?, expires_at=? WHERE id=?", (now, now + TOKEN_TTL, row["tid"]))


@bp.after_request
def api_headers(resp):
    resp.headers["Cache-Control"] = "no-store"
    return resp


def auth_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if g.user is None:
            return err(t("Non authentifié"), 401)
        return f(*a, **kw)
    return wrapper


def user_json(u):
    return {"id": u["id"], "email": u["email"], "handle": u["handle"], "anonymous_name": f"User#{u['handle']}", "display_name": u["display_name"],
            "is_public": bool(u["is_public"]), "timezone": u["timezone"], "notify_email": bool(u["notify_email"]),
            "cash": u["cash"], "initial_cash": u["initial_cash"], "is_admin": is_admin_email(u["email"])}


def asset_json(a, db=None, now=None):
    now = now or time.time()
    stock = a["kind"] == "stock"
    return {"id": a["id"], "symbol": a["symbol"], "name": a["name"], "market": a["market"], "kind": a["kind"],
            "currency": a["currency"], "price": a["last_price_eur"], "updated": a["last_update"],
            "open": hours.is_open(a["market"], now) if stock and a["market"] in hours.SESSIONS else None,
            "stale": game.is_stale(db, a, now) if db is not None else None,
            "logo": f"/logo/{a['symbol']}"}


def _tz():
    return current_app.config["TIMEZONE"]


# ------------------------------------------------------------------ authentification
@bp.get("/health")
def health():
    from . import push
    return jsonify(ok=True, time=int(time.time()), api=1, push={"web": True, "apns": push.apns_enabled()})


@bp.post("/auth/code")
@limit("api_code", 20, 600)
def auth_code():
    """Envoie un code à 8 chiffres. Réponse identique que le compte existe ou non ; request_id n'appartient qu'à ce client."""
    email = (body().get("email") or "").strip().lower()
    if not web_auth.EMAIL_RE.match(email):
        return err(t("Adresse email invalide."), 400)
    from .security import rate_limited
    rid = secrets.token_urlsafe(32)
    if not rate_limited(f"mail:{email}", 3, 900):
        web_auth._send_code(email, rid)
    return jsonify(request_id=rid, digits=web_auth.CODE_DIGITS, expires_in=web_auth.CODE_TTL)


@bp.post("/auth/verify")
@limit("api_verify", 40, 600)
def auth_verify():
    data, db, now = body(), get_db(), int(time.time())
    code = re.sub(r"[^0-9]", "", str(data.get("code") or ""))
    rid = str(data.get("request_id") or "")
    email = web_auth._consume_code(db, rid, code, now) if rid and len(code) == web_auth.CODE_DIGITS else None
    if email is None:
        return err(t("Code invalide ou expiré. Vérifiez-le ou demandez-en un nouveau."), 401)
    user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if user is None:
        user = game.create_user(db, email)
        audit(db, "user.created", user["id"], client_ip())
    if not user["is_active"]:
        return err(t("Compte désactivé."), 403)
    return _login_response(db, user, data.get("device_name"), now, "login.api")


def _login_response(db, user, device_name, now, action):
    token = TOKEN_PREFIX + secrets.token_urlsafe(40)
    db.execute("INSERT INTO api_tokens(token_hash,user_id,name,created_at,expires_at) VALUES (?,?,?,?,?)",
               (_thash(token), user["id"], str(device_name or "iOS")[:60], now, now + TOKEN_TTL))
    db.execute("UPDATE users SET last_login=? WHERE id=?", (now, user["id"]))
    audit(db, action, user["id"], client_ip())
    return jsonify(token=token, expires_in=TOKEN_TTL, user=user_json(user))


# ------------------------------------------------------------------ passkeys (WebAuthn natif iOS)
# Même clé et même RP ID que le site (boursico.app) : l'app s'y associe via /.well-known/apple-app-site-association
# et l'entitlement « webcredentials:boursico.app ». Les défis sont stockés côté serveur (pas de cookie de session).
CHALLENGE_TTL = 300


def _store_challenge(db, kind, challenge, user_id=None):
    now = int(time.time())
    db.execute("DELETE FROM api_challenges WHERE expires_at<?", (now,))
    rid = secrets.token_urlsafe(24)
    db.execute("INSERT INTO api_challenges(id_hash,kind,user_id,challenge,expires_at) VALUES (?,?,?,?,?)",
               (_thash(rid), kind, user_id, challenge, now + CHALLENGE_TTL))
    return rid


def _take_challenge(db, rid, kind, user_id=None):
    """Retourne le défi (bytes) et le détruit : usage unique."""
    from webauthn.helpers import base64url_to_bytes
    row = db.execute("SELECT * FROM api_challenges WHERE id_hash=?", (_thash(str(rid or "")),)).fetchone()
    if not row:
        return None
    db.execute("DELETE FROM api_challenges WHERE id_hash=?", (row["id_hash"],))
    if row["kind"] != kind or row["expires_at"] < time.time() or (user_id is not None and row["user_id"] != user_id):
        return None
    return base64url_to_bytes(row["challenge"])


def _pk_options(opts):
    from webauthn import options_to_json
    return json.loads(options_to_json(opts))


@bp.post("/auth/passkey/options")
@limit("api_pk", 30, 600)
def passkey_login_options():
    from webauthn import generate_authentication_options
    from webauthn.helpers import bytes_to_base64url
    from webauthn.helpers.structs import UserVerificationRequirement
    rp_id, _ = web_auth._cfg()
    opts = generate_authentication_options(rp_id=rp_id, user_verification=UserVerificationRequirement.PREFERRED)
    rid = _store_challenge(get_db(), "login", bytes_to_base64url(opts.challenge))
    return jsonify(request_id=rid, options=_pk_options(opts))


@bp.post("/auth/passkey/verify")
@limit("api_pk", 30, 600)
def passkey_login_verify():
    from webauthn import verify_authentication_response
    from webauthn.helpers import base64url_to_bytes
    data, db, now = body(), get_db(), int(time.time())
    cred = data.get("credential") or {}
    ch = _take_challenge(db, data.get("request_id"), "login")
    if ch is None or not cred.get("rawId"):
        return err(t("Requête invalide"), 400)
    try:
        row = db.execute("SELECT c.*, u.is_active FROM credentials c JOIN users u ON u.id=c.user_id WHERE c.credential_id=?",
                         (base64url_to_bytes(cred["rawId"]),)).fetchone()
        if not row or not row["is_active"]:
            raise ValueError("credential inconnue")
        rp_id, origin = web_auth._cfg()
        v = verify_authentication_response(credential=cred, expected_challenge=ch, expected_rp_id=rp_id, expected_origin=origin,
                                           credential_public_key=row["public_key"], credential_current_sign_count=row["sign_count"])
    except Exception as e:  # noqa: BLE001
        current_app.logger.info("api passkey login failed: %s", e)
        audit(db, "login.passkey_failed", None, client_ip())
        return err(t("Passkey non reconnue."), 401)
    db.execute("UPDATE credentials SET sign_count=?, last_used=? WHERE id=?", (v.new_sign_count, now, row["id"]))
    user = db.execute("SELECT * FROM users WHERE id=?", (row["user_id"],)).fetchone()
    return _login_response(db, user, data.get("device_name"), now, "login.api_passkey")


@bp.get("/passkeys")
@auth_required
def passkeys_list():
    rows = get_db().execute("SELECT id,name,created_at,last_used FROM credentials WHERE user_id=? ORDER BY id", (g.user["id"],)).fetchall()
    return jsonify(items=[dict(r) for r in rows])


@bp.post("/passkeys/options")
@auth_required
@limit("api_pk", 30, 600)
def passkey_register_options():
    from webauthn import generate_registration_options
    from webauthn.helpers import bytes_to_base64url
    from webauthn.helpers.structs import (AuthenticatorSelectionCriteria, ResidentKeyRequirement, UserVerificationRequirement)
    db = get_db()
    if db.execute("SELECT 1 FROM credentials WHERE user_id=?", (g.user["id"],)).fetchone():
        return err(t("Passkey déjà enregistrée."), 409)   # une seule passkey par compte
    rp_id, _ = web_auth._cfg()
    opts = generate_registration_options(
        rp_id=rp_id, rp_name=current_app.config["RP_NAME"], user_id=str(g.user["id"]).encode(), user_name=g.user["email"],
        user_display_name=f"User#{g.user['handle']}",
        authenticator_selection=AuthenticatorSelectionCriteria(resident_key=ResidentKeyRequirement.REQUIRED,
                                                               user_verification=UserVerificationRequirement.PREFERRED))
    rid = _store_challenge(db, "register", bytes_to_base64url(opts.challenge), g.user["id"])
    return jsonify(request_id=rid, options=_pk_options(opts))


@bp.post("/passkeys/verify")
@auth_required
@limit("api_pk", 30, 600)
def passkey_register_verify():
    from webauthn import verify_registration_response
    data, db = body(), get_db()
    ch = _take_challenge(db, data.get("request_id"), "register", g.user["id"])
    if ch is None:
        return err(t("Session expirée"), 400)
    rp_id, origin = web_auth._cfg()
    try:
        v = verify_registration_response(credential=data.get("credential"), expected_challenge=ch, expected_rp_id=rp_id, expected_origin=origin)
    except Exception as e:  # noqa: BLE001
        current_app.logger.info("api passkey register failed: %s", e)
        return err(t("Vérification de la passkey impossible."), 400)
    name = re.sub(r"[^\w .\-]", "", str(data.get("name") or "iPhone"))[:40] or "iPhone"
    try:
        db.execute("INSERT INTO credentials(user_id,credential_id,public_key,sign_count,name,created_at) VALUES (?,?,?,?,?,?)",
                   (g.user["id"], v.credential_id, v.credential_public_key, v.sign_count, name, int(time.time())))
    except Exception:  # noqa: BLE001
        return err(t("Passkey déjà enregistrée."), 400)
    audit(db, "passkey.added", g.user["id"], client_ip(), name)
    return jsonify(ok=True)


@bp.delete("/passkeys/<int:cid>")
@auth_required
def passkey_delete(cid):
    db = get_db()
    db.execute("DELETE FROM credentials WHERE id=? AND user_id=?", (cid, g.user["id"]))
    audit(db, "passkey.deleted", g.user["id"], client_ip())
    return jsonify(ok=True)


@bp.post("/auth/logout")
@auth_required
def auth_logout():
    get_db().execute("DELETE FROM api_tokens WHERE id=?", (g.token_id,))
    return jsonify(ok=True)


@bp.post("/push/register")
@auth_required
@limit("api_push", 30, 600)
def push_register():
    """Enregistre l'appareil iOS pour les notifications Apple. Sans effet d'envoi tant que APNS_* n'est pas configuré dans .env."""
    d = body()
    tok = str(d.get("token") or "").strip().lower()
    env = "sandbox" if d.get("env") == "sandbox" else "production"
    if not re.fullmatch(r"[0-9a-f]{32,200}", tok):
        return err(t("Jeton d'appareil invalide."))
    db = get_db()
    n = db.execute("SELECT COUNT(*) FROM apns_devices WHERE user_id=? AND token<>?", (g.user["id"], tok)).fetchone()[0]
    if n >= 10:
        return err(t("Trop d'appareils abonnés."))
    db.execute("INSERT INTO apns_devices(user_id,token,env,lang,created_at) VALUES (?,?,?,?,?) "
               "ON CONFLICT(token) DO UPDATE SET user_id=excluded.user_id, env=excluded.env, lang=excluded.lang",
               (g.user["id"], tok, env, g.lang, int(time.time())))
    from . import push
    return jsonify(ok=True, active=push.apns_enabled())


@bp.post("/push/unregister")
@auth_required
def push_unregister():
    tok = str(body().get("token") or "").strip().lower()
    get_db().execute("DELETE FROM apns_devices WHERE user_id=? AND token=?", (g.user["id"], tok))
    return jsonify(ok=True)


@bp.get("/me")
@auth_required
def me():
    return jsonify(user_json(g.user))


@bp.patch("/me")
@auth_required
def me_update():
    d, db = body(), get_db()
    name = d.get("display_name", g.user["display_name"])
    name = (name or "").strip() or None
    public = int(bool(d.get("is_public", g.user["is_public"])))
    tzn = d.get("timezone", g.user["timezone"]) or None
    notify = int(bool(d.get("notify_email", g.user["notify_email"])))
    if name and not re.fullmatch(r"[\w .\-]{3,20}", name):
        return err(t("Pseudo : 3 à 20 caractères (lettres, chiffres, espace, _ . -)."))
    if tzn and tzn not in valid_zones():
        return err(t("Fuseau horaire invalide."))
    if public and not name:
        return err(t("Choisissez un pseudo pour rendre votre profil public."))
    if name and db.execute("SELECT 1 FROM users WHERE lower(display_name)=lower(?) AND id<>?", (name, g.user["id"])).fetchone():
        return err(t("Ce pseudo est déjà pris."), 409)
    db.execute("UPDATE users SET display_name=?, is_public=?, timezone=?, notify_email=? WHERE id=?",
               (name, public, tzn, notify, g.user["id"]))
    audit(db, "profile.updated", g.user["id"], client_ip(), f"api public={public}")
    return jsonify(user_json(db.execute("SELECT * FROM users WHERE id=?", (g.user["id"],)).fetchone()))


# ------------------------------------------------------------------ portefeuille
@bp.delete("/me")
@auth_required
@limit("api_delete", 5, 3600)
def me_delete():
    """Suppression définitive du compte (exigée par l'App Store). Il faut renvoyer l'adresse e-mail du compte pour confirmer."""
    if str(body().get("confirm") or "").strip().lower() != g.user["email"].lower():
        return err(t("Saisissez votre adresse e-mail pour confirmer la suppression."))
    game.delete_account(get_db(), g.user["id"], client_ip())
    return jsonify(ok=True)


@bp.get("/portfolio")
@auth_required
def portfolio():
    db = get_db()
    s = game.summary(db, g.user)
    rank = next((r["rank"] for r in game.overall_leaderboard(db, 0) if r["user"]["id"] == g.user["id"]), None)
    positions = [{**{k: p[k] for k in ("asset_id", "symbol", "name", "market", "kind", "quantity", "avg_cost_eur", "price", "value",
                                       "pnl", "pnl_pct", "weight", "stale", "open")},
                  "next_open": p["next_open"].timestamp() if p.get("next_open") else None,
                  "next_close": p["next_close"].timestamp() if p.get("next_close") else None,
                  "logo": f"/logo/{p['symbol']}"} for p in s["positions"]]
    return jsonify(total=s["total"], cash=s["cash"], available=game.available_cash(db, g.user["id"]),
                   reserved=game.reserved_cash(db, g.user["id"]), positions_value=s["positions_value"], pnl=s["pnl"],
                   pnl_pct=s["pnl_pct"], initial_cash=g.user["initial_cash"], rank=rank, positions=positions)


@bp.get("/portfolio/history")
@auth_required
def portfolio_history():
    from .views import _since
    rows = get_db().execute("SELECT ts,total FROM snapshots WHERE user_id=? AND ts>=? ORDER BY ts",
                            (g.user["id"], _since(request.args.get("range", "30d")))).fetchall()
    return jsonify(points=[[r["ts"], r["total"]] for r in rows])


# ------------------------------------------------------------------ marchés
@bp.get("/assets")
@auth_required
def assets():
    from .views import _asset_rows
    db = get_db()
    market = request.args.get("market")
    fav = g.user["id"] if request.args.get("watchlist") == "1" else None
    held = g.user["id"] if request.args.get("held") == "1" else None
    q = (request.args.get("q") or "").strip()[:40] or None
    rows = _asset_rows(db, market if market in MARKETS else None, q, held, fav)
    watched = {r[0] for r in db.execute("SELECT asset_id FROM watchlist WHERE user_id=?", (g.user["id"],)).fetchall()}
    return jsonify(items=[{**asset_json(r), "stale": r["stale"], "open": r["open"], "change_24h": r["change"],
                           "watched": r["id"] in watched} for r in rows], markets=list(MARKETS))


@bp.get("/assets/search")
@auth_required
@limit("api_search", 60, 60)
def assets_search():
    """Actifs du fournisseur pas encore au catalogue (le catalogue local se cherche via GET /assets?q=)."""
    from .market import MARKETS as market_names
    from .views import _provider_search
    q = (request.args.get("q") or "").strip()[:40]
    if len(q) < 2:
        return jsonify(results=[])
    db = get_db()
    have = {r["symbol"] for r in db.execute("SELECT symbol FROM assets")}
    return jsonify(results=[{**r, "market_label": t(market_names[r["market"]])} for r in _provider_search(q)
                            if r["symbol"] not in have and r["market"] in MARKETS][:8])


@bp.post("/assets/add")
@auth_required
@limit("api_addasset", 20, 3600)
def assets_add():
    from .views import add_asset
    sym, e = add_asset(get_db(), (request.get_json(silent=True) or {}).get("symbol"), g.user["id"])
    if e:
        return err(e)
    return jsonify(symbol=sym)


def _asset_or_404(db, symbol):
    return db.execute("SELECT * FROM assets WHERE symbol=? AND enabled=1", (symbol,)).fetchone()


@bp.get("/assets/<symbol>")
@auth_required
def asset_detail(symbol):
    db, uid = get_db(), g.user["id"]
    a = _asset_or_404(db, symbol)
    if not a:
        return err(t("Actif introuvable."), 404)
    pos = db.execute("SELECT quantity, avg_cost_eur FROM positions WHERE user_id=? AND asset_id=?", (uid, a["id"])).fetchone()
    blocked = game.trade_block(db, a)
    orders = db.execute("SELECT id,kind,trigger_price_eur,percent,quantity,status,created_at FROM conditional_orders "
                        "WHERE user_id=? AND asset_id=? AND status='pending' ORDER BY id DESC", (uid, a["id"])).fetchall()
    alerts = db.execute("SELECT * FROM price_alerts WHERE user_id=? AND asset_id=? AND status='pending' ORDER BY id DESC",
                        (uid, a["id"])).fetchall()
    watched = bool(db.execute("SELECT 1 FROM watchlist WHERE user_id=? AND asset_id=?", (uid, a["id"])).fetchone())
    return jsonify(asset=asset_json(a, db), position=dict(pos) if pos else None, watched=watched,
                   pending_orders=[dict(o) for o in orders], alerts=[dict(x) for x in alerts],
                   blocked=t(blocked[0], **blocked[1]) if blocked else None, can_queue=game.can_queue(db, a),
                   available=game.available_cash(db, uid), spread_pct=float(get_setting(db, "spread_pct")),
                   fee_pct=game.fee_rate(db, a))


@bp.get("/assets/<symbol>/history")
@auth_required
def asset_history(symbol):
    from .views import CANDLE_STEP, _since
    db = get_db()
    a = _asset_or_404(db, symbol)
    if not a:
        return err(t("Actif introuvable."), 404)
    rng = request.args.get("range", "7d")
    rows = db.execute("SELECT ts,price_eur FROM prices WHERE asset_id=? AND ts>=? ORDER BY ts", (a["id"], _since(rng))).fetchall()
    out = {"points": [[r["ts"], r["price_eur"]] for r in rows], "last": a["last_price_eur"]}
    if request.args.get("candles") == "1":
        step = CANDLE_STEP.get(rng, 86400)
        buckets = {}
        for r in rows:
            buckets.setdefault(r["ts"] // step * step, []).append(r["price_eur"])
        out["candles"] = [[k, v[0], max(v), min(v), v[-1]] for k, v in sorted(buckets.items())]
        out["step"] = step
    return jsonify(out)


@bp.post("/assets/<symbol>/watch")
@auth_required
def watch(symbol):
    db = get_db()
    a = _asset_or_404(db, symbol)
    if not a:
        return err(t("Actif introuvable."), 404)
    on = bool(body().get("watched", True))
    if on:
        db.execute("INSERT OR IGNORE INTO watchlist(user_id,asset_id,created_at) VALUES (?,?,?)", (g.user["id"], a["id"], int(time.time())))
    else:
        db.execute("DELETE FROM watchlist WHERE user_id=? AND asset_id=?", (g.user["id"], a["id"]))
    return jsonify(watched=on)


# ------------------------------------------------------------------ ordres
def _asset_id(db, d):
    if d.get("symbol"):
        a = _asset_or_404(db, str(d["symbol"]))
        return a["id"] if a else None
    try:
        return int(d.get("asset_id"))
    except (TypeError, ValueError):
        return None


def _trade_error(e):
    return err(t(e.msg, **e.kw), 422, code="trade_error")


@bp.post("/orders")
@auth_required
@limit("api_trade", 60, 60)
def order():
    """Ordre immédiat : {symbol|asset_id, side: buy|sell, quantity}."""
    d, db = body(), get_db()
    side = d.get("side")
    try:
        a, qty, price, fee = game.place_order(db, g.user["id"], _asset_id(db, d), side, str(d.get("quantity", "")), client_ip())
    except game.TradeError as e:
        return _trade_error(e)
    tid = db.execute("SELECT MAX(id) FROM transactions WHERE user_id=?", (g.user["id"],)).fetchone()[0]
    buy = side == "buy"
    game.notify(db, g.user["id"], "Ordre n°{id} exécuté : achat de {q} {s} à {p} € (frais {f} €)." if buy
                else "Ordre n°{id} exécuté : vente de {q} {s} à {p} € (frais {f} €).",
                url=f"/orders/{tid}", _email=False, id=tid, q=f"{qty:g}", s=a["symbol"], p=f"{price:,.2f}", f=f"{fee:,.2f}")
    return jsonify(id=tid, symbol=a["symbol"], side=side, quantity=qty, price=price, fee=fee, total=qty * price), 201


@bp.post("/orders/conditional")
@auth_required
@limit("api_cond", 30, 60)
def order_conditional():
    """Ordre automatique : kind = take_profit | stop_loss ({trigger, percent}) ou limit_buy ({quantity, trigger})."""
    d, db = body(), get_db()
    kind = d.get("kind", "take_profit")
    try:
        aid = _asset_id(db, d)
        if kind == "limit_buy":
            game.create_limit_buy(db, g.user["id"], aid, str(d.get("quantity", "")), str(d.get("trigger", "")))
        elif kind in ("take_profit", "stop_loss"):
            game.create_conditional(db, g.user["id"], aid, str(d.get("trigger", "")), str(d.get("percent", "100")), kind)
        else:
            return err(t("Type d'ordre invalide."), 400)
    except game.TradeError as e:
        return _trade_error(e)
    return jsonify(ok=True), 201


@bp.post("/orders/queued")
@auth_required
@limit("api_queue", 30, 60)
def order_queued():
    d, db = body(), get_db()
    try:
        game.create_queued_order(db, g.user["id"], _asset_id(db, d), d.get("side"), str(d.get("quantity", "")))
    except game.TradeError as e:
        return _trade_error(e)
    return jsonify(ok=True), 201


@bp.get("/orders/pending")
@auth_required
def orders_pending():
    rows = get_db().execute("SELECT o.*, a.symbol, a.name, a.last_price_eur AS price FROM conditional_orders o "
                            "JOIN assets a ON a.id=o.asset_id WHERE o.user_id=? ORDER BY (o.status='pending') DESC, o.id DESC LIMIT 100",
                            (g.user["id"],)).fetchall()
    return jsonify(items=[dict(r) for r in rows])


@bp.post("/orders/<int:oid>/cancel")
@auth_required
def order_cancel(oid):
    if not game.cancel_conditional(get_db(), g.user["id"], oid):
        return err(t("Ordre introuvable."), 404)
    return jsonify(ok=True)


@bp.get("/transactions")
@auth_required
def transactions():
    limit_ = min(max(request.args.get("limit", 100, type=int), 1), 500)
    before = request.args.get("before", type=int)
    rows = get_db().execute(
        "SELECT t.id,t.ts,t.side,t.quantity,t.price_eur,t.fee_eur,a.symbol,a.name FROM transactions t JOIN assets a ON a.id=t.asset_id "
        "WHERE t.user_id=? AND (? IS NULL OR t.id<?) ORDER BY t.id DESC LIMIT ?", (g.user["id"], before, before, limit_)).fetchall()
    return jsonify(items=[dict(r) for r in rows])


@bp.get("/transactions/<int:tid>")
@auth_required
def transaction(tid):
    db = get_db()
    o = db.execute("SELECT t.*, a.symbol, a.name, a.last_price_eur AS now_price FROM transactions t JOIN assets a ON a.id=t.asset_id "
                   "WHERE t.id=? AND t.user_id=?", (tid, g.user["id"])).fetchone()
    if not o:
        return err(t("Ordre introuvable."), 404)
    now = o["now_price"] or o["price_eur"]
    res = o["quantity"] * ((now - o["price_eur"]) if o["side"] == "buy" else (o["price_eur"] - now)) - o["fee_eur"]
    prices = db.execute("SELECT ts,price_eur FROM prices WHERE asset_id=? AND ts>=? ORDER BY ts", (o["asset_id"], o["ts"])).fetchall()
    return jsonify(id=o["id"], ts=o["ts"], side=o["side"], symbol=o["symbol"], name=o["name"], quantity=o["quantity"],
                   price=o["price_eur"], fee=o["fee_eur"], now_price=now, move_pct=(now / o["price_eur"] - 1) * 100 if o["price_eur"] else 0,
                   result=res, points=[[r["ts"], r["price_eur"]] for r in prices])


# ------------------------------------------------------------------ classements
@bp.get("/leaderboard")
@auth_required
def leaderboard():
    db = get_db()
    view = request.args.get("view", "overall")
    size = int(get_setting(db, "leaderboard_size"))
    day = None
    if view == "daily":
        day, rows = game.daily_leaderboard(db, size)
    elif view in ("week", "month"):
        rows = features.period_leaderboard(db, _tz(), view, size)
    elif view == "market":
        scope = request.args.get("scope", "CRYPTO")
        rows = features.category_leaderboard(db, scope if scope in MARKETS else "CRYPTO", size)
    else:
        view, rows = "overall", game.overall_leaderboard(db, size)
    items = [{"rank": r["rank"], "name": r["name"], "total": r["total"], "pnl_pct": r["pnl_pct"], "day_pct": r.get("day_pct"),
              "handle": r["user"]["handle"] if "user" in r and r["user"] is not None else None,
              "me": bool(r.get("user") is not None and r["user"]["id"] == g.user["id"])} for r in rows]
    return jsonify(view=view, day=day, items=items)


# ------------------------------------------------------------------ notifications
@bp.get("/notifications")
@auth_required
def notifications():
    db = get_db()
    rows = db.execute("SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 100", (g.user["id"],)).fetchall()
    items = [{"id": r["id"], "ts": r["ts"], "text": t(r["msg"], **json.loads(r["params"] or "{}")), "url": r["url"],
              "unread": not r["read"]} for r in rows]
    return jsonify(items=items, unread=sum(i["unread"] for i in items))


@bp.post("/notifications/read")
@auth_required
def notifications_read():
    get_db().execute("UPDATE notifications SET read=1 WHERE user_id=? AND read=0", (g.user["id"],))
    return jsonify(ok=True)


# ------------------------------------------------------------------ alertes de prix
@bp.post("/alerts")
@auth_required
@limit("api_alerts", 30, 60)
def alert_create():
    d, db = body(), get_db()
    a = db.execute("SELECT * FROM assets WHERE id=? AND enabled=1", (_asset_id(db, d),)).fetchone()
    try:
        price = float(str(d.get("price", "")).replace(",", "."))
        assert a and a["last_price_eur"] and 0 < price < 1e12
    except (ValueError, AssertionError):
        return err(t("Valeurs invalides."))
    if db.execute("SELECT COUNT(*) FROM price_alerts WHERE user_id=? AND status='pending'", (g.user["id"],)).fetchone()[0] >= 30:
        return err(t("Trop d'alertes en attente (max {n}).", n=30), 422)
    direction = "above" if price > a["last_price_eur"] else "below"
    db.execute("INSERT INTO price_alerts(user_id,asset_id,direction,price_eur,created_at) VALUES (?,?,?,?,?)",
               (g.user["id"], a["id"], direction, price, int(time.time())))
    return jsonify(ok=True, direction=direction), 201


@bp.post("/alerts/<int:aid>/cancel")
@auth_required
def alert_cancel(aid):
    cur = get_db().execute("UPDATE price_alerts SET status='cancelled', done_at=? WHERE id=? AND user_id=? AND status='pending'",
                           (int(time.time()), aid, g.user["id"]))
    return jsonify(ok=True) if cur.rowcount else err(t("Introuvable."), 404)


@bp.delete("/orders/<int:oid>")
@auth_required
def order_delete(oid):
    """Retire de la liste un ordre automatique terminé (les ordres en attente restent protégés)."""
    cur = get_db().execute("DELETE FROM conditional_orders WHERE id=? AND user_id=? AND status<>'pending'", (oid, g.user["id"]))
    return jsonify(ok=True) if cur.rowcount else err(t("Introuvable."), 404)


# ------------------------------------------------------------------ statistiques, défis, joueurs
@bp.get("/stats")
@auth_required
def stats():
    db = get_db()
    s = game.summary(db, g.user)
    by_market = {}
    for p in s["positions"]:
        by_market[p["market"]] = by_market.get(p["market"], 0.0) + p["value"]
    return jsonify(risk=features.risk_metrics(db, g.user["id"], _tz()),
                   allocation_assets=[{"label": "cash", "value": s["cash"]}] + [{"label": p["symbol"], "value": p["value"]} for p in s["positions"]],
                   allocation_markets=[{"label": "cash", "value": s["cash"]}] + [{"label": m, "value": v} for m, v in sorted(by_market.items(), key=lambda x: -x[1])])


@bp.get("/challenges")
@auth_required
def challenges():
    from datetime import timedelta
    db = get_db()
    wk, status = features.current_week(db, g.user, _tz())
    won = db.execute("SELECT week,key FROM challenge_wins WHERE user_id=? ORDER BY week DESC", (g.user["id"],)).fetchall()
    end = features.period_start(_tz(), "week") + timedelta(days=7)
    items = [{"key": k, "icon": i, "name": t(n), "description": t(d), **status.get(k, {})} for k, i, n, d in features.CHALLENGES]
    return jsonify(week=wk, ends=int(end.timestamp()), items=items, wins=len(won), history=[dict(r) for r in won[:50]])


def _badges(db, u):
    got, total = features.badges_for(db, u)
    return {"earned": [{"key": b[0], "icon": b[1], "name": t(b[2]), "description": t(b[3])} for b in got], "total": total}


@bp.get("/badges")
@auth_required
def badges():
    return jsonify(_badges(get_db(), g.user))


@bp.get("/players/<handle>")
@auth_required
def player(handle):
    db = get_db()
    u = db.execute("SELECT * FROM users WHERE handle=? AND is_active=1", (handle.removeprefix("User#"),)).fetchone()
    if not u or (not u["is_public"] and u["id"] != g.user["id"]):
        return err(t("Introuvable."), 404)
    s = game.summary(db, u)
    return jsonify(name=game.public_name(u), me=u["id"] == g.user["id"], total=s["total"], pnl_pct=s["pnl_pct"], badges=_badges(db, u),
                   positions=[{k: p[k] for k in ("symbol", "name", "market", "value", "pnl_pct", "weight")} for p in s["positions"]],
                   n_orders=db.execute("SELECT COUNT(*) FROM transactions WHERE user_id=?", (u["id"],)).fetchone()[0])


# ------------------------------------------------------------------ équipes
def _team_json(db, tm, row=None):
    n = db.execute("SELECT COUNT(*) FROM team_members WHERE team_id=?", (tm["id"],)).fetchone()[0]
    out = {"id": tm["id"], "name": tm["name"], "members": n, "leader": tm["leader_id"] == g.user["id"]}
    if row:
        out.update(rank=row["rank"], pnl_pct=row["pnl_pct"], total=row["total"], best=row["best"]["name"])
    return out


def _my_team(db):
    return db.execute("SELECT t.* FROM teams t JOIN team_members m ON m.team_id=t.id WHERE m.user_id=?", (g.user["id"],)).fetchone()


@bp.get("/teams")
@auth_required
def teams_list():
    from . import teams as tm_mod
    db = get_db()
    period = request.args.get("period", "overall")
    board = tm_mod.team_board(db, period if period in ("overall", "week", "month") else "overall")
    mine = _my_team(db)
    out = {"items": [_team_json(db, r["team"], r) for r in board], "mine": None}
    if mine:
        out["mine"] = {**_team_json(db, mine), "code": mine["code"]}
    return jsonify(out)


@bp.get("/teams/<int:tid>")
@auth_required
def team_detail(tid):
    from . import teams as tm_mod
    db = get_db()
    tm = db.execute("SELECT * FROM teams WHERE id=?", (tid,)).fetchone()
    if not tm:
        return err(t("Introuvable."), 404)
    ids = {r[0] for r in db.execute("SELECT user_id FROM team_members WHERE team_id=?", (tid,))}
    rows = [r for r in game.overall_leaderboard(db, 0) if r["user"]["id"] in ids]
    member = g.user["id"] in ids
    return jsonify(team=_team_json(db, tm), code=tm["code"] if member else None, member=member,
                   members=[{"rank": i, "name": r["name"], "pnl_pct": r["pnl_pct"], "total": r["total"], "user_id": r["user"]["id"]}
                            for i, r in enumerate(rows, 1)])


@bp.post("/teams")
@auth_required
@limit("api_team_create", 5, 3600)
def team_create():
    from . import teams as tm_mod
    from .db import tx
    db = get_db()
    name = " ".join(str(body().get("name") or "").split())
    if _my_team(db):
        return err(t("Vous êtes déjà dans une équipe : quittez-la d'abord."), 409)
    if not re.fullmatch(r"[\w .\-']{3,30}", name):
        return err(t("Nom d'équipe : 3 à 30 caractères (lettres, chiffres, espace, _ . - ')."))
    if db.execute("SELECT 1 FROM teams WHERE name=?", (name,)).fetchone():
        return err(t("Ce nom d'équipe est déjà pris."), 409)
    now = int(time.time())
    with tx(db):
        tid = db.execute("INSERT INTO teams(name,code,leader_id,created_at) VALUES (?,?,?,?)",
                         (name, tm_mod._new_code(db), g.user["id"], now)).lastrowid
        db.execute("INSERT INTO team_members VALUES (?,?,?)", (g.user["id"], tid, now))
    audit(db, "team.created", g.user["id"], client_ip(), name)
    return jsonify(id=tid), 201


@bp.post("/teams/join")
@auth_required
@limit("api_team_join", 10, 600)
def team_join():
    from . import teams as tm_mod
    db = get_db()
    code = re.sub(r"[^A-Z0-9]", "", str(body().get("code") or "").upper())[:12]
    tm = db.execute("SELECT * FROM teams WHERE code=?", (code,)).fetchone() if code else None
    if _my_team(db):
        return err(t("Vous êtes déjà dans une équipe : quittez-la d'abord."), 409)
    if not tm:
        return err(t("Code d'invitation invalide."), 404)
    if db.execute("SELECT COUNT(*) FROM team_members WHERE team_id=?", (tm["id"],)).fetchone()[0] >= tm_mod.MAX_MEMBERS:
        return err(t("Cette équipe est complète."), 409)
    db.execute("INSERT INTO team_members VALUES (?,?,?)", (g.user["id"], tm["id"], int(time.time())))
    audit(db, "team.joined", g.user["id"], client_ip(), tm["name"])
    return jsonify(id=tm["id"])


@bp.post("/teams/<int:tid>/leave")
@auth_required
def team_leave(tid):
    db = get_db()
    tm = db.execute("SELECT * FROM teams WHERE id=?", (tid,)).fetchone()
    if not tm or not db.execute("SELECT 1 FROM team_members WHERE team_id=? AND user_id=?", (tid, g.user["id"])).fetchone():
        return err(t("Introuvable."), 404)
    if tm["leader_id"] == g.user["id"]:
        return err(t("Le chef ne peut pas quitter son équipe : dissolvez-la."), 409)
    db.execute("DELETE FROM team_members WHERE team_id=? AND user_id=?", (tid, g.user["id"]))
    return jsonify(ok=True)


@bp.post("/teams/<int:tid>/kick/<int:uid>")
@auth_required
def team_kick(tid, uid):
    db = get_db()
    if uid == g.user["id"] or not db.execute("SELECT 1 FROM teams WHERE id=? AND leader_id=?", (tid, g.user["id"])).fetchone():
        return err(t("Introuvable."), 404)
    db.execute("DELETE FROM team_members WHERE team_id=? AND user_id=?", (tid, uid))
    return jsonify(ok=True)


@bp.delete("/teams/<int:tid>")
@auth_required
def team_delete(tid):
    db = get_db()
    if not db.execute("DELETE FROM teams WHERE id=? AND leader_id=?", (tid, g.user["id"])).rowcount:
        return err(t("Introuvable."), 404)
    audit(db, "team.deleted", g.user["id"], client_ip(), str(tid))
    return jsonify(ok=True)


@bp.errorhandler(404)
def nf(_e):
    return err(t("Introuvable."), 404)
