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
def branded_html(subject: str, body: str) -> str:
    """Version HTML de marque d'un email texte : bannière, paragraphes, lien en bouton (styles en ligne, 600 px)."""
    import re
    from html import escape
    base = current_app.config["BASE_URL"]
    img = f"{base}/static/img/og.jpg"
    blocks = []

    def text_block(lines):
        if lines:
            txt = "<br>".join(escape(ln) for ln in lines)
            txt = re.sub(r"(https?://[^\s<]+)", r'<a href="\1" style="color:#6366f1">\1</a>', txt)
            blocks.append(f'<p style="margin:0 0 16px;line-height:1.55">{txt}</p>')

    for para in re.split(r"\n\s*\n", body.strip()):
        buf = []
        for ln in (x for x in para.strip().splitlines() if x.strip()):
            if re.fullmatch(r"https?://\S+", ln.strip()):  # un lien seul sur sa ligne devient un bouton
                text_block(buf); buf = []
                u = escape(ln.strip(), quote=True)
                blocks.append(f'<p style="margin:24px 0 8px;text-align:center"><a href="{u}" style="display:inline-block;background:#6366f1;color:#fff;'
                              f'text-decoration:none;font-weight:600;padding:12px 28px;border-radius:10px">{escape(t("Ouvrir Boursico"))}</a></p>'
                              f'<p style="margin:0 0 16px;font-size:12px;color:#8a93b2;word-break:break-all;text-align:center">{u}</p>')
            else:
                buf.append(ln)
        text_block(buf)
    foot = escape(t("Boursico · jeu de simulation boursière — aucun argent réel, aucun conseil en investissement."))
    return (f'<!doctype html><html><body style="margin:0;padding:0;background:#f2f4fa;font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:#1b2240">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f2f4fa"><tr><td align="center" style="padding:16px">'
            f'<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="max-width:600px;width:100%;background:#fff;border-radius:14px;overflow:hidden">'
            f'<tr><td><a href="{escape(base, quote=True)}"><img src="{escape(img, quote=True)}" width="600" alt="Boursico — Invest without risk. Beat the market." '
            f'style="display:block;width:100%;max-width:600px;height:auto;border:0"></a></td></tr>'
            f'<tr><td style="padding:24px 28px 8px;font-size:15px"><h1 style="margin:0 0 16px;font-size:18px">{escape(subject)}</h1>{"".join(blocks)}</td></tr>'
            f'<tr><td style="padding:16px 28px 24px;font-size:12px;color:#8a93b2;border-top:1px solid #e3e7f3">{foot}</td></tr>'
            f'</table></td></tr></table></body></html>')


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
    # Le modèle de marque contient des liens et une image vers BASE_URL : à activer quand le domaine est bien accepté
    if not html and cfg["EMAIL_BRANDED"]:
        html = branded_html(subject, body)
    if html:
        msg.add_alternative(html, subtype="html")
    with smtplib.SMTP(cfg["SMTP_HOST"], cfg["SMTP_PORT"], timeout=20) as s:
        if cfg["SMTP_STARTTLS"]:
            s.starttls()
        if cfg["SMTP_USER"]:
            s.login(cfg["SMTP_USER"], cfg["SMTP_PASSWORD"])
        s.send_message(msg)
