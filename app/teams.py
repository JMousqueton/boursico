"""Équipes : un joueur appartient à une seule équipe ; le classement des équipes compare la performance moyenne de leurs membres."""
import re
import secrets
import time

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for

from . import features, game
from .db import audit, get_db, tx
from .i18n import t
from .security import check_csrf, client_ip, limit, login_required

bp = Blueprint("teams", __name__, url_prefix="/teams")

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
MAX_MEMBERS = 20


def _new_code(db):
    while True:
        code = "".join(secrets.choice(ALPHABET) for _ in range(8))
        if not db.execute("SELECT 1 FROM teams WHERE code=?", (code,)).fetchone():
            return code


def my_team(db):
    if not g.user:
        return None
    return db.execute("SELECT t.* FROM teams t JOIN team_members m ON m.team_id=t.id WHERE m.user_id=?",
                      (g.user["id"],)).fetchone()


def _player_rows(db, period):
    if period in ("week", "month"):
        return features.period_leaderboard(db, current_app.config["TIMEZONE"], period, 0)
    return game.overall_leaderboard(db, 0)


def team_board(db, period="overall"):
    """Score d'une équipe = performance moyenne de ses membres (équitable quelle que soit la taille)."""
    by_user = {r["user"]["id"]: r for r in _player_rows(db, period)}
    members = {}
    for r in db.execute("SELECT team_id, user_id FROM team_members"):
        if r["user_id"] in by_user:
            members.setdefault(r["team_id"], []).append(by_user[r["user_id"]])
    out = []
    for tm in db.execute("SELECT * FROM teams").fetchall():
        ms = members.get(tm["id"], [])
        if not ms:
            continue
        out.append({"team": tm, "n": len(ms), "total": sum(m["total"] for m in ms),
                    "pnl_pct": sum(m["pnl_pct"] for m in ms) / len(ms),
                    "best": max(ms, key=lambda m: m["pnl_pct"])})
    out.sort(key=lambda r: r["pnl_pct"], reverse=True)
    for i, r in enumerate(out, 1):
        r["rank"] = i
    return out


@bp.route("/")
def index():
    db = get_db()
    period = request.args.get("period", "overall")
    if period not in ("overall", "week", "month"):
        period = "overall"
    return render_template("teams.html", rows=team_board(db, period), period=period, mine=my_team(db))


@bp.post("/create")
@login_required
@limit("team_create", 5, 3600)
def create():
    check_csrf()
    db = get_db()
    name = " ".join((request.form.get("name") or "").split())
    if my_team(db):
        flash(t("Vous êtes déjà dans une équipe : quittez-la d'abord."), "error")
    elif not re.fullmatch(r"[\w .\-']{3,30}", name):
        flash(t("Nom d'équipe : 3 à 30 caractères (lettres, chiffres, espace, _ . - ')."), "error")
    elif db.execute("SELECT 1 FROM teams WHERE name=?", (name,)).fetchone():
        flash(t("Ce nom d'équipe est déjà pris."), "error")
    else:
        now = int(time.time())
        with tx(db):
            tid = db.execute("INSERT INTO teams(name,code,leader_id,created_at) VALUES (?,?,?,?)",
                             (name, _new_code(db), g.user["id"], now)).lastrowid
            db.execute("INSERT INTO team_members VALUES (?,?,?)", (g.user["id"], tid, now))
        audit(db, "team.created", g.user["id"], client_ip(), name)
        flash(t("Équipe créée : partagez le code d'invitation pour recruter."), "success")
        return redirect(url_for("teams.show", tid=tid))
    return redirect(url_for("teams.index"))


@bp.post("/join")
@login_required
@limit("team_join", 10, 600)
def join():
    check_csrf()
    db = get_db()
    code = re.sub(r"[^A-Z0-9]", "", (request.form.get("code") or "").upper())[:12]
    tm = db.execute("SELECT * FROM teams WHERE code=?", (code,)).fetchone() if code else None
    if my_team(db):
        flash(t("Vous êtes déjà dans une équipe : quittez-la d'abord."), "error")
    elif not tm:
        flash(t("Code d'invitation invalide."), "error")
    elif db.execute("SELECT COUNT(*) FROM team_members WHERE team_id=?", (tm["id"],)).fetchone()[0] >= MAX_MEMBERS:
        flash(t("Cette équipe est complète."), "error")
    else:
        db.execute("INSERT INTO team_members VALUES (?,?,?)", (g.user["id"], tm["id"], int(time.time())))
        audit(db, "team.joined", g.user["id"], client_ip(), tm["name"])
        flash(t("Vous avez rejoint l'équipe {n}.", n=tm["name"]), "success")
        return redirect(url_for("teams.show", tid=tm["id"]))
    return redirect(url_for("teams.index"))


@bp.route("/<int:tid>")
def show(tid):
    db = get_db()
    tm = db.execute("SELECT * FROM teams WHERE id=?", (tid,)).fetchone()
    if not tm:
        abort(404)
    period = request.args.get("period", "overall")
    if period not in ("overall", "week", "month"):
        period = "overall"
    ids = {r[0] for r in db.execute("SELECT user_id FROM team_members WHERE team_id=?", (tid,))}
    rows = [r for r in _player_rows(db, period) if r["user"]["id"] in ids]
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    board = {r["team"]["id"]: r for r in team_board(db, period)}.get(tid)
    me = bool(g.user and g.user["id"] in ids)
    return render_template("team.html", tm=tm, rows=rows, period=period, n=len(ids), board=board,
                           is_member=me, is_leader=bool(g.user and tm["leader_id"] == g.user["id"]))


@bp.post("/<int:tid>/leave")
@login_required
def leave(tid):
    check_csrf()
    db = get_db()
    tm = db.execute("SELECT * FROM teams WHERE id=?", (tid,)).fetchone()
    if tm and tm["leader_id"] == g.user["id"]:
        flash(t("Le chef ne peut pas quitter son équipe : dissolvez-la."), "error")
        return redirect(url_for("teams.show", tid=tid))
    db.execute("DELETE FROM team_members WHERE team_id=? AND user_id=?", (tid, g.user["id"]))
    flash(t("Vous avez quitté l'équipe."), "success")
    return redirect(url_for("teams.index"))


@bp.post("/<int:tid>/delete")
@login_required
def delete(tid):
    check_csrf()
    db = get_db()
    if db.execute("DELETE FROM teams WHERE id=? AND leader_id=?", (tid, g.user["id"])).rowcount:
        audit(db, "team.deleted", g.user["id"], client_ip(), str(tid))
        flash(t("Équipe dissoute."), "success")
    return redirect(url_for("teams.index"))


@bp.post("/<int:tid>/kick/<int:uid>")
@login_required
def kick(tid, uid):
    check_csrf()
    db = get_db()
    if db.execute("SELECT 1 FROM teams WHERE id=? AND leader_id=?", (tid, g.user["id"])).fetchone() and uid != g.user["id"]:
        db.execute("DELETE FROM team_members WHERE team_id=? AND user_id=?", (tid, uid))
        flash(t("Joueur retiré de l'équipe."), "success")
    return redirect(url_for("teams.show", tid=tid))
