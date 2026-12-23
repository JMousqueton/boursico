#!/usr/bin/env python3
"""Mise à jour de Boursico (inspiré du update.sh de Yet-Another-Blog).

Étapes : fetch → (sauvegarde de la base + mémorisation du commit actuel) → git pull --ff-only
         → pip install si requirements.txt a changé → redémarrage (sauf --no-restart) → contrôle /healthz
         → retour automatique à l'ancienne version si l'application ne répond pas après la mise à jour.

Usage :
    python3 update.py                   # tire les changements, met à jour les dépendances, redémarre le service puis contrôle la santé
    python3 update.py --check           # vérifie seulement (code de sortie : 0 à jour, 10 mise à jour disponible, 1 erreur)
    python3 update.py --no-restart      # sans redémarrage (à faire à la main ensuite)
    python3 update.py --service finsim            # nom du service systemd (défaut : $FINSIM_SERVICE ou finsim)
    python3 update.py --restart-cmd "supervisorctl restart finsim"
    python3 update.py --stash           # met de côté (git stash) les modifications locales au lieu de refuser
    python3 update.py --force-pip       # réinstalle les dépendances même si requirements.txt n'a pas changé
    python3 update.py --log /var/log/finsim-update.log      # écrit aussi dans un fichier (ou LOG=chemin)

Redémarrage : service systemd s'il existe (sudo ajouté si vous n'êtes pas root), sinon « docker compose up -d --build »
si le projet tourne sous Docker, sinon --restart-cmd. Contrôle de santé : $APP_URL/healthz (URL déduite de GUNICORN_BIND
ou du port 8000 de gunicorn.conf.py ; --url pour la forcer ; --no-health pour le désactiver).
"""
import argparse
import gzip
import hashlib
import os
import shlex
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REQ = ROOT / "requirements.txt"
STAMP = ROOT / "instance" / ".requirements.sha256"   # empreinte des dépendances déjà installées
KEEP_PREUPDATE = 5                                   # sauvegardes « avant mise à jour » conservées
LOG_FILE = None
USE_COLOR = sys.stdout.isatty()
COLORS = {"info": "34", "ok": "32", "warn": "33", "err": "31"}


# ------------------------------------------------------------------ journal
def say(level, msg):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    tag = {"info": "", "ok": "[OK] ", "warn": "[WARN] ", "err": "[ERREUR] "}[level]
    line = f"[{ts}] {tag}{msg}"
    if USE_COLOR:
        print(f"\033[{COLORS[level]}m{line}\033[0m", file=sys.stderr if level == "err" else sys.stdout)
    else:
        print(line, file=sys.stderr if level == "err" else sys.stdout)
    if LOG_FILE:
        try:
            with open(LOG_FILE, "a") as f:
                f.write(line + "\n")
        except OSError:
            pass


log = lambda m: say("info", m)       # noqa: E731
ok = lambda m: say("ok", m)          # noqa: E731
warn = lambda m: say("warn", m)      # noqa: E731


def die(msg, code=1):
    say("err", msg)
    sys.exit(code)


# ------------------------------------------------------------------ utilitaires
def run(*cmd, check=True):
    r = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True)
    if check and r.returncode != 0:
        die(f"{' '.join(cmd)}\n{(r.stderr or r.stdout or '').strip()}")
    return (r.stdout or "").strip()


def req_hash():
    return hashlib.sha256(REQ.read_bytes()).hexdigest() if REQ.exists() else ""


def python_exe():
    for p in (ROOT / ".venv" / "bin" / "python", ROOT / "venv" / "bin" / "python", ROOT / ".venv" / "Scripts" / "python.exe"):
        if p.exists():
            return str(p)
    return sys.executable


def dotenv():
    """Lecture minimale de .env (sans dépendance) ; les variables d'environnement ont priorité."""
    out = {}
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip("'\"")
    out.update({k: v for k, v in os.environ.items() if k in ("DATABASE", "BACKUP_DIR", "GUNICORN_BIND", "PORT", "APP_URL")})
    return out


def with_sudo(cmd):
    if hasattr(os, "geteuid") and os.geteuid() != 0 and shutil.which("sudo"):
        return ["sudo"] + cmd
    return cmd


def pip_install():
    log("pip install -r requirements.txt")
    r = subprocess.run([python_exe(), "-m", "pip", "install", "-r", str(REQ)], cwd=ROOT)
    if r.returncode != 0:
        return False
    STAMP.parent.mkdir(exist_ok=True)
    STAMP.write_text(req_hash())
    ok("dépendances à jour")
    return True


# ------------------------------------------------------------------ sauvegarde avant mise à jour
def backup_db(env):
    """Copie transactionnelle de la base (sûre même si l'app écrit) dans backups/preupdate-*.db.gz."""
    db = (ROOT / env.get("DATABASE", "instance/simfin.db")).resolve()
    if not db.exists():
        warn(f"base introuvable ({db}) : pas de sauvegarde")
        return None
    bdir = (ROOT / env.get("BACKUP_DIR", "backups")).resolve()
    bdir.mkdir(parents=True, exist_ok=True)
    need = db.stat().st_size * 2 + 50 * 1024 * 1024
    if shutil.disk_usage(bdir).free < need:
        die(f"espace disque insuffisant pour la sauvegarde ({need // 1024 // 1024} Mo requis) : mise à jour annulée.")
    tmp = bdir / ".preupdate.tmp"
    dest = bdir / f"preupdate-{datetime.now():%Y%m%d-%H%M%S}.db.gz"
    try:
        src, dst = sqlite3.connect(db, timeout=30), sqlite3.connect(tmp)
        with dst:
            src.backup(dst)
        res = dst.execute("PRAGMA integrity_check").fetchone()[0]
        src.close(); dst.close()
        if res != "ok":
            die(f"la base n'est pas saine (integrity_check : {res}) : mise à jour annulée.")
        with open(tmp, "rb") as fi, gzip.open(dest, "wb") as fo:
            shutil.copyfileobj(fi, fo)
        dest.chmod(0o600)
    finally:
        tmp.unlink(missing_ok=True)
    for old in sorted(bdir.glob("preupdate-*.db.gz"))[:-KEEP_PREUPDATE]:
        old.unlink()
    ok(f"base sauvegardée : {dest}")
    return dest


# ------------------------------------------------------------------ service
def restart_service(service, custom):
    if custom:
        cmd = shlex.split(custom)
    elif shutil.which("systemctl") and subprocess.run(["systemctl", "cat", service + ".service"], capture_output=True).returncode == 0:
        cmd = with_sudo(["systemctl", "restart", service])
    elif (ROOT / "docker-compose.yml").exists() and shutil.which("docker") and \
            subprocess.run(["docker", "compose", "ps", "-q"], cwd=ROOT, capture_output=True, text=True).stdout.strip():
        cmd = ["docker", "compose", "up", "-d", "--build"]
        if subprocess.run(["docker", "compose", "ps"], cwd=ROOT, capture_output=True).returncode != 0:
            cmd = with_sudo(cmd)
    else:
        warn(f"aucun service « {service} » (systemd) ni conteneur Docker trouvé : redémarrez à la main, ou utilisez --service / --restart-cmd.")
        return False
    log("→ " + " ".join(cmd))
    if subprocess.run(cmd, cwd=ROOT).returncode != 0:
        say("err", "le redémarrage a échoué.")
        return False
    ok("service redémarré")
    return True


def health_url(env, forced):
    if forced or env.get("APP_URL"):
        base = (forced or env["APP_URL"]).rstrip("/")
        if base.endswith("/healthz"):  # on tolère --url http://…/healthz
            base = base[:-len("/healthz")]
    else:
        # même valeur par défaut que gunicorn.conf.py (127.0.0.1:8000) ; PORT sert au serveur de développement
        bind = env.get("GUNICORN_BIND") or "127.0.0.1:8000"
        port = bind.rsplit(":", 1)[-1]
        if not port.isdigit():  # socket unix : pas de port TCP à interroger, on retombe sur le port par défaut
            port = env.get("PORT", "8000")
        base = f"http://127.0.0.1:{port}"
    return base + "/healthz"


def health_check(url, wait=40):
    """Interroge /healthz jusqu'à obtenir HTTP 200 (le temps que gunicorn démarre)."""
    log(f"contrôle de santé : {url}")
    end, last = time.time() + wait, "pas de réponse"
    time.sleep(2)
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                if r.status == 200:
                    ok(f"l'application répond (HTTP {r.status})")
                    return True
                last = f"HTTP {r.status}"
        except Exception as e:  # noqa: BLE001
            last = type(e).__name__
        time.sleep(2)
    say("err", f"l'application ne répond pas ({last}) après {wait} s.")
    return False


# ------------------------------------------------------------------ principal
def main():
    global LOG_FILE
    ap = argparse.ArgumentParser(description="Met à jour Boursico (git pull + pip + redémarrage + contrôle de santé).")
    ap.add_argument("--check", action="store_true", help="vérifie seulement, ne modifie rien (sortie 10 si une mise à jour existe)")
    ap.add_argument("--restart", action="store_true", help=argparse.SUPPRESS)  # conservé : redémarrer est maintenant le défaut
    ap.add_argument("--no-restart", action="store_true", help="ne redémarre pas le service (par défaut il l'est si le code ou les dépendances ont changé)")
    ap.add_argument("--service", default=os.environ.get("FINSIM_SERVICE", "finsim"), help="nom du service systemd (défaut : finsim)")
    ap.add_argument("--restart-cmd", help="commande de redémarrage personnalisée")
    ap.add_argument("--stash", action="store_true", help="met de côté les modifications locales (git stash) au lieu de refuser")
    ap.add_argument("--force-pip", action="store_true", help="réinstalle les dépendances quoi qu'il arrive")
    ap.add_argument("--no-backup", action="store_true", help="ne sauvegarde pas la base avant la mise à jour")
    ap.add_argument("--no-health", action="store_true", help="pas de contrôle de santé ni de retour arrière après le redémarrage")
    ap.add_argument("--url", help="URL de base pour le contrôle de santé (défaut : déduite de GUNICORN_BIND, sinon http://127.0.0.1:8000)")
    ap.add_argument("--log", default=os.environ.get("LOG"), help="fichier de journal (aussi via la variable LOG)")
    a = ap.parse_args()
    a.restart = not a.no_restart  # le redémarrage est le comportement par défaut ; --restart reste accepté
    LOG_FILE = a.log if a.log and a.log.upper() not in ("FALSE", "0", "NO") else None
    env = dotenv()

    if run("git", "rev-parse", "--is-inside-work-tree", check=False) != "true":
        die("ce dossier n'est pas un dépôt git.")
    branch = run("git", "rev-parse", "--abbrev-ref", "HEAD")
    upstream = run("git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", check=False)
    if not upstream:
        die(f"la branche « {branch} » ne suit aucune branche distante (git push -u origin {branch}).")

    log(f"recherche de mises à jour ({upstream})…")
    run("git", "fetch", "--quiet")
    old = run("git", "rev-parse", "HEAD")
    behind = int(run("git", "rev-list", "--count", f"HEAD..{upstream}"))
    ahead = int(run("git", "rev-list", "--count", f"{upstream}..HEAD"))
    dirty = bool(run("git", "status", "--porcelain", "--untracked-files=no"))
    installed = STAMP.read_text().strip() if STAMP.exists() else ""

    if behind:
        remote = run("git", "rev-parse", upstream)
        log(f"mise à jour disponible (local {old[:7]} → distant {remote[:7]}, {behind} commit(s)) :")
        print(run("git", "log", "--oneline", f"HEAD..{upstream}"))
        changed = run("git", "diff", "--name-only", f"HEAD..{upstream}").splitlines()
        log("requirements.txt " + ("modifié" if "requirements.txt" in changed else "inchangé"))
    else:
        ok(f"code déjà à jour (commit {old[:7]})" + (f", {ahead} commit(s) local/locaux non poussé(s)" if ahead else ""))

    if a.check:
        if installed != req_hash():
            warn("les dépendances installées ne correspondent pas à requirements.txt (lancez update.py)")
        sys.exit(10 if behind else 0)

    stashed = False
    if behind:
        if dirty:
            if not a.stash:
                die("modifications locales non commitées : commitez-les, ou relancez avec --stash (git stash).")
            msg = f"update.py avant mise à jour {datetime.now():%Y-%m-%d %H:%M:%S}"
            run("git", "stash", "push", "-m", msg)
            stashed = True
            warn(f"modifications locales mises de côté : « git stash pop » pour les récupérer ({msg})")
        if not a.no_backup:
            backup_db(env)
        log("git pull --ff-only")
        r = subprocess.run(["git", "pull", "--ff-only", "--quiet"], cwd=ROOT, text=True, capture_output=True)
        if r.returncode != 0:
            die(f"pull impossible en avance rapide (historique divergent ?) :\n{(r.stderr or r.stdout).strip()}")
        ok(f"code mis à jour : {run('git', 'rev-parse', '--short', 'HEAD')}")

    pip_ran = a.force_pip or installed != req_hash()
    if pip_ran:
        if not pip_install():
            die("pip a échoué : les dépendances ne sont pas à jour." + (" Retour au code précédent : git reset --hard " + old[:7] if behind else ""))
    else:
        ok("requirements.txt inchangé : pip non relancé")

    if not (behind or pip_ran):
        if a.restart:
            ok("rien n'a changé : pas de redémarrage")
        return

    if not a.restart:
        log("redémarrez maintenant l'application pour appliquer la mise à jour (--no-restart était demandé).")
        return

    healthy = restart_service(a.service, a.restart_cmd)
    url = health_url(env, a.url)
    if healthy and not a.no_health:
        healthy = health_check(url)
    if healthy:
        ok("mise à jour terminée")
        return

    # --- échec : retour à la version précédente
    if behind and not a.no_health:
        say("err", f"échec après la mise à jour : retour au commit {old[:7]}…")
        run("git", "reset", "--hard", old)
        if installed != req_hash() or pip_ran:
            pip_install()
        restart_service(a.service, a.restart_cmd)
        if health_check(url):
            warn("ancienne version rétablie et opérationnelle ; la mise à jour a été annulée.")
        else:
            say("err", "l'application ne répond toujours pas : intervention manuelle nécessaire.")
        if stashed:
            warn("vos modifications locales sont toujours dans « git stash list ».")
    sys.exit(1)


if __name__ == "__main__":
    main()
