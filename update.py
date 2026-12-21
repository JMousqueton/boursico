#!/usr/bin/env python3
"""Mise à jour de FinSim : vérifie s'il y a du nouveau sur le dépôt, tire les changements (git pull --ff-only)
et réinstalle les dépendances (pip) uniquement si requirements.txt a changé.

Usage :
    python3 update.py            # tire les changements et met à jour les dépendances si nécessaire
    python3 update.py --check    # vérifie seulement s'il y a des mises à jour (ne modifie rien)
    python3 update.py --force-pip   # réinstalle les dépendances même si requirements.txt n'a pas changé

L'application n'est pas redémarrée : faites-le ensuite (systemctl restart …, docker compose up -d --build, etc.).
Les migrations de la base sont appliquées automatiquement au démarrage.
"""
import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REQ = ROOT / "requirements.txt"
STAMP = ROOT / "instance" / ".requirements.sha256"   # empreinte des dépendances déjà installées


def run(*cmd, check=True, capture=True):
    r = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=capture)
    if check and r.returncode != 0:
        sys.exit(f"✗ {' '.join(cmd)}\n{(r.stderr or r.stdout or '').strip()}")
    return (r.stdout or "").strip()


def req_hash():
    return hashlib.sha256(REQ.read_bytes()).hexdigest() if REQ.exists() else ""


def python_exe():
    """Interpréteur du venv du projet s'il existe, sinon celui qui exécute ce script."""
    for p in (ROOT / ".venv" / "bin" / "python", ROOT / ".venv" / "Scripts" / "python.exe"):
        if p.exists():
            return str(p)
    return sys.executable


def pip_install():
    print("→ pip install -r requirements.txt")
    r = subprocess.run([python_exe(), "-m", "pip", "install", "-r", str(REQ)], cwd=ROOT)
    if r.returncode != 0:
        sys.exit("✗ pip a échoué : les dépendances ne sont pas à jour.")
    STAMP.parent.mkdir(exist_ok=True)
    STAMP.write_text(req_hash())
    print("✓ dépendances à jour")


def main():
    ap = argparse.ArgumentParser(description="Met à jour FinSim (git pull + pip si requirements.txt a changé).")
    ap.add_argument("--check", action="store_true", help="vérifie seulement, ne modifie rien")
    ap.add_argument("--force-pip", action="store_true", help="réinstalle les dépendances quoi qu'il arrive")
    a = ap.parse_args()

    if run("git", "rev-parse", "--is-inside-work-tree", check=False) != "true":
        sys.exit("✗ ce dossier n'est pas un dépôt git.")
    branch = run("git", "rev-parse", "--abbrev-ref", "HEAD")
    upstream = run("git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", check=False)
    if not upstream:
        sys.exit(f"✗ la branche '{branch}' ne suit aucune branche distante (git push -u origin {branch}).")

    print(f"→ git fetch ({upstream})")
    run("git", "fetch", "--quiet")
    behind = int(run("git", "rev-list", "--count", f"HEAD..{upstream}"))
    ahead = int(run("git", "rev-list", "--count", f"{upstream}..HEAD"))
    dirty = bool(run("git", "status", "--porcelain", "--untracked-files=no"))

    if behind:
        print(f"• {behind} nouveau(x) commit(s) disponible(s) :")
        print(run("git", "log", "--oneline", f"HEAD..{upstream}"))
        changed = run("git", "diff", "--name-only", f"HEAD..{upstream}").splitlines()
        print("• requirements.txt " + ("modifié" if "requirements.txt" in changed else "inchangé"))
    else:
        print("✓ code déjà à jour" + (f" ({ahead} commit(s) local/locaux non poussé(s))" if ahead else ""))

    if a.check:
        installed = STAMP.read_text().strip() if STAMP.exists() else ""
        if installed != req_hash():
            print("• les dépendances installées ne correspondent pas à requirements.txt (lancez update.py)")
        sys.exit(1 if behind else 0)   # code 1 = mise à jour disponible

    if behind:
        if dirty:
            sys.exit("✗ modifications locales non commitées : commitez-les ou faites un 'git stash' avant la mise à jour.")
        print("→ git pull --ff-only")
        out = run("git", "pull", "--ff-only", check=False)
        if "Already up to date" not in out and run("git", "rev-list", "--count", f"HEAD..{upstream}") != "0":
            sys.exit("✗ pull impossible en avance rapide (historique divergent) : résolvez-le à la main.")
        print("✓ code mis à jour")

    installed = STAMP.read_text().strip() if STAMP.exists() else ""
    if a.force_pip or installed != req_hash():
        pip_install()
    else:
        print("✓ requirements.txt inchangé : pip non relancé")

    if behind:
        print("\nRedémarrez maintenant l'application pour appliquer la mise à jour.")


if __name__ == "__main__":
    main()
