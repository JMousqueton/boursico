import hashlib
import hmac
import json
import re
import secrets
import time

from flask import (Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)
from webauthn import (generate_authentication_options, generate_registration_options, options_to_json,
                      verify_authentication_response, verify_registration_response)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (AuthenticatorSelectionCriteria, ResidentKeyRequirement,
                                      UserVerificationRequirement)

from . import game
from .i18n import t
from .db import audit, get_db, get_setting
from .translations import EN
from .security import (check_csrf, client_ip, limit, login_required, login_user, rate_limited, send_email)

bp = Blueprint("auth", __name__)
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")
CODE_TTL = 15 * 60
CODE_DIGITS = 8
CODE_ATTEMPTS = 5
MAIL_SUBJECT = "Votre code de connexion Boursico"
MAIL_BODY = ("Bonjour,\n\nVotre code de connexion : {code}\n\nIl est valable 15 minutes et ne peut servir qu'une fois. "
             "Ne le communiquez à personne.\n\n"
             "Si vous n'êtes pas à l'origine de cette demande, ignorez ce message.")


def _hash(t):
    return hashlib.sha256(t.encode()).hexdigest()


def _safe_next(n):
    return n if n and n.startswith("/") and not n.startswith("//") and "\\" not in n else None


# ------------------------------------------------------------------ code de connexion par email
# Pas de lien dans l'email : certains fournisseurs rejettent les liens vers un domaine récent.
# Le code est lié au navigateur qui l'a demandé : l'identifiant de demande (rid) ne vit que dans sa session,
# la base n'en garde que des empreintes.
def _code_hash(rid, code):
    return _hash(f"{rid}:{code}")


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
        pending = session.get("login") or {}
        # Limite par adresse : évite d'inonder une boîte mail (un code déjà demandé ici reste alors utilisable)
        limited = mail_limited(email)
        if not limited or pending.get("email") != email:
            pending = {"rid": secrets.token_urlsafe(32), "email": email}
        if not limited:
            _send_code(email, pending["rid"])
        session["login"] = {**pending, "next": nxt}
        # Réponse identique que le compte existe ou non (pas d'énumération)
        return redirect(url_for("auth.login_code"))
    return render_template("login.html", next=nxt)


def _is_demo(email):
    """Compte de démonstration (relecteurs App Store) : code fixe, jamais d'e-mail."""
    c = current_app.config
    return bool(c.get("APPLE_DEMO_ACCOUNT") and c.get("DEMO_EMAIL") and c.get("DEMO_CODE") and re.fullmatch(r"\d{%d}" % CODE_DIGITS, c["DEMO_CODE"])
                and email == c["DEMO_EMAIL"])


def mail_limited(email):
    """Limite par adresse (3 demandes / 15 min) ; le compte de démonstration n'est pas limité."""
    return False if _is_demo(email) else rate_limited(f"mail:{email}", 3, 900)


def _send_code(email, rid):
    db = get_db()
    if _is_demo(email):
        now = int(time.time())
        code = current_app.config["DEMO_CODE"]
        db.execute("INSERT INTO login_codes(request_hash,code_hash,email,created_at,expires_at,ip) VALUES (?,?,?,?,?,?)",
                   (_hash(rid), _code_hash(rid, code), email, now, now + CODE_TTL, client_ip()))
        return
    user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if user is None and get_setting(db, "signup_open") != "1" and email not in current_app.config["ADMIN_EMAILS"]:
        audit(db, "login.signup_closed", None, client_ip(), email)
        return
    if user is not None and not user["is_active"]:
        audit(db, "login.blocked", user["id"], client_ip())
        return
    code = f"{secrets.randbelow(10 ** CODE_DIGITS):0{CODE_DIGITS}d}"
    now = int(time.time())
    db.execute("INSERT INTO login_codes(request_hash,code_hash,email,created_at,expires_at,ip) VALUES (?,?,?,?,?,?)",
               (_hash(rid), _code_hash(rid, code), email, now, now + CODE_TTL, client_ip()))
    # Email bilingue (français puis anglais), quelle que soit la langue du navigateur
    shown = f"{code[:4]} {code[4:]}"
    send_email(email, f"{MAIL_SUBJECT} / {EN[MAIL_SUBJECT]}",
               f"{MAIL_BODY.format(code=shown)}\n\n---\n\n{EN[MAIL_BODY].format(code=shown)}")


def _consume_code(db, rid, code, now):
    """Email associé si le code est bon, sinon None. Chaque essai est compté avant la comparaison."""
    req = _hash(rid)
    cur = db.execute("UPDATE login_codes SET attempts=attempts+1 WHERE request_hash=? AND used_at IS NULL "
                     "AND expires_at>? AND attempts<?", (req, now, CODE_ATTEMPTS))
    if cur.rowcount != 1:
        return None
    row = db.execute("SELECT code_hash, email FROM login_codes WHERE request_hash=?", (req,)).fetchone()
    if not hmac.compare_digest(row["code_hash"], _code_hash(rid, code)):
        return None
    cur = db.execute("UPDATE login_codes SET used_at=? WHERE request_hash=? AND used_at IS NULL", (now, req))
    return row["email"] if cur.rowcount == 1 else None


@bp.route("/login/code", methods=["GET", "POST"])
@limit("code", 40, 600)
def login_code():
    if g.user:
        return redirect(url_for("main.dashboard"))
    pending = session.get("login")
    if not pending:
        return redirect(url_for("auth.login"))
    if request.method == "GET":
        return render_template("login_code.html", email=pending["email"])
    check_csrf()
    db = get_db()
    now = int(time.time())
    code = re.sub(r"[^0-9]", "", request.form.get("code") or "")
    # Une saisie incomplète ne consomme pas d'essai
    email = _consume_code(db, pending["rid"], code, now) if len(code) == CODE_DIGITS else None
    if email is None:
        flash(t("Code invalide ou expiré. Vérifiez-le ou demandez-en un nouveau."), "error")
        return render_template("login_code.html", email=pending["email"]), 400
    user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if user is None:
        user = game.create_user(db, email)
        audit(db, "user.created", user["id"], client_ip())
    if not user["is_active"]:
        abort(403)
    db.execute("UPDATE users SET last_login=? WHERE id=?", (now, user["id"]))
    audit(db, "login.code", user["id"], client_ip())
    nxt = _safe_next(pending.get("next"))
    login_user(user)
    flash(t("Bienvenue ! Pensez à ajouter une passkey dans votre profil."), "success")
    return redirect(nxt or url_for("main.dashboard"))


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
    if get_db().execute("SELECT 1 FROM credentials WHERE user_id=?", (g.user["id"],)).fetchone():
        return jsonify(error=t("Passkey déjà enregistrée.")), 409   # une seule passkey par compte
    opts = generate_registration_options(
        rp_id=rp_id, rp_name=current_app.config["RP_NAME"],
        user_id=str(g.user["id"]).encode(), user_name=g.user["email"],
        user_display_name=f"User#{g.user['handle']}",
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
