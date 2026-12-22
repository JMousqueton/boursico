import hashlib
import json
import re
import secrets
import time
from urllib.parse import urlencode

from flask import (Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)
from webauthn import (generate_authentication_options, generate_registration_options, options_to_json,
                      verify_authentication_response, verify_registration_response)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor,
                                      ResidentKeyRequirement, UserVerificationRequirement)

from . import game
from .i18n import t
from .db import audit, get_db, get_setting
from .security import (check_csrf, client_ip, limit, login_required, login_user, rate_limited, send_email)

bp = Blueprint("auth", __name__)
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")
TOKEN_TTL = 15 * 60


def _hash(t):
    return hashlib.sha256(t.encode()).hexdigest()


def _safe_next(n):
    return n if n and n.startswith("/") and not n.startswith("//") and "\\" not in n else None


# ------------------------------------------------------------------ magic link
@bp.route("/login", methods=["GET", "POST"])
@limit("login", 20, 600)
def login():
    if g.user:
        return redirect(url_for("main.dashboard"))
    nxt = _safe_next(request.values.get("next"))
    if request.method == "POST":
        check_csrf()
        email = (request.form.get("email") or "").strip().lower()
        if not EMAIL_RE.match(email):
            flash(t("Adresse email invalide."), "error")
            return render_template("login.html", next=nxt), 400
        # Limite par adresse : évite d'inonder une boîte mail
        if not rate_limited(f"mail:{email}", 3, 900):
            _send_link(email, nxt)
        # Réponse identique que le compte existe ou non (pas d'énumération)
        return render_template("login_sent.html", email=email)
    return render_template("login.html", next=nxt)


def _send_link(email, nxt):
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if user is None and get_setting(db, "signup_open") != "1" and email not in current_app.config["ADMIN_EMAILS"]:
        audit(db, "login.signup_closed", None, client_ip(), email)
        return
    if user is not None and not user["is_active"]:
        audit(db, "login.blocked", user["id"], client_ip())
        return
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    db.execute("INSERT INTO magic_tokens(token_hash,email,created_at,expires_at,ip) VALUES (?,?,?,?,?)",
               (_hash(token), email, now, now + TOKEN_TTL, client_ip()))
    link = f"{current_app.config['BASE_URL']}/auth/verify/{token}" + ("?" + urlencode({"next": nxt}) if nxt else "")
    send_email(email, t("Votre lien de connexion Boursico"),
               t("Bonjour,\n\nCliquez sur ce lien pour vous connecter (valable 15 minutes, usage unique) :\n{link}\n\n"
                 "Si vous n'êtes pas à l'origine de cette demande, ignorez ce message.", link=link))


@bp.get("/auth/verify/<token>")
@limit("verify", 30, 600)
def verify_page(token):
    """Page intermédiaire : un bouton est nécessaire, les scanners de liens (GET) ne consomment pas le jeton."""
    row = get_db().execute("SELECT * FROM magic_tokens WHERE token_hash=?", (_hash(token),)).fetchone()
    valid = bool(row and not row["used_at"] and row["expires_at"] > time.time())
    return render_template("verify.html", token=token, valid=valid, next=_safe_next(request.args.get("next")))


@bp.post("/auth/verify/<token>")
@limit("verify", 30, 600)
def verify_confirm(token):
    check_csrf()
    db = get_db()
    now = int(time.time())
    cur = db.execute("UPDATE magic_tokens SET used_at=? WHERE token_hash=? AND used_at IS NULL AND expires_at>?",
                     (now, _hash(token), now))
    if cur.rowcount != 1:
        flash(t("Lien invalide ou expiré. Demandez-en un nouveau."), "error")
        return redirect(url_for("auth.login"))
    email = db.execute("SELECT email FROM magic_tokens WHERE token_hash=?", (_hash(token),)).fetchone()["email"]
    user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if user is None:
        user = game.create_user(db, email)
        audit(db, "user.created", user["id"], client_ip())
    if not user["is_active"]:
        abort(403)
    db.execute("UPDATE users SET last_login=? WHERE id=?", (now, user["id"]))
    audit(db, "login.magic", user["id"], client_ip())
    login_user(user)
    flash(t("Bienvenue ! Pensez à ajouter une passkey dans votre profil."), "success")
    return redirect(_safe_next(request.form.get("next")) or url_for("main.dashboard"))


@bp.post("/logout")
def logout():
    check_csrf()
    session.clear()
    return redirect(url_for("main.index"))


# ------------------------------------------------------------------ passkeys
def _cfg():
    c = current_app.config
    return c["RP_ID"], c["ORIGIN"]


@bp.post("/passkeys/register/options")
@login_required
@limit("pk", 30, 600)
def pk_reg_options():
    check_csrf()
    rp_id, _ = _cfg()
    existing = get_db().execute("SELECT credential_id FROM credentials WHERE user_id=?", (g.user["id"],)).fetchall()
    opts = generate_registration_options(
        rp_id=rp_id, rp_name=current_app.config["RP_NAME"],
        user_id=str(g.user["id"]).encode(), user_name=g.user["email"],
        user_display_name=f"User#{g.user['handle']}",
        exclude_credentials=[PublicKeyCredentialDescriptor(id=r["credential_id"]) for r in existing],
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.PREFERRED))
    session["pk_reg_challenge"] = bytes_to_base64url(opts.challenge)
    return current_app.response_class(options_to_json(opts), mimetype="application/json")


@bp.post("/passkeys/register/verify")
@login_required
@limit("pk", 30, 600)
def pk_reg_verify():
    check_csrf()
    ch = session.pop("pk_reg_challenge", None)
    if not ch:
        return jsonify(error=t("Session expirée")), 400
    rp_id, origin = _cfg()
    body = request.get_json(silent=True) or {}
    try:
        v = verify_registration_response(credential=body.get("credential"), expected_challenge=base64url_to_bytes(ch),
                                         expected_rp_id=rp_id, expected_origin=origin)
    except Exception as e:  # noqa: BLE001
        current_app.logger.info("passkey register failed: %s", e)
        return jsonify(error=t("Vérification de la passkey impossible.")), 400
    name = re.sub(r"[^\w .\-]", "", str(body.get("name") or "Passkey"))[:40] or "Passkey"
    db = get_db()
    try:
        db.execute("INSERT INTO credentials(user_id,credential_id,public_key,sign_count,name,created_at) VALUES (?,?,?,?,?,?)",
                   (g.user["id"], v.credential_id, v.credential_public_key, v.sign_count, name, int(time.time())))
    except Exception:  # noqa: BLE001
        return jsonify(error=t("Passkey déjà enregistrée.")), 400
    audit(db, "passkey.added", g.user["id"], client_ip(), name)
    return jsonify(ok=True)


@bp.post("/passkeys/login/options")
@limit("pk", 30, 600)
def pk_login_options():
    check_csrf()
    rp_id, _ = _cfg()
    opts = generate_authentication_options(rp_id=rp_id, user_verification=UserVerificationRequirement.PREFERRED)
    session["pk_auth_challenge"] = bytes_to_base64url(opts.challenge)
    return current_app.response_class(options_to_json(opts), mimetype="application/json")


@bp.post("/passkeys/login/verify")
@limit("pk", 30, 600)
def pk_login_verify():
    check_csrf()
    ch = session.pop("pk_auth_challenge", None)
    body = request.get_json(silent=True) or {}
    cred = body.get("credential") or {}
    if not ch or not cred.get("rawId"):
        return jsonify(error=t("Requête invalide")), 400
    db = get_db()
    try:
        row = db.execute("SELECT c.*, u.is_active FROM credentials c JOIN users u ON u.id=c.user_id "
                         "WHERE c.credential_id=?", (base64url_to_bytes(cred["rawId"]),)).fetchone()
        if not row or not row["is_active"]:
            raise ValueError("credential inconnue")
        rp_id, origin = _cfg()
        v = verify_authentication_response(credential=cred, expected_challenge=base64url_to_bytes(ch),
                                           expected_rp_id=rp_id, expected_origin=origin,
                                           credential_public_key=row["public_key"],
                                           credential_current_sign_count=row["sign_count"])
    except Exception as e:  # noqa: BLE001
        current_app.logger.info("passkey login failed: %s", e)
        audit(db, "login.passkey_failed", None, client_ip())
        return jsonify(error=t("Passkey non reconnue.")), 401
    now = int(time.time())
    db.execute("UPDATE credentials SET sign_count=?, last_used=? WHERE id=?", (v.new_sign_count, now, row["id"]))
    db.execute("UPDATE users SET last_login=? WHERE id=?", (now, row["user_id"]))
    user = db.execute("SELECT * FROM users WHERE id=?", (row["user_id"],)).fetchone()
    audit(db, "login.passkey", user["id"], client_ip())
    login_user(user)
    return jsonify(ok=True, redirect=_safe_next(body.get("next")) or url_for("main.dashboard"))


@bp.post("/passkeys/<int:cid>/delete")
@login_required
def pk_delete(cid):
    check_csrf()
    db = get_db()
    db.execute("DELETE FROM credentials WHERE id=? AND user_id=?", (cid, g.user["id"]))
    audit(db, "passkey.deleted", g.user["id"], client_ip())
    flash(t("Passkey supprimée."), "success")
    return redirect(url_for("main.profile"))
