"""Ligues privées : groupes d'amis / de collègues avec un classement dédié, accessibles par code d'invitation."""
import re
import secrets
import time

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for

from . import features, game
from .db import audit, get_db, tx
from .i18n import t
from .security import check_csrf, client_ip, limit, login_required

bp = Blueprint("leagues", __name__, url_prefix="/leagues")

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"   # sans O/0/I/1/L : code facile à dicter
MAX_OWNED, MAX_JOINED, MAX_MEMBERS = 5, 10, 100


def _new_code(db):
    while True:
        code = "".join(secrets.choice(ALPHABET) for _ in range(8))
        if not db.execute("SELECT 1 FROM leagues WHERE code=?", (code,)).fetchone():
            return code


def _member(db, lid, uid):
    return db.execute("SELECT 1 FROM league_members WHERE league_id=? AND user_id=?", (lid, uid)).fetchone()


@bp.route("/")
@login_required
def index():
    db = get_db()
    mine = db.execute(
        "SELECT l.*, (SELECT COUNT(*) FROM league_members m WHERE m.league_id=l.id) AS n FROM leagues l "
        "JOIN league_members me ON me.league_id=l.id AND me.user_id=? ORDER BY l.name COLLATE NOCASE", (g.user["id"],)).fetchall()
    return render_template("leagues.html", leagues=mine)


@bp.post("/create")
@login_required
@limit("league_create", 10, 3600)
def create():
    check_csrf()
    db = get_db()
    name = " ".join((request.form.get("name") or "").split())
    if not re.fullmatch(r"[\w .\-']{3,30}", name):
        flash(t("Nom de ligue : 3 à 30 caractères (lettres, chiffres, espace, _ . - ')."), "error")
    elif db.execute("SELECT COUNT(*) FROM leagues WHERE owner_id=?", (g.user["id"],)).fetchone()[0] >= MAX_OWNED:
        flash(t("Vous avez atteint le maximum de {n} ligues créées.", n=MAX_OWNED), "error")
    else:
        with tx(db):
            lid = db.execute("INSERT INTO leagues(name,code,owner_id,created_at) VALUES (?,?,?,?)",
                             (name, _new_code(db), g.user["id"], int(time.time()))).lastrowid
            db.execute("INSERT INTO league_members VALUES (?,?,?)", (lid, g.user["id"], int(time.time())))
        audit(db, "league.created", g.user["id"], client_ip(), name)
        flash(t("Ligue créée : partagez le code d'invitation pour inviter des joueurs."), "success")
        return redirect(url_for("leagues.show", lid=lid))
    return redirect(url_for("leagues.index"))


@bp.post("/join")
@login_required
@limit("league_join", 10, 600)   # le code est un secret : on limite les essais
def join():
    check_csrf()
    db = get_db()
    code = re.sub(r"[^A-Z0-9]", "", (request.form.get("code") or "").upper())[:12]
    lg = db.execute("SELECT * FROM leagues WHERE code=?", (code,)).fetchone() if code else None
    if not lg:
        flash(t("Code d'invitation invalide."), "error")
    elif _member(db, lg["id"], g.user["id"]):
        return redirect(url_for("leagues.show", lid=lg["id"]))
    elif db.execute("SELECT COUNT(*) FROM league_members WHERE user_id=?", (g.user["id"],)).fetchone()[0] >= MAX_JOINED:
        flash(t("Vous avez atteint le maximum de {n} ligues.", n=MAX_JOINED), "error")
    elif db.execute("SELECT COUNT(*) FROM league_members WHERE league_id=?", (lg["id"],)).fetchone()[0] >= MAX_MEMBERS:
        flash(t("Cette ligue est complète."), "error")
    else:
        db.execute("INSERT INTO league_members VALUES (?,?,?)", (lg["id"], g.user["id"], int(time.time())))
        audit(db, "league.joined", g.user["id"], client_ip(), lg["name"])
        flash(t("Vous avez rejoint la ligue {n}.", n=lg["name"]), "success")
        return redirect(url_for("leagues.show", lid=lg["id"]))
    return redirect(url_for("leagues.index"))


@bp.route("/<int:lid>")
@login_required
def show(lid):
    db = get_db()
    lg = db.execute("SELECT * FROM leagues WHERE id=?", (lid,)).fetchone()
    if not lg or not _member(db, lid, g.user["id"]):
        abort(404)   # une ligue privée n'est visible que de ses membres
    period = request.args.get("period", "overall")
    ids = {r[0] for r in db.execute("SELECT user_id FROM league_members WHERE league_id=?", (lid,))}
    if period in ("week", "month"):
        rows = features.period_leaderboard(db, current_app.config["TIMEZONE"], period, 0)
    else:
        period = "overall"
        rows = game.overall_leaderboard(db, 0)
    rows = [r for r in rows if r["user"]["id"] in ids]
    for i, r in enumerate(rows, 1):   # rang propre à la ligue
        r["rank"] = i
    return render_template("league.html", lg=lg, rows=rows, period=period, n=len(ids), is_owner=lg["owner_id"] == g.user["id"])


@bp.post("/<int:lid>/leave")
@login_required
def leave(lid):
    check_csrf()
    db = get_db()
    lg = db.execute("SELECT * FROM leagues WHERE id=?", (lid,)).fetchone()
    if lg and lg["owner_id"] == g.user["id"]:
        flash(t("Le créateur ne peut pas quitter sa ligue : supprimez-la."), "error")
        return redirect(url_for("leagues.show", lid=lid))
    db.execute("DELETE FROM league_members WHERE league_id=? AND user_id=?", (lid, g.user["id"]))
    flash(t("Vous avez quitté la ligue."), "success")
    return redirect(url_for("leagues.index"))


@bp.post("/<int:lid>/delete")
@login_required
def delete(lid):
    check_csrf()
    db = get_db()
    if db.execute("DELETE FROM leagues WHERE id=? AND owner_id=?", (lid, g.user["id"])).rowcount:
        audit(db, "league.deleted", g.user["id"], client_ip(), str(lid))
        flash(t("Ligue supprimée."), "success")
    return redirect(url_for("leagues.index"))


@bp.post("/<int:lid>/kick/<int:uid>")
@login_required
def kick(lid, uid):
    check_csrf()
    db = get_db()
    if db.execute("SELECT 1 FROM leagues WHERE id=? AND owner_id=?", (lid, g.user["id"])).fetchone() and uid != g.user["id"]:
        db.execute("DELETE FROM league_members WHERE league_id=? AND user_id=?", (lid, uid))
        flash(t("Joueur retiré de la ligue."), "success")
    return redirect(url_for("leagues.show", lid=lid))
