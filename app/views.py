import re
import time
from datetime import timedelta

from flask import (Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)

from . import features, game, hours
from .i18n import t
from .db import audit, get_db
from . import market as mk
from .market import MARKETS
from .tz import display_tz, valid_zones
from .security import check_csrf, client_ip, limit, login_required

bp = Blueprint("main", __name__)
RANGES = {"1d": 86400, "7d": 7 * 86400, "30d": 30 * 86400, "all": 10 * 365 * 86400}
CANDLE_STEP = {"1d": 3600, "7d": 4 * 3600, "30d": 86400, "all": 86400}   # durée d'une bougie par période


def _since(rng):
    return int(time.time()) - RANGES.get(rng, RANGES["7d"])


@bp.post("/lang")
def set_lang():
    from flask import make_response
    from .i18n import LANGS
    check_csrf()
    nxt = request.form.get("next") or "/"
    if not nxt.startswith("/") or nxt.startswith("//") or "\\" in nxt:
        nxt = "/"
    resp = make_response(redirect(nxt))
    lang = request.form.get("lang")
    if lang in LANGS:
        resp.set_cookie("lang", lang, max_age=365 * 86400, samesite="Lax",
                        secure=current_app.config["SESSION_COOKIE_SECURE"])
    return resp


@bp.post("/theme")
def set_theme():
    from flask import make_response
    check_csrf()
    nxt = request.form.get("next") or "/"
    if not nxt.startswith("/") or nxt.startswith("//") or "\\" in nxt:
        nxt = "/"
    resp = make_response(redirect(nxt))
    theme = request.form.get("theme")
    if theme in ("dark", "light", "auto"):
        resp.set_cookie("theme", theme, max_age=365 * 86400, samesite="Lax",
                        secure=current_app.config["SESSION_COOKIE_SECURE"])
    return resp


@bp.route("/")
def index():
    db = get_db()
    top = game.overall_leaderboard(db, 5)
    stats = {"players": db.execute("SELECT COUNT(*) FROM users WHERE is_active=1").fetchone()[0],
             "assets": db.execute("SELECT COUNT(*) FROM assets WHERE enabled=1").fetchone()[0],
             "trades": db.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]}
    return render_template("index.html", top=top, stats=stats)


def _queue_tip(market):
    """Infobulle d'un ordre « à l'ouverture » : heure locale de la prochaine ouverture de la place."""
    from zoneinfo import ZoneInfo
    from . import hours
    tz = display_tz()
    now = time.time()
    if market not in hours.SESSIONS:
        return ""
    if hours.is_open(market, now):
        return t("Marché ouvert : exécution à la prochaine mise à jour des cours.")
    no = hours.next_open(market, now)
    if not no:
        return ""
    loc = no.astimezone(tz)
    return t("Ouverture : {when}", when=loc.strftime("%d/%m %H:%M") + " (" + loc.tzname() + ")"
             + ("" if no.tzinfo.key == tz.key else " · " + no.strftime("%H:%M") + " " + no.tzname()))


@bp.route("/dashboard")
@login_required
def dashboard():
    db = get_db()
    s = game.summary(db, g.user)
    orders = db.execute("SELECT o.*, a.symbol, a.name, a.market, a.last_price_eur FROM conditional_orders o JOIN assets a ON a.id=o.asset_id "
                        "WHERE o.user_id=? ORDER BY (o.status='pending') DESC, o.id DESC LIMIT 50", (g.user["id"],)).fetchall()
    orders = [{**dict(o), "open_tip": _queue_tip(o["market"]) if o["kind"] in ("queued_buy", "queued_sell") and o["status"] == "pending" else ""}
              for o in orders]
    pending = {}
    for o in orders:
        if o["status"] == "pending":
            pending[(o["asset_id"], o["kind"])] = pending.get((o["asset_id"], o["kind"]), 0) + 1
    rank = next((r["rank"] for r in game.overall_leaderboard(db, 0) if r["user"]["id"] == g.user["id"]), None)
    from zoneinfo import ZoneInfo
    tz = display_tz()
    for p in s["positions"]:   # infobulle : prochaine ouverture à l'heure locale du joueur (et de la place)
        nc = p.get("next_close")
        if p["open"] and nc:   # marché ouvert : temps restant avant la fermeture
            mins = max(0, int((nc.timestamp() - time.time()) // 60))
            p["open_tip"] = t("Fermeture dans {h}h{m} ({when})", h=mins // 60, m=f"{mins % 60:02d}",
                              when=nc.astimezone(tz).strftime("%H:%M") + " " + nc.astimezone(tz).tzname())
        no = p.get("next_open")
        if p["open"] is False and no:
            loc = no.astimezone(tz)
            p["open_tip"] = t("Ouverture : {when}", when=loc.strftime("%d/%m %H:%M") + " (" + loc.tzname() + ")"
                              + ("" if no.tzinfo.key == tz.key else " · " + no.strftime("%H:%M") + " " + no.tzname()))
    sort = request.args.get("sort", "")
    desc = request.args.get("dir", "desc" if sort else "") == "desc"
    keys = {"name": lambda p: p["symbol"].lower(), "qty": lambda p: p["quantity"], "avg": lambda p: p["avg_cost_eur"],
            "price": lambda p: p["price"] or 0, "value": lambda p: p["value"], "pnl": lambda p: p["pnl"],
            "pnl_pct": lambda p: p["pnl_pct"], "weight": lambda p: p["weight"]}
    if sort in keys:
        s["positions"].sort(key=keys[sort], reverse=desc)
    else:
        sort = ""
    starter = []
    if not s["positions"] and not db.execute("SELECT 1 FROM transactions WHERE user_id=? LIMIT 1", (g.user["id"],)).fetchone():
        starter = [dict(r) for r in db.execute(
            "SELECT symbol, name FROM assets WHERE enabled=1 AND last_price_eur IS NOT NULL AND symbol IN ('AAPL','MC.PA','BTC-USD','NVDA','SAP.DE') "
            "ORDER BY CASE symbol WHEN 'AAPL' THEN 1 WHEN 'MC.PA' THEN 2 WHEN 'BTC-USD' THEN 3 WHEN 'NVDA' THEN 4 ELSE 5 END")]
    return render_template("dashboard.html", reserved=game.reserved_cash(db, g.user["id"]), s=s, rank=rank, sort=sort, desc=desc, last_update=_last_update(db), orders=orders, pending=pending, starter=starter)


def _last_update(db):
    return db.execute("SELECT MAX(last_update) m FROM assets").fetchone()["m"]


def _asset_rows(db, market=None, q=None, user_id=None, fav_user=None):
    now = int(time.time())
    sql = ("SELECT a.*, (SELECT price_eur FROM prices p WHERE p.asset_id=a.id AND p.ts<=? "
           "ORDER BY p.ts DESC LIMIT 1) AS price_24h FROM assets a WHERE a.enabled=1")
    args = [now - 86400]
    if user_id:  # uniquement les actifs détenus par ce joueur
        sql += " AND a.id IN (SELECT asset_id FROM positions WHERE user_id=?)"
        args.append(user_id)
    if fav_user:  # uniquement les favoris de ce joueur
        sql += " AND a.id IN (SELECT asset_id FROM watchlist WHERE user_id=?)"
        args.append(fav_user)
    if market in MARKETS:
        sql += " AND a.market=?"
        args.append(market)
    if q:
        sql += " AND (a.symbol LIKE ? OR a.name LIKE ?)"
        args += [f"%{q}%"] * 2
    rows = []
    for r in db.execute(sql + " ORDER BY a.market, a.name", args).fetchall():
        d = dict(r)
        d["change"] = (r["last_price_eur"] / r["price_24h"] - 1) * 100 if r["price_24h"] and r["last_price_eur"] else None
        d["open"] = hours.is_open(r["market"], now) if r["kind"] == "stock" else None
        d["stale"] = game.is_stale(db, r, now)
        rows.append(d)
    return rows


@bp.route("/market")
@login_required
def market():
    q = (request.args.get("q") or "").strip()[:40]
    m = request.args.get("m", "")
    mine = request.args.get("mine") == "1"
    db = get_db()
    sort = request.args.get("sort", "")
    desc = request.args.get("dir") == "desc"
    fav = request.args.get("fav") == "1"
    rows = _asset_rows(db, m, q, g.user["id"] if mine else None, g.user["id"] if fav else None)
    favs = {r[0] for r in db.execute("SELECT asset_id FROM watchlist WHERE user_id=?", (g.user["id"],))}
    keys = {"name": lambda r: (r["symbol"] or "").lower(), "market": lambda r: (r["market"], r["name"].lower()),
            "price": lambda r: r["last_price_eur"] or 0, "change": lambda r: r["change"] if r["change"] is not None else float("-inf")}
    if sort in keys:
        rows.sort(key=keys[sort], reverse=desc)
    else:
        sort = ""
    return render_template("market.html", assets=rows, markets=MARKETS, m=m, q=q, sort=sort, desc=desc, fav=fav,
                           favs=favs, n_fav=len(favs),
                           mine=mine, n_mine=db.execute("SELECT COUNT(*) FROM positions WHERE user_id=?", (g.user["id"],)).fetchone()[0])


@bp.route("/asset/<symbol>")
@login_required
def asset(symbol):
    db = get_db()
    a = db.execute("SELECT * FROM assets WHERE symbol=? AND enabled=1", (symbol,)).fetchone()
    if not a:
        abort(404)
    pos = db.execute("SELECT * FROM positions WHERE user_id=? AND asset_id=?", (g.user["id"], a["id"])).fetchone()
    from .db import get_setting
    blocked = game.trade_block(db, a)
    orders = db.execute("SELECT * FROM conditional_orders WHERE user_id=? AND asset_id=? AND status='pending' ORDER BY id DESC",
                        (g.user["id"], a["id"])).fetchall()
    queue_tip = _queue_tip(a["market"]) if a["kind"] == "stock" else ""
    alerts = db.execute("SELECT * FROM price_alerts WHERE user_id=? AND asset_id=? AND status='pending' ORDER BY id DESC",
                        (g.user["id"], a["id"])).fetchall()
    watched = bool(db.execute("SELECT 1 FROM watchlist WHERE user_id=? AND asset_id=?", (g.user["id"], a["id"])).fetchone())
    others = db.execute("SELECT symbol,name FROM assets WHERE enabled=1 AND id<>? ORDER BY symbol", (a["id"],)).fetchall()
    return render_template("asset.html", avail=game.available_cash(db, g.user["id"]), reserved=game.reserved_cash(db, g.user["id"]), queue_tip=queue_tip, a=a, pos=pos, orders=orders, markets=MARKETS, fee_pct=game.fee_rate(db, a),
                           alerts=alerts, watched=watched, others=others, spread=float(get_setting(db, "spread_pct")),
                           block=t(blocked[0], **blocked[1]) if blocked else None, can_queue=game.can_queue(db, a),
                           is_open=hours.is_open(a["market"], time.time()) if a["kind"] == "stock" else None,
                           stale=game.is_stale(db, a))


@bp.post("/trade")
@login_required
@limit("trade", 60, 60)
def trade():
    check_csrf()
    db = get_db()
    try:
        a, qty, price, fee = game.place_order(db, g.user["id"], request.form.get("asset_id", type=int),
                                              request.form.get("side"), request.form.get("quantity"), client_ip())
        from flask import current_app
        f = current_app.jinja_env.filters
        msg = "Achat exécuté : {q} × {n} à {p} (frais {f})." if request.form.get("side") == "buy" \
            else "Vente exécutée : {q} × {n} à {p} (frais {f})."
        flash(t(msg, q=f["qty"](qty), n=a["name"], p=f["eur"](price), f=f["eur"](fee)), "success")
        tid = db.execute("SELECT MAX(id) FROM transactions WHERE user_id=?", (g.user["id"],)).fetchone()[0]
        buy = request.form.get("side") == "buy"
        game.notify(db, g.user["id"], "Ordre n°{id} exécuté : achat de {q} {s} à {p} € (frais {f} €)." if buy
                    else "Ordre n°{id} exécuté : vente de {q} {s} à {p} € (frais {f} €).",
                    url=url_for("main.order_detail", tid=tid), _email=False, id=tid, q=f"{qty:g}", s=a["symbol"],
                    p=f"{price:,.2f}", f=f"{fee:,.2f}")
    except game.TradeError as e:
        flash(t(e.msg, **e.kw), "error")
    sym = db.execute("SELECT symbol FROM assets WHERE id=?", (request.form.get("asset_id", type=int),)).fetchone()
    return redirect(url_for("main.asset", symbol=sym["symbol"]) if sym else url_for("main.market"))


def _back():
    """Retour vers la page d'origine (chemin local uniquement), sinon le portefeuille."""
    n = request.form.get("next") or ""
    return n if n.startswith("/") and not n.startswith("//") and "\\" not in n else url_for("main.dashboard")


@bp.post("/orders/conditional")
@login_required
@limit("cond", 30, 60)
def conditional_create():
    check_csrf()
    try:
        if request.form.get("kind") == "limit_buy":
            game.create_limit_buy(get_db(), g.user["id"], request.form.get("asset_id", type=int),
                                  request.form.get("quantity"), request.form.get("trigger"))
            flash(t("Ordre limite enregistré : achat automatique si le cours tombe au seuil (vérifié à chaque mise à jour des cours)."), "success")
            return redirect(_back())
        game.create_conditional(get_db(), g.user["id"], request.form.get("asset_id", type=int),
                                request.form.get("trigger"), request.form.get("percent"), request.form.get("kind", "take_profit"))
        flash(t("Ordre enregistré : vente automatique si le cours atteint le seuil (vérifié à chaque mise à jour des cours).")
              if request.form.get("kind", "take_profit") == "take_profit" else
              t("Stop-loss enregistré : vente automatique si le cours tombe au seuil (vérifié à chaque mise à jour des cours)."), "success")
    except game.TradeError as e:
        flash(t(e.msg, **e.kw), "error")
    return redirect(_back())


@bp.post("/orders/<int:oid>/cancel")
@login_required
def conditional_cancel(oid):
    check_csrf()
    if game.cancel_conditional(get_db(), g.user["id"], oid):
        flash(t("Ordre annulé."), "success")
    return redirect(_back())


@bp.post("/orders/queue")
@login_required
@limit("queue", 30, 60)
def queue_order():
    check_csrf()
    db = get_db()
    try:
        game.create_queued_order(db, g.user["id"], request.form.get("asset_id", type=int),
                                 request.form.get("side"), request.form.get("quantity"))
        flash(t("Ordre mis en file : il sera exécuté à la première mise à jour des cours après l'ouverture du marché."), "success")
    except game.TradeError as e:
        flash(t(e.msg, **e.kw), "error")
    sym = db.execute("SELECT symbol FROM assets WHERE id=?", (request.form.get("asset_id", type=int),)).fetchone()
    return redirect(url_for("main.asset", symbol=sym["symbol"]) if sym else url_for("main.market"))


@bp.post("/orders/<int:oid>/delete")
@login_required
def conditional_delete(oid):
    """Supprime de la liste un ordre terminé (annulé, expiré, exécuté) ; les ordres en attente restent protégés."""
    check_csrf()
    cur = get_db().execute("DELETE FROM conditional_orders WHERE id=? AND user_id=? AND status<>'pending'",
                           (oid, g.user["id"]))
    if cur.rowcount:
        flash(t("Ordre supprimé de la liste."), "success")
    return redirect(_back())


@bp.route("/privacy")
def privacy():
    return render_template("privacy.html", contact=current_app.config.get("CONTACT_EMAIL"))


@bp.route("/rules")
def rules():
    db = get_db()
    from .db import get_setting
    return render_template("rules.html", cash=float(get_setting(db, "starting_cash")), fee=float(get_setting(db, "fee_pct")),
                           markets=MARKETS, hour=int(get_setting(db, "ranking_hour")), size=int(get_setting(db, "leaderboard_size")),
                           tz=current_app.config["TIMEZONE"], sessions=hours.SESSIONS,
                           spread=float(get_setting(db, "spread_pct")), fx_fee=float(get_setting(db, "fx_fee_pct")),
                           enforce=get_setting(db, "enforce_market_hours") == "1", stale_h=float(get_setting(db, "stale_hours")))


@bp.route("/stats")
@login_required
def stats():
    db = get_db()
    benches = db.execute("SELECT symbol,name FROM benchmarks WHERE enabled=1 ORDER BY rowid").fetchall()
    risk = features.risk_metrics(db, g.user["id"], current_app.config["TIMEZONE"])
    return render_template("stats.html", benches=benches, risk=risk)


@bp.route("/challenges")
@login_required
def challenges():
    db = get_db()
    tz = current_app.config["TIMEZONE"]
    wk, status = features.current_week(db, g.user, tz)
    won = db.execute("SELECT week,key FROM challenge_wins WHERE user_id=? ORDER BY week DESC", (g.user["id"],)).fetchall()
    hist = {}
    for r in won:
        hist.setdefault(r["week"], []).append(r["key"])
    names = {k: (i, n) for k, i, n, _ in features.CHALLENGES}
    end = features.period_start(tz, "week") + timedelta(days=7)
    return render_template("challenges.html", wk=wk, status=status, challenges=features.CHALLENGES, hist=hist, names=names,
                           n_wins=len(won), ends=end)


@bp.route("/history")
@login_required
def history():
    cols = {"id": "t.id", "date": "t.ts", "side": "t.side", "name": "t.symbol COLLATE NOCASE", "qty": "t.quantity",
            "price": "t.price_eur", "fee": "t.fee_eur", "total": "t.quantity*t.price_eur"}
    sort = request.args.get("sort", "date")
    if sort not in cols:
        sort = "date"
    desc = request.args.get("dir", "desc") != "asc"
    # les 200 derniers ordres, triés ensuite selon la colonne choisie
    rows = get_db().execute(
        "SELECT * FROM (SELECT t.*, a.symbol, a.name, a.last_price_eur AS now_price FROM transactions t JOIN assets a ON a.id=t.asset_id "
        "WHERE t.user_id=? ORDER BY t.ts DESC LIMIT 200) t "
        "ORDER BY " + cols[sort] + (" DESC" if desc else " ASC") + ", t.ts DESC",
        (g.user["id"],)).fetchall()
    return render_template("history.html", rows=rows, sort=sort, desc=desc)


def _own_order(tid):
    db = get_db()
    t_ = db.execute("SELECT t.*, a.symbol, a.name, a.last_price_eur AS now_price, a.kind AS akind FROM transactions t "
                    "JOIN assets a ON a.id=t.asset_id WHERE t.id=? AND t.user_id=?", (tid, g.user["id"])).fetchone()
    if not t_:
        abort(404)   # un joueur ne voit que ses propres ordres
    return t_


@bp.route("/orders/<int:tid>")
@login_required
def order_detail(tid):
    db = get_db()
    o = _own_order(tid)
    prices = db.execute("SELECT ts,price_eur FROM prices WHERE asset_id=? AND ts>=? ORDER BY ts", (o["asset_id"], o["ts"])).fetchall()
    now = o["now_price"] or o["price_eur"]
    vals = [r["price_eur"] for r in prices] + [now]
    hi = max(prices, key=lambda r: r["price_eur"]) if prices else None
    lo = min(prices, key=lambda r: r["price_eur"]) if prices else None
    move = (now / o["price_eur"] - 1) * 100 if o["price_eur"] else 0.0
    if o["side"] == "buy":   # gain latent du lot, frais d'achat déduits
        result = o["quantity"] * (now - o["price_eur"]) - o["fee_eur"]
    else:                    # écart par rapport à une conservation des titres : positif = bonne vente
        result = o["quantity"] * (o["price_eur"] - now) - o["fee_eur"]
    pos = db.execute("SELECT quantity FROM positions WHERE user_id=? AND asset_id=?", (g.user["id"], o["asset_id"])).fetchone()
    prev_id, next_id = [db.execute(q, (g.user["id"], tid)).fetchone() for q in (
        "SELECT MAX(id) FROM transactions WHERE user_id=? AND id<?", "SELECT MIN(id) FROM transactions WHERE user_id=? AND id>?")]
    return render_template("order.html", o=o, now=now, move=move, result=result, hi=hi, lo=lo, held=pos["quantity"] if pos else 0,
                           elapsed=int(time.time()) - o["ts"], n=len(vals), prev_id=prev_id[0], next_id=next_id[0])


@bp.get("/api/order/<int:tid>/history")
@login_required
def api_order_history(tid):
    o = _own_order(tid)
    rows = get_db().execute("SELECT ts,price_eur FROM prices WHERE asset_id=? AND ts>=? ORDER BY ts", (o["asset_id"], o["ts"])).fetchall()
    return jsonify(points=[[o["ts"], o["price_eur"]]] + [[r["ts"], r["price_eur"]] for r in rows if r["ts"] > o["ts"]],
                   initial=o["price_eur"])


@bp.route("/leaderboard")
def leaderboard():
    db = get_db()
    view = request.args.get("view", "daily")
    from .db import get_setting
    size = int(get_setting(db, "leaderboard_size"))
    day = None
    scope = request.args.get("scope", "")
    hall = []
    if view == "daily":
        day, rows = game.daily_leaderboard(db, size)
    elif view in ("week", "month"):
        rows = features.period_leaderboard(db, current_app.config["TIMEZONE"], view, size)
        day = features.period_start(current_app.config["TIMEZONE"], view).strftime("%Y-%m-%d")
    elif view == "market":
        scope = scope if scope in MARKETS else "CRYPTO"
        rows = features.category_leaderboard(db, scope, size)
    elif view == "hall":
        rows, hall = [], features.hall_of_fame(db)
    else:
        view = "overall"
        rows = game.overall_leaderboard(db, size)
    # le rang officiel reste affiché ; le tri ne change que l'ordre des lignes
    keys = {"rank": lambda r: r["rank"], "name": lambda r: r["name"].lower(), "total": lambda r: r["total"],
            "pnl": lambda r: r["pnl_pct"], "day": lambda r: r.get("day_pct") or 0}
    sort = request.args.get("sort", "rank")
    if sort not in keys or (sort == "day" and view != "daily"):
        sort = "rank"
    desc = request.args.get("dir", "asc" if sort in ("rank", "name") else "desc") == "desc"
    rows = sorted(rows, key=keys[sort], reverse=desc)
    return render_template("leaderboard.html", rows=rows, view=view, day=day, sort=sort, desc=desc, scope=scope, hall=hall,
                           markets=MARKETS)


@bp.route("/player/<handle>")
@login_required
def player(handle):
    db = get_db()
    u = db.execute("SELECT * FROM users WHERE handle=? AND is_active=1", (handle,)).fetchone()
    if not u:
        abort(404)
    me = g.user and g.user["id"] == u["id"]
    if not u["is_public"] and not me:
        abort(404)
    s = game.summary(db, u)
    badges, n_badges = features.badges_for(db, u)
    by_market = {}
    for p in s["positions"]:
        by_market[p["market"]] = by_market.get(p["market"], 0.0) + p["value"]
    alloc = [{"label": t(MARKETS[k]), "value": v} for k, v in sorted(by_market.items(), key=lambda kv: -kv[1])]
    if u["cash"] > 0:
        alloc.append({"label": t("Liquidités"), "value": u["cash"]})
    ranked = sorted(s["positions"], key=lambda p: p["pnl_pct"], reverse=True)
    return render_template("player.html", u=u, name=game.public_name(u), s=s, me=me, badges=badges, n_badges=n_badges,
                           alloc=alloc, best=ranked[:3], worst=[p for p in ranked[::-1][:3] if p["pnl_pct"] < 0],
                           n_tx=db.execute("SELECT COUNT(*) FROM transactions WHERE user_id=?", (u["id"],)).fetchone()[0],
                           markets=MARKETS)


@bp.post("/profile/delete")
@login_required
@limit("acct_delete", 5, 3600)
def profile_delete():
    check_csrf()
    if (request.form.get("confirm") or "").strip().lower() != g.user["email"].lower():
        flash(t("Saisissez votre adresse e-mail pour confirmer la suppression."), "error")
        return redirect(url_for("main.profile"))
    game.delete_account(get_db(), g.user["id"], client_ip())
    session.clear()
    flash(t("Votre compte et vos données ont été supprimés."), "success")
    return redirect(url_for("main.index"))


@bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    db = get_db()
    if request.method == "POST":
        check_csrf()
        name = (request.form.get("display_name") or "").strip()
        public = 1 if request.form.get("is_public") else 0
        db.execute("UPDATE users SET notify_email=? WHERE id=?", (1 if request.form.get("notify_email") else 0, g.user["id"]))
        if name and not re.fullmatch(r"[\w .\-]{3,20}", name):
            flash(t("Pseudo : 3 à 20 caractères (lettres, chiffres, espace, _ . -)."), "error")
        elif request.form.get("timezone") and request.form.get("timezone") not in valid_zones():
            flash(t("Fuseau horaire invalide."), "error")
        elif public and not name:
            flash(t("Choisissez un pseudo pour rendre votre profil public."), "error")
        elif name and db.execute("SELECT 1 FROM users WHERE lower(display_name)=lower(?) AND id<>?",
                                 (name, g.user["id"])).fetchone():
            flash(t("Ce pseudo est déjà pris."), "error")
        else:
            db.execute("UPDATE users SET display_name=?, is_public=?, timezone=? WHERE id=?",
                       (name or None, public, request.form.get("timezone") or None, g.user["id"]))
            audit(db, "profile.updated", g.user["id"], client_ip(), f"public={public}")
            flash(t("Profil mis à jour."), "success")
        return redirect(url_for("main.profile"))
    creds = db.execute("SELECT id,name,created_at,last_used FROM credentials WHERE user_id=?", (g.user["id"],)).fetchall()
    badges, n_badges = features.badges_for(db, g.user)
    return render_template("profile.html", zones=valid_zones(), server_tz=current_app.config["TIMEZONE"], creds=creds, badges=badges, n_badges=n_badges, all_badges=features.BADGES)


# ------------------------------------------------------------------ API JSON (graphiques dynamiques)
@bp.get("/api/portfolio")
@login_required
def api_portfolio():
    s = game.summary(get_db(), g.user)
    by_market = {}
    for p in s["positions"]:
        by_market[p["market"]] = by_market.get(p["market"], 0) + p["value"]
    reserved = game.reserved_cash(get_db(), g.user["id"])
    return jsonify(available=max(0.0, s["cash"] - reserved), reserved=reserved, total=s["total"], cash=s["cash"], positions_value=s["positions_value"], pnl=s["pnl"],
                   pnl_pct=s["pnl_pct"], allocation=[{"label": t("Liquidités"), "value": s["cash"]}] +
                   [{"label": p["symbol"], "value": p["value"]} for p in s["positions"]],
                   by_market=[{"label": t("Liquidités"), "value": s["cash"]}] +
                   [{"label": t(MARKETS.get(m, m)), "value": v} for m, v in sorted(by_market.items(), key=lambda x: -x[1])])


@bp.get("/api/fees")
@login_required
def api_fees():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    tz = display_tz()
    days = {}
    for r in get_db().execute("SELECT ts, fee_eur FROM transactions WHERE user_id=? ORDER BY ts", (g.user["id"],)):
        d = datetime.fromtimestamp(r["ts"], tz).strftime("%Y-%m-%d")
        days[d] = days.get(d, 0.0) + r["fee_eur"]
    labels, daily, cum, run = [], [], [], 0.0
    for d, v in days.items():
        run += v
        labels.append(d); daily.append(round(v, 2)); cum.append(round(run, 2))
    return jsonify(labels=labels, daily=daily, cumulative=cum, total=round(run, 2),
                   pct_of_capital=round(run / g.user["initial_cash"] * 100, 3) if g.user["initial_cash"] else 0)


@bp.get("/api/portfolio/history")
@login_required
def api_portfolio_history():
    return _snap_json(g.user["id"], request.args.get("range", "7d"), g.user["initial_cash"])


@bp.get("/api/player/<handle>/history")
def api_player_history(handle):
    u = get_db().execute("SELECT * FROM users WHERE handle=? AND is_active=1", (handle,)).fetchone()
    if not u or (not u["is_public"] and not (g.user and g.user["id"] == u["id"])):
        abort(404)
    return _snap_json(u["id"], request.args.get("range", "7d"), u["initial_cash"])


def _norm(rows, key):
    """Série normalisée en % depuis son premier point."""
    return [[r["ts"], (r[key] / rows[0][key] - 1) * 100] for r in rows] if rows and rows[0][key] else []


def _snap_json(uid, rng, initial):
    db = get_db()
    since = _since(rng)
    rows = db.execute("SELECT ts,total FROM snapshots WHERE user_id=? AND ts>=? ORDER BY ts", (uid, since)).fetchall()
    cmp_sym = (request.args.get("compare") or "")[:30]
    if cmp_sym:   # comparaison à un indice de référence, en % depuis le début de la période
        b = db.execute("SELECT symbol,name FROM benchmarks WHERE symbol=? AND enabled=1", (cmp_sym,)).fetchone()
        if b and rows:
            brows = db.execute("SELECT ts,value FROM bench_prices WHERE symbol=? AND ts>=? ORDER BY ts",
                               (b["symbol"], rows[0]["ts"])).fetchall()
            return jsonify(points=_norm(rows, "total"), compare=_norm(brows, "value"), compare_label=b["name"],
                           normalized=True, initial=initial)
    return jsonify(points=[[r["ts"], round(r["total"], 2)] for r in rows], initial=initial)


@bp.get("/api/asset/<symbol>/history")
@login_required
def api_asset_history(symbol):
    db = get_db()
    a = db.execute("SELECT id,last_price_eur FROM assets WHERE symbol=?", (symbol,)).fetchone()
    if not a:
        abort(404)
    since = _since(request.args.get("range", "7d"))
    rows = db.execute("SELECT ts,price_eur FROM prices WHERE asset_id=? AND ts>=? ORDER BY ts", (a["id"], since)).fetchall()
    out = dict(points=[[r["ts"], r["price_eur"]] for r in rows], last=a["last_price_eur"])
    if request.args.get("candles") == "1" and not request.args.get("compare"):
        step = CANDLE_STEP.get(request.args.get("range", "7d"), 86400)   # bougies OHLC calculées sur les cours enregistrés
        buckets = {}
        for r in rows:
            buckets.setdefault(r["ts"] // step * step, []).append(r["price_eur"])
        out["candles"] = [[k, v[0], max(v), min(v), v[-1]] for k, v in sorted(buckets.items())]
        out["step"] = step
    cmp_sym = (request.args.get("compare") or "")[:30]
    if cmp_sym and cmp_sym != symbol:  # courbes normalisées en % depuis le début de la période
        c = db.execute("SELECT id,name FROM assets WHERE symbol=? AND enabled=1", (cmp_sym,)).fetchone()
        if c:
            crows = db.execute("SELECT ts,price_eur FROM prices WHERE asset_id=? AND ts>=? ORDER BY ts", (c["id"], since)).fetchall()
            norm = lambda rs: [[r["ts"], (r["price_eur"] / rs[0]["price_eur"] - 1) * 100] for r in rs] if rs else []  # noqa: E731
            out.update(points=norm(rows), compare=norm(crows), compare_label=cmp_sym, normalized=True)
    return jsonify(**out)


_search_cache = {}


def _provider_search(q):
    """Recherche chez le fournisseur de cours (mise en cache 5 min)."""
    key = q.lower()
    hit = _search_cache.get(key)
    if not hit or hit[0] < time.time() - 300:
        try:
            hit = (time.time(), mk.provider_for(current_app).search(q))
        except Exception as e:  # noqa: BLE001
            current_app.logger.warning("search %s: %s", q, e)
            hit = (time.time() - 240, [])
        if len(_search_cache) > 500:
            _search_cache.clear()
        _search_cache[key] = hit
    return hit[1]


@bp.get("/api/search")
@login_required
@limit("search", 90, 60)
def api_search():
    q = (request.args.get("q") or "").strip()[:40]
    if len(q) < 1:
        return jsonify(results=[])
    db = get_db()
    like = f"%{q}%"
    out = [{"symbol": r["symbol"], "name": r["name"], "market": r["market"], "known": True}
           for r in db.execute("SELECT symbol,name,market FROM assets WHERE enabled=1 AND (symbol LIKE ? OR name LIKE ?) "
                               "ORDER BY (symbol LIKE ?) DESC, name LIMIT 6", (like, like, q + "%"))]
    if len(q) >= 2:
        hit = (0, _provider_search(q))
        have = {o["symbol"] for o in out} | {r["symbol"] for r in db.execute("SELECT symbol FROM assets")}
        out += [{**r, "known": False} for r in hit[1] if r["symbol"] not in have][:6]
    for o in out:
        o["market_label"] = t(MARKETS[o["market"]])
        o["url"] = url_for("main.asset", symbol=o["symbol"]) if o["known"] else None
    return jsonify(results=out)


def add_asset(db, sym, uid):
    """Ajoute un actif trouvé chez le fournisseur. Renvoie (symbole, None) ou (None, message d'erreur)."""
    sym = (sym or "").strip().upper()
    if db.execute("SELECT 1 FROM assets WHERE symbol=?", (sym,)).fetchone():
        return sym, None
    if db.execute("SELECT COUNT(*) FROM assets").fetchone()[0] >= 500:
        return None, t("Limite d'actifs atteinte.")
    prov = mk.provider_for(current_app)
    try:  # on revalide côté serveur : le client ne décide pas du marché
        found = next((r for r in prov.search(sym) if r["symbol"] == sym), None)
        info = prov.lookup(sym) if found else None
    except Exception as e:  # noqa: BLE001
        current_app.logger.warning("add asset %s: %s", sym, e)
        found = info = None
    if not found or not info:
        return None, t("Actif introuvable ou non supporté.")
    cur = db.execute("INSERT INTO assets(symbol,name,market,kind,currency) VALUES (?,?,?,?,?)",
                     (sym, found["name"], found["market"], "crypto" if found["market"] == "CRYPTO" else "stock",
                      info["currency"]))
    mk.update_prices(db, prov, only_ids={cur.lastrowid})
    if not db.execute("SELECT last_price_eur FROM assets WHERE id=?", (cur.lastrowid,)).fetchone()[0]:
        db.execute("DELETE FROM assets WHERE id=?", (cur.lastrowid,))
        return None, t("Cours indisponible pour cet actif.")
    audit(db, "asset.added", uid, client_ip(), sym)
    return sym, None


@bp.post("/api/asset/add")
@login_required
@limit("addasset", 20, 3600)
def api_asset_add():
    check_csrf()
    sym, e = add_asset(get_db(), (request.get_json(silent=True) or {}).get("symbol"), g.user["id"])
    if e:
        return jsonify(error=e), 400
    return jsonify(url=url_for("main.asset", symbol=sym))


@bp.get("/api/ticker")
@login_required
def api_ticker():
    rows = _asset_rows(get_db(), request.args.get("m"), None, g.user["id"] if request.args.get("mine") == "1" else None)
    return jsonify(assets=[{"symbol": r["symbol"], "price": r["last_price_eur"], "change": r["change"]} for r in rows])


# ------------------------------------------------------------------ favoris, alertes, notifications
@bp.post("/watchlist/<symbol>")
@login_required
def watchlist_toggle(symbol):
    check_csrf()
    db = get_db()
    a = db.execute("SELECT id FROM assets WHERE symbol=? AND enabled=1", (symbol,)).fetchone()
    if not a:
        abort(404)
    if db.execute("DELETE FROM watchlist WHERE user_id=? AND asset_id=?", (g.user["id"], a["id"])).rowcount == 0:
        db.execute("INSERT INTO watchlist VALUES (?,?,?)", (g.user["id"], a["id"], int(time.time())))
    return redirect(_back() if request.form.get("next") else url_for("main.asset", symbol=symbol))


@bp.post("/alerts")
@login_required
@limit("alerts", 30, 60)
def alert_create():
    check_csrf()
    db = get_db()
    a = db.execute("SELECT * FROM assets WHERE id=? AND enabled=1", (request.form.get("asset_id", type=int),)).fetchone()
    try:
        price = float(str(request.form.get("price", "")).replace(",", "."))
        assert a and a["last_price_eur"] and 0 < price < 1e12
        direction = "above" if price > a["last_price_eur"] else "below"
        if db.execute("SELECT COUNT(*) FROM price_alerts WHERE user_id=? AND status='pending'", (g.user["id"],)).fetchone()[0] >= 30:
            flash(t("Trop d'alertes en attente (max {n}).", n=30), "error")
        else:
            db.execute("INSERT INTO price_alerts(user_id,asset_id,direction,price_eur,created_at) VALUES (?,?,?,?,?)",
                       (g.user["id"], a["id"], direction, price, int(time.time())))
            flash(t("Alerte enregistrée."), "success")
    except (ValueError, AssertionError):
        flash(t("Valeurs invalides."), "error")
    return redirect(_back() if request.form.get("next") else url_for("main.market"))


@bp.post("/alerts/<int:aid>/cancel")
@login_required
def alert_cancel(aid):
    check_csrf()
    get_db().execute("UPDATE price_alerts SET status='cancelled', done_at=? WHERE id=? AND user_id=? AND status='pending'",
                     (int(time.time()), aid, g.user["id"]))
    return redirect(_back())


@bp.route("/notifications")
@login_required
def notifications():
    import json
    db = get_db()
    rows = db.execute("SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 100", (g.user["id"],)).fetchall()
    items = [{"ts": r["ts"], "text": t(r["msg"], **json.loads(r["params"] or "{}")), "url": r["url"], "unread": not r["read"]} for r in rows]
    db.execute("UPDATE notifications SET read=1 WHERE user_id=? AND read=0", (g.user["id"],))
    keys = {"date": lambda i: i["ts"], "unread": lambda i: (i["unread"], i["ts"]), "text": lambda i: i["text"].lower()}
    sort = request.args.get("sort", "date")
    if sort not in keys:
        sort = "date"
    desc = request.args.get("dir", "asc" if sort == "text" else "desc") == "desc"
    items.sort(key=keys[sort], reverse=desc)
    return render_template("notifications.html", items=items, sort=sort, desc=desc)


# ------------------------------------------------------------------ exports CSV
def _csv(name, header, rows):
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf)
    safe = lambda v: "'" + v if isinstance(v, str) and v and v[0] in "=+-@\t\r" else v  # noqa: E731 - injection de formules
    w.writerow(header)
    for r in rows:
        w.writerow([safe(v) for v in r])
    resp = current_app.response_class("\ufeff" + buf.getvalue(), mimetype="text/csv")
    resp.headers["Content-Disposition"] = f'attachment; filename="{name}"'
    return resp


@bp.get("/export/<what>.csv")
@login_required
def export_csv(what):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    tz = display_tz()
    iso = lambda ts: datetime.fromtimestamp(ts, tz).strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731
    db, uid = get_db(), g.user["id"]
    if what == "transactions":
        rows = db.execute("SELECT t.*, a.symbol, a.name FROM transactions t JOIN assets a ON a.id=t.asset_id "
                          "WHERE t.user_id=? ORDER BY t.ts", (uid,))
        return _csv("boursico-orders.csv", ["date", "side", "symbol", "name", "quantity", "price_eur", "fee_eur", "amount_eur"],
                    [(iso(r["ts"]), r["side"], r["symbol"], r["name"], r["quantity"], round(r["price_eur"], 6),
                      round(r["fee_eur"], 6), round(r["quantity"] * r["price_eur"], 2)) for r in rows])
    if what == "positions":
        pos, _ = game.portfolio(db, uid)
        return _csv("boursico-positions.csv", ["symbol", "name", "market", "quantity", "avg_cost_eur", "price_eur", "value_eur", "pnl_eur", "pnl_pct"],
                    [(p["symbol"], p["name"], p["market"], p["quantity"], round(p["avg_cost_eur"], 6), round(p["price"] or 0, 6),
                      round(p["value"], 2), round(p["pnl"], 2), round(p["pnl_pct"], 2)) for p in pos])
    if what == "history":
        rows = db.execute("SELECT * FROM snapshots WHERE user_id=? ORDER BY ts", (uid,))
        return _csv("boursico-portfolio-history.csv", ["date", "cash_eur", "positions_eur", "total_eur"],
                    [(iso(r["ts"]), round(r["cash"], 2), round(r["positions_value"], 2), round(r["total"], 2)) for r in rows])
    if what == "dividends":
        rows = db.execute("SELECT d.*, a.symbol FROM dividend_payments d JOIN assets a ON a.id=d.asset_id WHERE d.user_id=? ORDER BY d.paid_at", (uid,))
        return _csv("boursico-dividends.csv", ["date", "symbol", "quantity", "amount_eur"],
                    [(iso(r["paid_at"]), r["symbol"], r["quantity"], r["amount_eur"]) for r in rows])
    abort(404)
