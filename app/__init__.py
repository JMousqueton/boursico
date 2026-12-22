import logging
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import Flask, g, render_template
from werkzeug.middleware.proxy_fix import ProxyFix

from . import admin, api_v1, auth, backup, db as dbm, i18n, leagues, logos, market, push, security, teams, tz as tzmod, views
from .config import Config
from . import game
from .game import public_name


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if config:
        app.config.update(config)
    logging.basicConfig(level=logging.INFO)
    if app.config["TRUSTED_PROXIES"]:
        n = app.config["TRUSTED_PROXIES"]
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=n, x_proto=n, x_host=n)

    if app.config["SESSION_COOKIE_SECURE"] and app.config["ORIGIN"].startswith("http://") \
            and app.config["RP_ID"] not in ("localhost", "127.0.0.1"):
        logging.getLogger("finsim").warning(
            "Cookies Secure activés mais BASE_URL=%s n'est pas en https : la connexion ne fonctionnera pas.", app.config["BASE_URL"])
    if not app.config["LOCALMODE"] and not os.environ.get("SECRET_KEY", "").strip():
        logging.getLogger("finsim").warning("SECRET_KEY non défini : une clé est stockée dans instance/secret_key (définissez SECRET_KEY en production).")

    dbm.init_db(app.config["DATABASE"])
    seed = dbm.connect(app.config["DATABASE"])
    if not seed.execute("SELECT 1 FROM assets LIMIT 1").fetchone():
        market.seed_assets(seed)
    seed.close()

    app.teardown_appcontext(dbm.close_db)
    i18n.init_app(app)
    app.before_request(security.load_user)
    app.after_request(security.add_security_headers)
    for bp in (views.bp, api_v1.bp, push.bp, auth.bp, admin.bp, leagues.bp, teams.bp, logos.bp):
        app.register_blueprint(bp)

    tz = ZoneInfo(app.config["TIMEZONE"])

    def en():
        return g.get("lang") == "en"

    def fmt_num(v, d=2):
        s = f"{v:,.{d}f}"
        return s if en() else s.replace(",", "\u202f").replace(".", ",")

    def fmt_qty(v):
        if v is None:
            return "—"
        s = fmt_num(v, 8)
        return s.rstrip("0").rstrip("." if en() else ",")

    def fmt_pct(v):
        if v is None:
            return "—"
        s = f"{v:+.2f}"
        return s + "%" if en() else s.replace(".", ",") + "\u00a0%"

    def fmt_dt(ts):
        if not ts:
            return "—"
        return datetime.fromtimestamp(ts, tzmod.display_tz()).strftime("%Y-%m-%d %H:%M" if en() else "%d/%m/%Y %H:%M")

    app.jinja_env.filters.update(
        eur=lambda v: "—" if v is None else (("€" + fmt_num(v)) if en() else fmt_num(v) + "\u00a0€"),
        num=lambda v, d=2: "—" if v is None else fmt_num(v, d),
        qty=fmt_qty, pct=fmt_pct, dt=fmt_dt,
    )
    app.jinja_env.globals.update(csrf_token=security.csrf_token, pub_name=public_name, logo=logos.logo_tag)

    @app.context_processor
    def theme_ctx():
        from flask import request
        th = request.cookies.get("theme")
        return {"theme": th if th in ("dark", "light", "auto") else "dark", "current_year": datetime.now(tz).year,
                "ios_app_url": app.config.get("IOS_APP_URL") or ""}

    @app.context_processor
    def nav_money():
        u = g.get("user")
        if not u:
            return {}
        invested = dbm.get_db().execute(
            "SELECT COALESCE(SUM(p.quantity*COALESCE(a.last_price_eur,p.avg_cost_eur)),0) FROM positions p "
            "JOIN assets a ON a.id=p.asset_id WHERE p.user_id=?", (u["id"],)).fetchone()[0]
        unread = dbm.get_db().execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND read=0", (u["id"],)).fetchone()[0]
        reserved = game.reserved_cash(dbm.get_db(), u["id"])
        return {"nav_cash": max(0.0, u["cash"] - reserved), "nav_reserved": reserved, "nav_invested": invested, "nav_unread": unread}

    @app.get("/.well-known/apple-app-site-association")
    def aasa():
        """Associe l'app iOS au domaine : passkeys natives (webcredentials). Apple veut du JSON sans redirection."""
        from flask import jsonify
        return jsonify(webcredentials={"apps": [app.config["APPLE_APP_ID"]]}), 200, {"Cache-Control": "public, max-age=3600"}

    @app.get("/healthz")
    def healthz():
        return "ok", 200, {"Content-Type": "text/plain", "Cache-Control": "no-store"}

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(429)
    def err(e):
        return render_template("error.html", e=e), e.code

    if not app.config["DISABLE_SCHEDULER"]:
        start_scheduler(app)
    return app


def start_scheduler(app):
    from apscheduler.schedulers.background import BackgroundScheduler
    sched = BackgroundScheduler(timezone=app.config["TIMEZONE"])
    tzname = app.config["TIMEZONE"]
    sched.add_job(market.hourly_update, "cron", minute=0, args=[app], id="hourly_update",
                  max_instances=1, coalesce=True, misfire_grace_time=600)
    sched.add_job(market.queued_update, "cron", minute=6, args=[app], id="queued_update",
                  max_instances=1, coalesce=True, misfire_grace_time=300)
    d = dbm.connect(app.config["DATABASE"])
    hour = int(dbm.get_setting(d, "ranking_hour"))
    first = d.execute("SELECT COUNT(*) FROM job_runs WHERE name='prix'").fetchone()[0] == 0
    d.close()
    sched.add_job(market.daily_ranking, "cron", hour=hour, minute=0, args=[app], id="daily_ranking",
                  max_instances=1, coalesce=True, misfire_grace_time=3600)
    sched.add_job(backup.run_backup_job, "cron", hour=app.config["BACKUP_HOUR"], minute=15, args=[app], id="backup",
                  max_instances=1, coalesce=True, misfire_grace_time=3600)
    if first:  # premier démarrage : charge les cours tout de suite
        sched.add_job(market.hourly_update, args=[app], id="bootstrap")
    sched.start()
    app.extensions["scheduler"] = sched
