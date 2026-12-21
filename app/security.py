import hmac
import secrets
import smtplib
import threading
import time
from collections import defaultdict, deque
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from functools import wraps

from flask import abort, current_app, flash, g, jsonify, redirect, request, session, url_for

from .db import get_db
from .i18n import t

# ---------------------------------------------------------------- CSRF
def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def check_csrf():
    sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or ""
    if not hmac.compare_digest(sent, session.get("csrf", "")):
        abort(400, t("Jeton CSRF invalide, rechargez la page."))


# ---------------------------------------------------------------- Rate limiting (mémoire, 1 process)
_hits = defaultdict(deque)
_lock = threading.Lock()


def rate_limited(key: str, limit: int, window: int) -> bool:
    now = time.time()
    with _lock:
        q = _hits[key]
        while q and q[0] < now - window:
            q.popleft()
        if len(q) >= limit:
            return True
        q.append(now)
        if len(_hits) > 20000:  # purge
            for k in [k for k, v in _hits.items() if not v]:
                _hits.pop(k, None)
    return False


def limit(name, limit_, window):
    def deco(f):
        @wraps(f)
        def wrapper(*a, **kw):
            if rate_limited(f"{name}:{client_ip()}", limit_, window):
                if request.path.startswith("/api/") or request.is_json:
                    return jsonify(error=t("Trop de requêtes, réessayez plus tard.")), 429
                abort(429, t("Trop de requêtes, réessayez plus tard."))
            return f(*a, **kw)
        return wrapper
    return deco


def client_ip():
    return request.remote_addr or "?"


# ---------------------------------------------------------------- Auth helpers
def is_admin_email(email: str) -> bool:
    return email.lower() in current_app.config["ADMIN_EMAILS"]


def load_user():
    g.user = None
    uid = session.get("uid")
    if uid:
        u = get_db().execute("SELECT * FROM users WHERE id=? AND is_active=1", (uid,)).fetchone()
        if u:
            g.user = u
        else:
            session.clear()
    g.is_admin = bool(g.user and is_admin_email(g.user["email"]))


def login_user(user):
    session.clear()
    session["uid"] = user["id"]
    session.permanent = True
    csrf_token()


def login_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if g.user is None:
            if request.path.startswith("/api/"):
                return jsonify(error=t("Non authentifié")), 401
            flash(t("Connectez-vous pour continuer."), "info")
            return redirect(url_for("auth.login", next=request.path))
        return f(*a, **kw)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.path))
        if not g.is_admin:
            abort(404)  # ne révèle pas l'existence du panneau
        return f(*a, **kw)
    return wrapper


# ---------------------------------------------------------------- Headers
def add_security_headers(resp):
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'")
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Permissions-Policy"] = (
        "geolocation=(), camera=(), microphone=(), publickey-credentials-get=(self), "
        "publickey-credentials-create=(self)")
    resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    if request.is_secure:   # HSTS n'a de sens qu'en HTTPS (derrière un proxy : TRUSTED_PROXIES)
        resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.endpoint and request.endpoint not in ("static", "logos.logo") and "Cache-Control" not in resp.headers:
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------------------------------------------------------- Email
def send_email(to: str, subject: str, body: str, html: str | None = None):
    cfg = current_app.config
    if cfg["LOCALMODE"]:
        from pathlib import Path
        from datetime import datetime
        d = Path(__file__).resolve().parent.parent / "tmp"
        d.mkdir(exist_ok=True)
        with open(d / "magic_links.log", "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now().isoformat(timespec='seconds')}] to={to} | {subject}\n{body}\n---\n")
        return
    if not cfg["SMTP_HOST"]:
        print(f"\n=== EMAIL (mode dev) à {to} ===\n{subject}\n{body}\n===========================\n", flush=True)
        return
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = cfg["MAIL_FROM"], to, subject
    # Message-ID et Date : leur absence fait monter le score spam chez la plupart des fournisseurs.
    sender_domain = parseaddr(cfg["MAIL_FROM"])[1].rpartition("@")[2] or cfg["RP_ID"]
    msg["Message-ID"] = make_msgid(domain=sender_domain)
    msg["Date"] = formatdate(localtime=True)
    msg.set_content(body)
    if html:
        msg.add_alternative(html, subtype="html")
    with smtplib.SMTP(cfg["SMTP_HOST"], cfg["SMTP_PORT"], timeout=20) as s:
        if cfg["SMTP_STARTTLS"]:
            s.starttls()
        if cfg["SMTP_USER"]:
            s.login(cfg["SMTP_USER"], cfg["SMTP_PASSWORD"])
        s.send_message(msg)
