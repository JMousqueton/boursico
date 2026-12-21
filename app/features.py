"""Fonctions annexes : alertes de prix, dividendes, saisons, classements par période/catégorie, badges."""
import logging
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import game
from .db import tx

log = logging.getLogger("finsim")


# ------------------------------------------------------------------ alertes de prix
def check_price_alerts(db):
    rows = db.execute(
        "SELECT al.*, a.symbol, a.last_price_eur FROM price_alerts al JOIN assets a ON a.id=al.asset_id "
        "WHERE al.status='pending' AND a.last_price_eur IS NOT NULL AND "
        "((al.direction='above' AND a.last_price_eur >= al.price_eur) OR (al.direction='below' AND a.last_price_eur <= al.price_eur))"
    ).fetchall()
    for r in rows:
        db.execute("UPDATE price_alerts SET status='fired', done_at=? WHERE id=?", (int(time.time()), r["id"]))
        game.notify(db, r["user_id"], "Alerte : {s} est passé au-dessus de {t} € (cours {p} €)." if r["direction"] == "above"
                    else "Alerte : {s} est passé en dessous de {t} € (cours {p} €).", url=f"/asset/{r['symbol']}",
                    s=r["symbol"], t=f"{r['price_eur']:,.2f}", p=f"{r['last_price_eur']:,.2f}")
    return f"{len(rows)} alerte(s) déclenchée(s)"


# ------------------------------------------------------------------ dividendes
DIV_WINDOW = 14 * 86400  # on ne verse que les dividendes détachés ces 14 derniers jours


def pay_dividends(db, provider):
    now = int(time.time())
    rates = {r["currency"]: r["to_eur"] for r in db.execute("SELECT currency,to_eur FROM fx")}
    assets = db.execute("SELECT * FROM assets WHERE enabled=1 AND kind='stock' AND id IN (SELECT DISTINCT asset_id FROM transactions)").fetchall()
    paid = total = 0
    for a in assets:
        rate = rates.get(a["currency"])
        if rate is None:
            continue
        try:
            divs = provider.dividends(a)
        except Exception as e:  # noqa: BLE001
            log.warning("dividendes %s: %s", a["symbol"], e)
            continue
        for ex_ts, amount in divs:
            if ex_ts < now - DIV_WINDOW or ex_ts > now or amount <= 0:
                continue
            holders = db.execute(
                "SELECT user_id, SUM(CASE side WHEN 'buy' THEN quantity ELSE -quantity END) q FROM transactions "
                "WHERE asset_id=? AND ts < ? GROUP BY user_id HAVING q > 1e-9", (a["id"], ex_ts)).fetchall()
            for h in holders:
                eur = round(h["q"] * amount * rate, 2)
                if eur <= 0:
                    continue
                with tx(db):
                    cur = db.execute("INSERT OR IGNORE INTO dividend_payments VALUES (?,?,?,?,?,?)",
                                     (a["id"], ex_ts, h["user_id"], h["q"], eur, now))
                    if cur.rowcount != 1:
                        continue
                    db.execute("UPDATE users SET cash=cash+? WHERE id=?", (eur, h["user_id"]))
                game.notify(db, h["user_id"], "Dividende reçu : {a} € sur {q} × {s}.", url=f"/asset/{a['symbol']}",
                            a=f"{eur:,.2f}", q=f"{h['q']:g}", s=a["symbol"])
                paid += 1
                total += eur
    return f"{paid} dividende(s) versé(s) ({total:,.2f} €)"


# ------------------------------------------------------------------ périodes / saisons
def period_start(tz, view, now=None):
    d = datetime.now(ZoneInfo(tz)) if now is None else now
    d = d.replace(hour=0, minute=0, second=0, microsecond=0)
    if view == "week":
        d -= timedelta(days=d.weekday())
    elif view == "month":
        d = d.replace(day=1)
    return d


def _total_at(db, user_id, ts, default):
    r = db.execute("SELECT total FROM snapshots WHERE user_id=? AND ts<=? ORDER BY ts DESC LIMIT 1", (user_id, ts)).fetchone()
    return r["total"] if r else default


def period_leaderboard(db, tz, view, limit=50):
    """Performance depuis le début de la semaine / du mois (base : dernier snapshot avant le début)."""
    start = int(period_start(tz, view).timestamp())
    out = []
    for u in db.execute("SELECT * FROM users WHERE is_active=1").fetchall():
        total = game.summary(db, u)["total"]
        base = _total_at(db, u["id"], start, u["initial_cash"])
        out.append({"user": u, "name": game.public_name(u), "total": total,
                    "pnl_pct": (total / base - 1) * 100 if base else 0.0})
    out.sort(key=lambda r: r["pnl_pct"], reverse=True)
    for i, r in enumerate(out, 1):
        r["rank"] = i
    return out[:limit] if limit else out


def finalize_seasons(db, tz):
    """Fige le résultat du mois écoulé (Hall of Fame) s'il ne l'est pas déjà."""
    now = datetime.now(ZoneInfo(tz))
    end = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    begin = (end - timedelta(days=1)).replace(day=1)
    season = begin.strftime("%Y-%m")
    if db.execute("SELECT 1 FROM season_results WHERE season=?", (season,)).fetchone():
        return "saison déjà figée"
    rows = []
    for u in db.execute("SELECT * FROM users WHERE is_active=1 AND created_at < ?", (int(end.timestamp()),)).fetchall():
        tot = _total_at(db, u["id"], int(end.timestamp()), None)
        if tot is None:
            continue
        base = _total_at(db, u["id"], int(begin.timestamp()), u["initial_cash"])
        rows.append((u, tot, (tot / base - 1) * 100 if base else 0.0))
    rows.sort(key=lambda r: r[2], reverse=True)
    with tx(db):
        for i, (u, tot, pct) in enumerate(rows[:50], 1):
            db.execute("INSERT OR REPLACE INTO season_results VALUES (?,?,?,?,?)", (season, u["id"], i, pct, tot))
    for i, (u, tot, pct) in enumerate(rows[:3], 1):
        game.notify(db, u["id"], "Saison {s} : vous terminez n°{r} avec {p} %.", url="/leaderboard?view=hall",
                    s=season, r=i, p=f"{pct:+.2f}")
    return f"saison {season} figée ({len(rows)} joueurs)"


def hall_of_fame(db, per_season=3, seasons=12):
    out = []
    for s in db.execute("SELECT DISTINCT season FROM season_results ORDER BY season DESC LIMIT ?", (seasons,)).fetchall():
        rows = db.execute("SELECT r.*, u.* FROM season_results r JOIN users u ON u.id=r.user_id "
                          "WHERE r.season=? ORDER BY r.rank LIMIT ?", (s["season"], per_season)).fetchall()
        out.append({"season": s["season"], "rows": [{"rank": r["rank"], "user": r, "name": game.public_name(r),
                                                     "pnl_pct": r["pnl_pct"], "total": r["total"]} for r in rows]})
    return out


# ------------------------------------------------------------------ classement par marché
def category_leaderboard(db, market, limit=50):
    """Gain total (réalisé + latent + dividendes) sur un marché, en € et en % du capital de départ."""
    held = {}   # (user, asset) -> [qty, avg]
    realized = {}
    for t in db.execute("SELECT t.*, a.market FROM transactions t JOIN assets a ON a.id=t.asset_id "
                        "WHERE a.market=? ORDER BY t.ts, t.id", (market,)):
        k = (t["user_id"], t["asset_id"])
        q, avg = held.get(k, [0.0, 0.0])
        if t["side"] == "buy":
            nq = q + t["quantity"]
            avg = (q * avg + t["quantity"] * t["price_eur"]) / nq if nq else 0.0
            held[k] = [nq, avg]
            realized[t["user_id"]] = realized.get(t["user_id"], 0.0) - t["fee_eur"]
        else:
            held[k] = [q - t["quantity"], avg]
            realized[t["user_id"]] = realized.get(t["user_id"], 0.0) + (t["price_eur"] - avg) * t["quantity"] - t["fee_eur"]
    for r in db.execute("SELECT p.user_id, p.quantity, p.avg_cost_eur, a.last_price_eur FROM positions p JOIN assets a ON a.id=p.asset_id "
                        "WHERE a.market=?", (market,)):
        realized[r["user_id"]] = realized.get(r["user_id"], 0.0) + (r["last_price_eur"] or r["avg_cost_eur"]) * r["quantity"] - r["quantity"] * r["avg_cost_eur"]
    for r in db.execute("SELECT d.user_id, SUM(d.amount_eur) s FROM dividend_payments d JOIN assets a ON a.id=d.asset_id "
                        "WHERE a.market=? GROUP BY d.user_id", (market,)):
        realized[r["user_id"]] = realized.get(r["user_id"], 0.0) + r["s"]
    out = []
    for uid, pnl in realized.items():
        u = db.execute("SELECT * FROM users WHERE id=? AND is_active=1", (uid,)).fetchone()
        if u:
            out.append({"user": u, "name": game.public_name(u), "total": pnl,
                        "pnl_pct": pnl / u["initial_cash"] * 100 if u["initial_cash"] else 0.0})
    out.sort(key=lambda r: r["total"], reverse=True)
    for i, r in enumerate(out, 1):
        r["rank"] = i
    return out[:limit] if limit else out


# ------------------------------------------------------------------ badges (calculés à la volée)
BADGES = [
    ("first_trade", "seedling", "Premier pas", "Passer un premier ordre."),
    ("trader", "bolt", "Trader actif", "Passer au moins 20 ordres."),
    ("diversified", "layer-group", "Diversifié", "Détenir au moins 5 actifs en même temps."),
    ("globetrotter", "earth-europe", "Globe-trotter", "Détenir des actifs sur au moins 3 marchés."),
    ("crypto", "bitcoin-sign", "Crypto-fan", "Détenir une crypto."),
    ("in_profit", "arrow-trend-up", "Dans le vert", "Avoir un portefeuille en gain."),
    ("plus10", "rocket", "+10 %", "Atteindre +10 % de performance totale."),
    ("auto", "robot", "Automatisé", "Voir un ordre automatique s'exécuter."),
    ("dividend", "hand-holding-dollar", "Rentier", "Recevoir un dividende."),
    ("diamond", "gem", "Mains de diamant", "Conserver une position plus de 30 jours."),
    ("champion", "crown", "Champion du jour", "Terminer n°1 d'un classement quotidien."),
    ("hall", "trophy", "Hall of Fame", "Terminer dans le top 3 d'une saison mensuelle."),
    ("challenger", "flag-checkered", "Challenger", "Réussir un défi hebdomadaire."),
    ("challenge10", "medal", "Maître des défis", "Réussir 10 défis hebdomadaires."),
]


def badges_for(db, user):
    uid = user["id"]
    q1 = lambda sql, *a: db.execute(sql, a).fetchone()[0]  # noqa: E731
    s = game.summary(db, user)
    pos = s["positions"]
    got = set()
    n_tx = q1("SELECT COUNT(*) FROM transactions WHERE user_id=?", uid)
    if n_tx:
        got.add("first_trade")
    if n_tx >= 20:
        got.add("trader")
    if len(pos) >= 5:
        got.add("diversified")
    if len({p["market"] for p in pos}) >= 3:
        got.add("globetrotter")
    if any(p["kind"] == "crypto" for p in pos):
        got.add("crypto")
    if n_tx and s["pnl"] > 0:
        got.add("in_profit")
    if s["pnl_pct"] >= 10:
        got.add("plus10")
    if q1("SELECT COUNT(*) FROM conditional_orders WHERE user_id=? AND status='executed'", uid):
        got.add("auto")
    if q1("SELECT COUNT(*) FROM dividend_payments WHERE user_id=?", uid):
        got.add("dividend")
    if pos and q1("SELECT COUNT(*) FROM transactions t JOIN positions p ON p.user_id=t.user_id AND p.asset_id=t.asset_id "
                  "WHERE t.user_id=? AND t.side='buy' AND t.ts < ?", uid, int(time.time()) - 30 * 86400):
        got.add("diamond")
    if q1("SELECT COUNT(*) FROM daily_rankings WHERE user_id=? AND rank=1", uid):
        got.add("champion")
    if q1("SELECT COUNT(*) FROM season_results WHERE user_id=? AND rank<=3", uid):
        got.add("hall")
    nw = q1("SELECT COUNT(*) FROM challenge_wins WHERE user_id=?", uid)
    if nw >= 1:
        got.add("challenger")
    if nw >= 10:
        got.add("challenge10")
    return [b for b in BADGES if b[0] in got], len(BADGES)


# ------------------------------------------------------------------ Indicateurs de risque
def risk_metrics(db, user_id, tz, min_days=3):
    """Baisse maximale, volatilité et ratio de Sharpe simplifié, calculés sur la valeur de clôture de chaque jour."""
    import math
    z = ZoneInfo(tz)
    days = {}
    for r in db.execute("SELECT ts,total FROM snapshots WHERE user_id=? ORDER BY ts", (user_id,)):
        days[datetime.fromtimestamp(r["ts"], z).date()] = r["total"]   # dernier snapshot de chaque jour
    vals = [v for _, v in sorted(days.items()) if v and v > 0]
    if len(vals) < min_days + 1:
        return {"ok": False, "days": max(len(vals) - 1, 0), "need": min_days}
    rets = [vals[i] / vals[i - 1] - 1 for i in range(1, len(vals))]
    mean = sum(rets) / len(rets)
    sd = math.sqrt(sum((x - mean) ** 2 for x in rets) / (len(rets) - 1)) if len(rets) > 1 else 0.0
    peak, mdd = vals[0], 0.0
    for v in vals:
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1)
    return {"ok": True, "days": len(rets), "max_drawdown": mdd * 100, "volatility": sd * math.sqrt(365) * 100,
            "sharpe": (mean / sd * math.sqrt(365)) if sd > 1e-12 else None,
            "best_day": max(rets) * 100, "worst_day": min(rets) * 100}


# ------------------------------------------------------------------ Défis hebdomadaires
CHALLENGES = [
    ("beat_cac", "chart-line", "Battre le CAC 40", "Faire mieux que le CAC 40 sur la semaine (avoir passé au moins un ordre)."),
    ("beat_sp500", "flag-usa", "Battre le S&P 500", "Faire mieux que le S&P 500 sur la semaine (avoir passé au moins un ordre)."),
    ("in_green", "arrow-trend-up", "Semaine dans le vert", "Terminer la semaine avec une performance positive."),
    ("active3", "bolt", "Semaine active", "Passer au moins 3 ordres dans la semaine."),
    ("explorer", "earth-europe", "Explorateur", "Acheter sur au moins 3 marchés différents dans la semaine."),
]
_BENCH = {"beat_cac": "^FCHI", "beat_sp500": "^GSPC"}


def week_id(start_dt):
    return start_dt.strftime("%G-W%V")


def _bench_return(db, symbol, start, end):
    a = db.execute("SELECT value FROM bench_prices WHERE symbol=? AND ts<=? ORDER BY ts DESC LIMIT 1", (symbol, start)).fetchone() \
        or db.execute("SELECT value FROM bench_prices WHERE symbol=? AND ts>? ORDER BY ts LIMIT 1", (symbol, start)).fetchone()
    b = db.execute("SELECT value FROM bench_prices WHERE symbol=? AND ts<=? ORDER BY ts DESC LIMIT 1", (symbol, end)).fetchone()
    if not a or not b or not a["value"]:
        return None
    return (b["value"] / a["value"] - 1) * 100


def challenge_status(db, user, start, end, live_total=None):
    """Avancement des défis entre deux timestamps. Retourne {clé: {done, text}} ; done=None si non évaluable (indice absent)."""
    uid = user["id"]
    base = _total_at(db, uid, start, user["initial_cash"])
    last = live_total if live_total is not None else _total_at(db, uid, end, None)
    ret = (last / base - 1) * 100 if base and last is not None else None
    n_orders = db.execute("SELECT COUNT(*) FROM transactions WHERE user_id=? AND ts>? AND ts<=?", (uid, start, end)).fetchone()[0]
    ever = db.execute("SELECT 1 FROM transactions WHERE user_id=? AND ts<=? LIMIT 1", (uid, end)).fetchone() is not None
    mk = db.execute("SELECT COUNT(DISTINCT a.market) FROM transactions t JOIN assets a ON a.id=t.asset_id "
                    "WHERE t.user_id=? AND t.side='buy' AND t.ts>? AND t.ts<=?", (uid, start, end)).fetchone()[0]
    out = {}
    for key, *_ in CHALLENGES:
        if key in _BENCH:
            br = _bench_return(db, _BENCH[key], start, end)
            if br is None or ret is None:
                out[key] = {"done": None, "me": ret, "ref": None}
            else:
                out[key] = {"done": bool(ever and ret > br), "me": ret, "ref": br}
        elif key == "in_green":
            out[key] = {"done": None if ret is None else ret > 0, "me": ret}
        elif key == "active3":
            out[key] = {"done": n_orders >= 3, "n": n_orders, "target": 3}
        elif key == "explorer":
            out[key] = {"done": mk >= 3, "n": mk, "target": 3}
    return out


def current_week(db, user, tz):
    st = period_start(tz, "week")
    start = int(st.timestamp())
    total = game.summary(db, user)["total"]
    return week_id(st), challenge_status(db, user, start, int(time.time()), live_total=total)


def finalize_challenges(db, tz):
    """Fige la semaine écoulée : enregistre les défis réussis et prévient les joueurs (une seule fois par semaine)."""
    end_dt = period_start(tz, "week")
    begin_dt = end_dt - timedelta(days=7)
    wk = week_id(begin_dt)
    if db.execute("SELECT 1 FROM challenge_weeks WHERE week=?", (wk,)).fetchone():
        return "semaine déjà figée"
    start, end = int(begin_dt.timestamp()), int(end_dt.timestamp())
    names = {k: n for k, _, n, _ in CHALLENGES}
    won = []
    with tx(db):
        for u in db.execute("SELECT * FROM users WHERE is_active=1 AND created_at < ?", (end,)).fetchall():
            for key, st in challenge_status(db, u, start, end).items():
                if st["done"]:
                    db.execute("INSERT OR IGNORE INTO challenge_wins VALUES (?,?,?,?)", (u["id"], wk, key, int(time.time())))
                    won.append((u["id"], names[key]))
        db.execute("INSERT INTO challenge_weeks VALUES (?,?)", (wk, int(time.time())))
    for uid, name in won:   # notifications (et emails) hors de la transaction d'écriture
        game.notify(db, uid, "Défi hebdomadaire réussi : {c} ({w}).", url="/challenges", c=name, w=wk)
    return f"{wk} : {len(won)} défi(s) réussi(s)"
