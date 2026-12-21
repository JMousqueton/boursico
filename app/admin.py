import time

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for, g

from . import game, market
from .i18n import t
from .db import audit, connect, get_db, get_setting, set_setting
from .market import MARKETS
from .security import admin_required, check_csrf, client_ip, is_admin_email

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/")
@admin_required
def dashboard():
    db = get_db()
    now = int(time.time())
    one = lambda q, *a: db.execute(q, a).fetchone()[0]  # noqa: E731
    stats = {
        "users": one("SELECT COUNT(*) FROM users"),
        "active_24h": one("SELECT COUNT(*) FROM users WHERE last_login>?", now - 86400),
        "trades_24h": one("SELECT COUNT(*) FROM transactions WHERE ts>?", now - 86400),
        "assets": one("SELECT COUNT(*) FROM assets WHERE enabled=1"),
        "stale": one("SELECT COUNT(*) FROM assets WHERE enabled=1 AND (last_update IS NULL OR last_update<?)", now - float(get_setting(db, "stale_hours")) * 3600),
        "volume_24h": one("SELECT COALESCE(SUM(quantity*price_eur),0) FROM transactions WHERE ts>?", now - 86400),
        "failed_logins": one("SELECT COUNT(*) FROM audit_log WHERE action LIKE 'login.%failed' AND ts>?", now - 86400),
        "db_mb": round(__import__("os").path.getsize(current_app.config["DATABASE"]) / 1e6, 2),
    }
    jobs = db.execute("SELECT * FROM job_runs ORDER BY id DESC LIMIT 15").fetchall()
    logs = db.execute("SELECT l.*, u.email FROM audit_log l LEFT JOIN users u ON u.id=l.user_id "
                      "ORDER BY l.id DESC LIMIT 40").fetchall()
    from . import backup
    return render_template("admin/dashboard.html", stats=stats, jobs=jobs, logs=logs,
                           backups=backup.list_backups(current_app.config["BACKUP_DIR"])[:8],
                           provider=current_app.config["MARKET_PROVIDER"])


@bp.get("/api/metrics")
@admin_required
def api_metrics():
    """Séries journalières (30 jours) : inscriptions, joueurs actifs, ordres, volume et frais."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    from flask import jsonify
    from .tz import display_tz
    tz = display_tz()
    db = get_db()
    today = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    days = [today - timedelta(days=i) for i in range(29, -1, -1)]
    start = int(days[0].timestamp())
    key = lambda ts: datetime.fromtimestamp(ts, tz).strftime("%Y-%m-%d")  # noqa: E731
    signups, active, orders, volume, fees = {}, {}, {}, {}, {}
    for r in db.execute("SELECT created_at FROM users WHERE created_at>=?", (start,)):
        signups[key(r[0])] = signups.get(key(r[0]), 0) + 1
    for r in db.execute("SELECT ts,user_id,quantity*price_eur AS vol,fee_eur FROM transactions WHERE ts>=?", (start,)):
        k = key(r["ts"])
        active.setdefault(k, set()).add(r["user_id"])
        orders[k] = orders.get(k, 0) + 1
        volume[k] = volume.get(k, 0.0) + r["vol"]
        fees[k] = fees.get(k, 0.0) + r["fee_eur"]
    before = db.execute("SELECT COUNT(*) FROM users WHERE created_at<?", (start,)).fetchone()[0]
    labels = [d.strftime("%Y-%m-%d") for d in days]
    players, run = [], before
    for k in labels:
        run += signups.get(k, 0)
        players.append(run)
    return jsonify(labels=labels, signups=[signups.get(k, 0) for k in labels], players=players,
                   active=[len(active.get(k, ())) for k in labels], orders=[orders.get(k, 0) for k in labels],
                   volume=[round(volume.get(k, 0.0), 2) for k in labels], fees=[round(fees.get(k, 0.0), 2) for k in labels])


@bp.post("/jobs/<name>")
@admin_required
def run_job(name):
    check_csrf()
    app = current_app._get_current_object()
    if name == "update":
        market.hourly_update(app)
    elif name == "ranking":
        market.daily_ranking(app)
    elif name == "backup":
        from . import backup
        backup.run_backup_job(app)
    else:
        abort(404)
    audit(get_db(), f"admin.job.{name}", g.user["id"], client_ip())
    flash(t("Tâche exécutée."), "success")
    return redirect(url_for("admin.dashboard"))


@bp.route("/settings", methods=["GET", "POST"])
@admin_required
def settings():
    db = get_db()
    if request.method == "POST":
        check_csrf()
        try:
            cash = float(request.form["starting_cash"])
            fee = float(request.form["fee_pct"])
            hour = int(request.form["ranking_hour"])
            size = int(request.form["leaderboard_size"])
            stale = float(request.form["stale_hours"])
            spread = float(request.form["spread_pct"])
            fxfee = float(request.form["fx_fee_pct"])
            assert 0 <= spread <= 5 and 0 <= fxfee <= 5
            assert 100 <= cash <= 1e9 and 0 <= fee <= 10 and 0 <= hour <= 23 and 5 <= size <= 500 and 1 <= stale <= 72
        except (ValueError, KeyError, AssertionError):
            flash(t("Valeurs invalides."), "error")
            return redirect(url_for("admin.settings"))
        for k, v in dict(starting_cash=cash, fee_pct=fee, ranking_hour=hour, leaderboard_size=size, stale_hours=stale, spread_pct=spread, fx_fee_pct=fxfee,
                         enforce_market_hours=1 if request.form.get("enforce_market_hours") else 0,
                         signup_open=1 if request.form.get("signup_open") else 0).items():
            set_setting(db, k, v)
        sched = current_app.extensions.get("scheduler")
        if sched:
            sched.reschedule_job("daily_ranking", trigger="cron", hour=hour, minute=0,
                                 timezone=current_app.config["TIMEZONE"])
        audit(db, "admin.settings", g.user["id"], client_ip())
        flash(t("Paramètres enregistrés (le capital initial s'applique aux nouveaux joueurs)."), "success")
        return redirect(url_for("admin.settings"))
    s = {k: get_setting(db, k) for k in ("starting_cash", "fee_pct", "ranking_hour", "leaderboard_size", "signup_open", "stale_hours", "enforce_market_hours", "spread_pct", "fx_fee_pct")}
    return render_template("admin/settings.html", s=s)


@bp.route("/users")
@admin_required
def users():
    db = get_db()
    rows = []
    for u in db.execute("SELECT * FROM users").fetchall():
        s = game.summary(db, u)
        rows.append({"u": u, "total": s["total"], "pnl_pct": s["pnl_pct"], "admin": is_admin_email(u["email"]),
                     "passkeys": db.execute("SELECT COUNT(*) FROM credentials WHERE user_id=?", (u["id"],)).fetchone()[0]})
    keys = {"created": lambda r: r["u"]["created_at"], "email": lambda r: r["u"]["email"].lower(),
            "profile": lambda r: pub_name_key(r["u"]), "total": lambda r: r["total"], "pnl": lambda r: r["pnl_pct"],
            "passkeys": lambda r: r["passkeys"], "login": lambda r: r["u"]["last_login"] or 0,
            "status": lambda r: (r["u"]["is_active"], r["admin"])}
    sort = request.args.get("sort", "created")
    if sort not in keys:
        sort = "created"
    desc = request.args.get("dir", "asc" if sort in ("email", "profile") else "desc") == "desc"
    rows.sort(key=keys[sort], reverse=desc)
    return render_template("admin/users.html", rows=rows, sort=sort, desc=desc)


def pub_name_key(u):
    return game.public_name(u).lower()


@bp.post("/users/<int:uid>/<action>")
@admin_required
def user_action(uid, action):
    check_csrf()
    db = get_db()
    u = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not u or action not in ("toggle", "reset", "delete"):
        abort(404)
    if uid == g.user["id"] and action in ("toggle", "delete"):
        flash(t("Vous ne pouvez pas agir sur votre propre compte."), "error")
    elif action == "toggle":
        db.execute("UPDATE users SET is_active=1-is_active WHERE id=?", (uid,))
        flash(t("Statut modifié."), "success")
    elif action == "reset":
        game.reset_player(db, uid)
        flash(t("Portefeuille réinitialisé."), "success")
    else:
        db.execute("DELETE FROM transactions WHERE user_id=?", (uid,))
        db.execute("DELETE FROM users WHERE id=?", (uid,))
        flash(t("Joueur supprimé."), "success")
    audit(db, f"admin.user.{action}", g.user["id"], client_ip(), u["email"])
    return redirect(url_for("admin.users"))


@bp.route("/assets", methods=["GET", "POST"])
@admin_required
def assets():
    db = get_db()
    if request.method == "POST":
        check_csrf()
        f = request.form
        if f.get("action") == "add":
            sym, name = f.get("symbol", "").strip().upper(), f.get("name", "").strip()
            mk, cur = f.get("market"), f.get("currency", "").strip().upper()
            if sym and name and mk in MARKETS and cur.isalpha() and 2 <= len(cur) <= 4:
                db.execute("INSERT OR IGNORE INTO assets(symbol,name,market,kind,currency) VALUES (?,?,?,?,?)",
                           (sym[:20], name[:60], mk, "crypto" if mk == "CRYPTO" else "stock", cur))
                flash(t("Actif ajouté (cours au prochain cycle ou via « Mettre à jour »)."), "success")
            else:
                flash(t("Données invalides."), "error")
        elif f.get("action") == "toggle":
            db.execute("UPDATE assets SET enabled=1-enabled WHERE id=?", (f.get("id", type=int),))
        return redirect(url_for("admin.assets"))
    rows = db.execute("SELECT * FROM assets ORDER BY market, name").fetchall()
    return render_template("admin/assets.html", rows=rows, markets=MARKETS)
