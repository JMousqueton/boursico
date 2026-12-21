"""Sauvegarde de la base SQLite : copie cohérente à chaud (API backup), compressée, avec rotation.

Usage manuel / cron :  .venv/bin/python -m app.backup
"""
import gzip
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path


def make_backup(db_path, backup_dir, keep=14):
    d = Path(backup_dir)
    d.mkdir(parents=True, exist_ok=True)
    d.chmod(0o700)
    name = f"finsim-{datetime.now():%Y%m%d-%H%M%S}.db.gz"
    dest = d / name
    fd, tmp = tempfile.mkstemp(suffix=".db", dir=d)
    os.close(fd)
    try:
        src = sqlite3.connect(db_path, timeout=30)
        dst = sqlite3.connect(tmp)
        with dst:
            src.backup(dst)           # copie transactionnelle : sûre même pendant les écritures
        ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
        dst.close(); src.close()
        if ok != "ok":
            raise RuntimeError(f"integrity_check: {ok}")
        with open(tmp, "rb") as f_in, gzip.open(dest, "wb", compresslevel=6) as f_out:
            shutil.copyfileobj(f_in, f_out)
        dest.chmod(0o600)
    finally:
        Path(tmp).unlink(missing_ok=True)
    for old in sorted(d.glob("finsim-*.db.gz"))[:-keep]:
        old.unlink()
    return dest


def list_backups(backup_dir):
    d = Path(backup_dir)
    if not d.is_dir():
        return []
    return [{"name": p.name, "size": p.stat().st_size, "ts": int(p.stat().st_mtime)}
            for p in sorted(d.glob("finsim-*.db.gz"), reverse=True)]


def run_backup_job(app):
    """Tâche planifiée (journalisée dans job_runs)."""
    from .db import connect, job_lock
    from .market import run_job
    db = connect(app.config["DATABASE"])
    try:
        def job(_db):
            p = make_backup(app.config["DATABASE"], app.config["BACKUP_DIR"], app.config["BACKUP_KEEP"])
            return f"{p.name} ({p.stat().st_size // 1024} Ko)"
        with job_lock(db, "backup") as got:
            if got:
                run_job(db, "sauvegarde", job)
    finally:
        db.close()


if __name__ == "__main__":
    from .config import Config
    p = make_backup(Config.DATABASE, Config.BACKUP_DIR, Config.BACKUP_KEEP)
    print(f"Sauvegarde créée : {p}")
