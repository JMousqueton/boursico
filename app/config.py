import os
import secrets
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _split(v: str):
    return [x.strip().lower() for x in (v or "").split(",") if x.strip()]


def _secret_key() -> str:
    key = os.environ.get("SECRET_KEY", "").strip()
    if key:
        return key
    p = ROOT / "instance" / "secret_key"
    p.parent.mkdir(exist_ok=True)
    if not p.exists():
        p.write_text(secrets.token_hex(32))
        p.chmod(0o600)
    return p.read_text().strip()


class Config:
    BASE_URL = os.environ.get("BASE_URL", "http://localhost:5000").rstrip("/")
    _u = urlparse(BASE_URL)
    RP_ID = _u.hostname or "localhost"
    RP_NAME = "Boursico"
    ORIGIN = f"{_u.scheme}://{_u.netloc}"
    SECRET_KEY = _secret_key()
    DATABASE = str((ROOT / os.environ.get("DATABASE", "instance/simfin.db")).resolve())
    TIMEZONE = os.environ.get("TIMEZONE", "Europe/Paris")
    ADMIN_EMAILS = _split(os.environ.get("ADMIN_EMAILS", ""))
    MARKET_PROVIDER = os.environ.get("MARKET_PROVIDER", "yahoo").lower()
    SMTP_HOST = os.environ.get("SMTP_SERVER") or os.environ.get("SMTP_HOST", "")
    SMTP_PORT = int(os.environ.get("SMTP_PORT", "587") or 587)
    SMTP_USER = os.environ.get("SMTP_LOGIN") or os.environ.get("SMTP_USER", "")
    SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
    SMTP_STARTTLS = os.environ.get("SMTP_STARTTLS", "1") == "1"
    # Push Apple (APNs) : actif uniquement si TOUS les identifiants du compte Apple Developer sont renseignés et la clé .p8 existe
    APNS_KEY_ID = os.environ.get("APNS_KEY_ID", "").strip()
    APNS_TEAM_ID = os.environ.get("APNS_TEAM_ID", "").strip()
    APNS_KEY_FILE = os.environ.get("APNS_KEY_FILE", "").strip()
    APNS_BUNDLE_ID = os.environ.get("APNS_BUNDLE_ID", "app.boursico.ios").strip()
    APNS_HOST = os.environ.get("APNS_HOST", "").strip()  # tests uniquement : remplace api.push.apple.com
    APNS_ENABLED = bool(APNS_KEY_ID and APNS_TEAM_ID and APNS_BUNDLE_ID and APNS_KEY_FILE and os.path.isfile(APNS_KEY_FILE))
    IOS_APP_URL = os.environ.get("IOS_APP_URL", "").strip()  # lien App Store ou TestFlight : active la fenêtre « Télécharger l'app » sur iPhone/iPad
    APPLE_APP_ID = os.environ.get("APPLE_APP_ID", "H9Q849FY93.app.boursico.ios").strip()  # équipe.bundle : passkeys natives (AASA)
    CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "").strip()  # affiché sur /privacy (sinon : lien vers les issues GitHub)
    MAIL_FROM = os.environ.get("MAIL_FROM", "Boursico <no-reply@localhost>")
    EMAIL_BRANDED = os.environ.get("EMAIL_BRANDED", "0").strip() == "1"   # emails HTML avec bannière et liens vers BASE_URL
    # LOCALMODE=yes : poste de dev derrière un proxy TLS (Zscaler) -> certificats non vérifiés pour les cours,
    # et les emails (codes de connexion) sont écrits dans ./tmp/magic_links.log au lieu d'être envoyés par email.
    # Compte de démonstration pour les relecteurs de l'App Store : cette adresse se connecte avec un code fixe
    # (8 chiffres), sans e-mail. Inactif tant que APPLE_DEMO_ACCOUNT n'est pas à True. N'utiliser que pour un compte jetable.
    APPLE_DEMO_ACCOUNT = os.environ.get("APPLE_DEMO_ACCOUNT", "false").strip().lower() in ("true", "yes", "y", "1", "on")
    DEMO_EMAIL = os.environ.get("DEMO_EMAIL", "").strip().lower()
    DEMO_CODE = os.environ.get("DEMO_CODE", "").strip()
    LOCALMODE = os.environ.get("LOCALMODE", "no").strip().lower() in ("yes", "y", "true", "1")
    BACKUP_DIR = str((ROOT / os.environ.get("BACKUP_DIR", "backups")).resolve())
    BACKUP_KEEP = int(os.environ.get("BACKUP_KEEP", "14") or 14)       # nombre de sauvegardes conservées
    BACKUP_HOUR = int(os.environ.get("BACKUP_HOUR", "3") or 3)         # heure locale de la sauvegarde quotidienne
    LOGO_DEV_PK = os.environ.get("LOGO_DEV_PK", "").strip()      # clé publique logo.dev (images)
    LOGO_DEV_SK = os.environ.get("LOGO_DEV_SK", "").strip()      # clé secrète logo.dev (recherche de domaine) : jamais envoyée au navigateur
    LOGO_DIR = str((ROOT / os.environ.get("LOGO_DIR", "instance/logos")).resolve())
    DISABLE_SCHEDULER = os.environ.get("DISABLE_SCHEDULER", "0") == "1"
    TRUSTED_PROXIES = int(os.environ.get("TRUSTED_PROXIES", "0") or 0)

    # Session / cookies
    SESSION_COOKIE_NAME = "finsim_session"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    # Cookies "Secure" dès que l'on n'est pas en LOCALMODE (production). COOKIE_SECURE=0/1 force le choix.
    # Les navigateurs acceptent ces cookies sur http://localhost ; ailleurs, servir le site en HTTPS.
    SESSION_COOKIE_SECURE = (os.environ.get("COOKIE_SECURE", "").strip() == "1") if os.environ.get("COOKIE_SECURE", "").strip() in ("0", "1") else not LOCALMODE
    PERMANENT_SESSION_LIFETIME = 14 * 24 * 3600
    MAX_CONTENT_LENGTH = 64 * 1024
