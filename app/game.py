"""Règles du jeu : ordres, valorisation, snapshots, classements."""
import math
import secrets
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from .db import audit, get_setting, tx

EPS = 1e-9


PRICE_SETTLE = 300  # secondes : le cours doit dater d'au moins 5 min après l'ouverture


def trade_block(db, a, now=None):
    """None si l'actif est négociable, sinon (message, kwargs). Même règle pour ordres manuels et automatiques."""
    from . import hours
    now = now or time.time()
    if not a["last_price_eur"] or not a["last_update"]:
        return ("Actif indisponible ou sans cours.", {})
    if a["kind"] == "stock" and get_setting(db, "enforce_market_hours") == "1":
        if not hours.is_open(a["market"], now):
            nxt = hours.next_open(a["market"], now)
            return ("Marché fermé : ouverture {when}.", {"when": nxt.strftime("%Y-%m-%d %H:%M") + " (" + nxt.tzname() + ")" if nxt else "—"})
    limit_h = float(get_setting(db, "stale_hours"))
    if now - a["last_update"] > limit_h * 3600:
        return ("Cours périmé (non mis à jour depuis plus de {h} h) : ordre refusé.", {"h": f"{limit_h:g}"})
    if a["kind"] == "stock" and get_setting(db, "enforce_market_hours") == "1" \
            and a["last_update"] < hours.last_open(a["market"], now) + PRICE_SETTLE:
        return ("Ouverture en cours : en attente du premier cours de la séance (mise à jour à l'heure pile).", {})
    return None


def is_stale(db, a, now=None):
    """Cours non rafraîchi alors qu'il devrait l'être (marché ouvert ou crypto)."""
    from . import hours
    now = now or time.time()
    if not a["last_update"]:
        return True
    if a["kind"] == "stock" and not hours.is_open(a["market"], now):
        return False
    return now - a["last_update"] > float(get_setting(db, "stale_hours")) * 3600


class TradeError(Exception):
    """msg = clé de traduction (str.format avec kw)."""
    def __init__(self, msg, **kw):
        super().__init__(msg)
        self.msg, self.kw = msg, kw


# ------------------------------------------------------------------ notifications
def t_fr(msg, **kw):
    return msg.format(**kw) if kw else msg


def notify(db, user_id, msg, url=None, _email=True, _push=None, **kw):
    """Notification dans l'application (msgid français + paramètres) et email si activé par le joueur (et _email)."""
    import json
    db.execute("INSERT INTO notifications(user_id,ts,msg,params,url) VALUES (?,?,?,?,?)",
               (user_id, int(time.time()), msg, json.dumps(kw), url))
    try:
        from flask import has_app_context
        if not has_app_context():
            return
        if _push if _push is not None else _email:   # les ordres passés à la main n'envoient ni email ni push
            from . import push
            from .translations import EN as _EN
            link = url or "/notifications"
            push.notify_user(db, user_id, {"fr": t_fr(msg, **kw), "en": t_fr(_EN.get(msg, msg), **kw)}, link)
        if not _email:
            return
        u = db.execute("SELECT email, notify_email FROM users WHERE id=?", (user_id,)).fetchone()
        if u and u["notify_email"]:
            from .translations import EN
            from .security import send_email
            fr, en = t_fr(msg, **kw), t_fr(EN.get(msg, msg), **kw)
            # Pas de lien : certains fournisseurs rejettent les emails pointant vers un domaine récent
            send_email(u["email"], "Boursico · " + fr[:70], f"{fr}\n{en}\n")
    except Exception:  # noqa: BLE001 - une notification ne doit jamais bloquer un ordre
        import logging
        logging.getLogger("finsim").exception("notification")


# ------------------------------------------------------------------ joueurs
def delete_account(db, user_id, ip=None):
    """Supprime définitivement un compte et toutes ses données (cascade SQL). Les équipes et ligues dont le joueur est chef/propriétaire
    passent au membre le plus ancien ; elles ne sont supprimées que s'il n'y a personne d'autre. Les journaux d'audit sont anonymisés."""
    with tx(db):
        u = db.execute("SELECT email FROM users WHERE id=?", (user_id,)).fetchone()
        if not u:
            return False
        for tbl, col, members, key in (("teams", "leader_id", "team_members", "team_id"), ("leagues", "owner_id", "league_members", "league_id")):
            for row in db.execute(f"SELECT id FROM {tbl} WHERE {col}=?", (user_id,)).fetchall():
                nxt = db.execute(f"SELECT user_id FROM {members} WHERE {key}=? AND user_id<>? ORDER BY joined_at, user_id LIMIT 1",
                                 (row["id"], user_id)).fetchone()
                if nxt:
                    db.execute(f"UPDATE {tbl} SET {col}=? WHERE id=?", (nxt["user_id"], row["id"]))
        db.execute("DELETE FROM login_codes WHERE lower(email)=lower(?)", (u["email"],))
        db.execute("UPDATE audit_log SET user_id=NULL, ip=NULL WHERE user_id=?", (user_id,))
        db.execute("DELETE FROM users WHERE id=?", (user_id,))
        audit(db, "account.deleted", None, None, None)  # sans IP ni identifiant : seule la trace de l'événement reste
    return True


def create_user(db, email):
    cash = float(get_setting(db, "starting_cash"))
    for _ in range(50):
        handle = f"{secrets.randbelow(9000) + 1000}"
        try:
            cur = db.execute(
                "INSERT INTO users(email,handle,cash,initial_cash,created_at) VALUES (?,?,?,?,?)",
                (email, handle, cash, cash, int(time.time())))
            snapshot_user(db, cur.lastrowid)
            return db.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
        except Exception as e:  # collision de handle
            if "handle" not in str(e) and "UNIQUE" not in str(e):
                raise
            if db.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
                raise
    raise RuntimeError("impossible de générer un identifiant")


def public_name(u):
    """Nom affiché publiquement : pseudo si profil public, sinon User#xxxx.
    Un visiteur non connecté ne voit que des noms anonymes (User#xxxx), même pour les profils publics."""
    from flask import g, has_request_context
    if has_request_context() and not g.get("user"):
        return f"User#{u['handle']}"
    if u["is_public"] and u["display_name"]:
        return u["display_name"]
    return f"User#{u['handle']}"


def reset_player(db, user_id):
    with tx(db):
        u = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        cash = float(get_setting(db, "starting_cash"))
        for t in ("positions", "transactions", "snapshots", "daily_rankings", "dividend_payments", "conditional_orders", "price_alerts", "watchlist"):
            db.execute(f"DELETE FROM {t} WHERE user_id=?", (user_id,))
        db.execute("UPDATE users SET cash=?, initial_cash=? WHERE id=?", (cash, cash, u["id"]))


# ------------------------------------------------------------------ ordres
def _parse_qty(raw, kind):
    try:
        q = float(str(raw).replace(",", "."))
    except ValueError:
        raise TradeError("Quantité invalide.")
    if not math.isfinite(q) or q <= 0 or q > 1e9:
        raise TradeError("Quantité invalide.")
    if kind == "stock":
        if abs(q - round(q)) > EPS:
            raise TradeError("Les actions s'achètent par quantité entière.")
        return float(round(q))
    q = round(q, 8)
    if q <= 0:
        raise TradeError("Quantité trop petite.")
    return q


def exec_price(db, a, side):
    """Cours d'exécution : cours constaté ± demi-écart achat/vente (spread)."""
    half = float(get_setting(db, "spread_pct")) / 200
    return a["last_price_eur"] * (1 + half if side == "buy" else 1 - half)


def fee_rate(db, a):
    """Frais en % : courtage, + frais de change sur les actions cotées hors euro."""
    rate = float(get_setting(db, "fee_pct"))
    if a["kind"] == "stock" and a["currency"] != "EUR":
        rate += float(get_setting(db, "fx_fee_pct"))
    return rate


def _buy_estimate(db, o, price_eur):
    """Coût maximal estimé d'un achat en attente : quantité × cours (± demi-écart) + frais."""
    half = float(get_setting(db, "spread_pct")) / 200
    rate = float(get_setting(db, "fee_pct"))
    if o["akind"] == "stock" and o["currency"] != "EUR":
        rate += float(get_setting(db, "fx_fee_pct"))
    return o["quantity"] * price_eur * (1 + half) * (1 + rate / 100)


def reserved_cash(db, user_id):
    """Liquidités réservées par les achats programmés (achat limite et achat à l'ouverture) en attente.
    Elles restent dans `cash` (la valeur totale ne change pas) mais ne sont plus disponibles pour d'autres achats."""
    total = 0.0
    for o in db.execute("SELECT o.kind, o.quantity, o.trigger_price_eur, a.kind AS akind, a.currency, a.last_price_eur "
                        "FROM conditional_orders o JOIN assets a ON a.id=o.asset_id "
                        "WHERE o.user_id=? AND o.status='pending' AND o.kind IN ('limit_buy','queued_buy')", (user_id,)):
        price = o["trigger_price_eur"] if o["kind"] == "limit_buy" else (o["last_price_eur"] or 0)
        total += _buy_estimate(db, o, price)
    return total


def available_cash(db, user_id):
    c = db.execute("SELECT cash FROM users WHERE id=?", (user_id,)).fetchone()
    return max(0.0, (c["cash"] if c else 0.0) - reserved_cash(db, user_id))


def _reserve_check(db, user_id, cost):
    avail = available_cash(db, user_id)
    if cost > avail + EPS:
        raise TradeError("Liquidités insuffisantes : {total} € requis, {cash} € disponibles.",
                         total=f"{cost:,.2f}", cash=f"{avail:,.2f}")


def place_order(db, user_id, asset_id, side, raw_qty, ip=None, check_reserve=True):
    if side not in ("buy", "sell"):
        raise TradeError("Ordre invalide.")
    with tx(db):
        a = db.execute("SELECT * FROM assets WHERE id=? AND enabled=1", (asset_id,)).fetchone()
        if not a or not a["last_price_eur"]:
            raise TradeError("Actif indisponible ou sans cours.")
        blocked = trade_block(db, a)
        if blocked:
            raise TradeError(blocked[0], **blocked[1])
        u = db.execute("SELECT * FROM users WHERE id=? AND is_active=1", (user_id,)).fetchone()
        if not u:
            raise TradeError("Compte inactif.")
        qty = _parse_qty(raw_qty, a["kind"])
        price = exec_price(db, a, side)
        gross = qty * price
        fee = gross * fee_rate(db, a) / 100
        pos = db.execute("SELECT * FROM positions WHERE user_id=? AND asset_id=?", (user_id, asset_id)).fetchone()
        if side == "buy":
            total = gross + fee
            if total > u["cash"] + EPS:
                raise TradeError("Liquidités insuffisantes : {total} € requis, {cash} € disponibles.",
                                 total=f"{total:,.2f}", cash=f"{u['cash']:,.2f}")
            if check_reserve:   # les achats programmés en attente réservent des liquidités
                _reserve_check(db, user_id, total)
            db.execute("UPDATE users SET cash=cash-? WHERE id=?", (total, user_id))
            if pos:
                nq = pos["quantity"] + qty
                avg = (pos["quantity"] * pos["avg_cost_eur"] + gross) / nq
                db.execute("UPDATE positions SET quantity=?, avg_cost_eur=? WHERE user_id=? AND asset_id=?",
                           (nq, avg, user_id, asset_id))
            else:
                db.execute("INSERT INTO positions VALUES (?,?,?,?)", (user_id, asset_id, qty, price))
        else:
            if not pos or qty > pos["quantity"] + EPS:
                raise TradeError("Quantité supérieure à votre position.")
            nq = pos["quantity"] - qty
            db.execute("UPDATE users SET cash=cash+? WHERE id=?", (gross - fee, user_id))
            if nq < 1e-8:
                db.execute("DELETE FROM positions WHERE user_id=? AND asset_id=?", (user_id, asset_id))
            else:
                db.execute("UPDATE positions SET quantity=? WHERE user_id=? AND asset_id=?", (nq, user_id, asset_id))
        db.execute("INSERT INTO transactions(user_id,asset_id,side,quantity,price_eur,fee_eur,ts) VALUES (?,?,?,?,?,?,?)",
                   (user_id, asset_id, side, qty, price, fee, int(time.time())))
        audit(db, f"trade.{side}", user_id, ip, f"{a['symbol']} x{qty} @ {price:.4f}")
        snapshot_user(db, user_id)
    return a, qty, price, fee


# ------------------------------------------------------------------ ordres conditionnels (vente si cours >= seuil)
MAX_PENDING = 20


def create_conditional(db, user_id, asset_id, raw_trigger, raw_percent, kind="take_profit"):
    if kind not in ("take_profit", "stop_loss"):
        raise TradeError("Valeurs invalides.")
    try:
        trig = float(str(raw_trigger).replace(",", "."))
        pct = int(str(raw_percent).strip())
    except ValueError:
        raise TradeError("Valeurs invalides.")
    if not math.isfinite(trig) or trig <= 0 or trig > 1e12 or not 1 <= pct <= 100:
        raise TradeError("Valeurs invalides.")
    with tx(db):
        a = db.execute("SELECT * FROM assets WHERE id=? AND enabled=1", (asset_id,)).fetchone()
        pos = db.execute("SELECT quantity FROM positions WHERE user_id=? AND asset_id=?", (user_id, asset_id)).fetchone()
        if not a or not pos:
            raise TradeError("Vous ne détenez pas cet actif.")
        if a["last_price_eur"] and kind == "take_profit" and trig <= a["last_price_eur"]:
            raise TradeError("Le prix déclencheur doit être supérieur au cours actuel ({p} €).",
                             p=f"{a['last_price_eur']:,.2f}")
        if a["last_price_eur"] and kind == "stop_loss" and trig >= a["last_price_eur"]:
            raise TradeError("Pour un stop-loss, le prix déclencheur doit être inférieur au cours actuel ({p} €).",
                             p=f"{a['last_price_eur']:,.2f}")
        if db.execute("SELECT COUNT(*) FROM conditional_orders WHERE user_id=? AND status='pending'",
                      (user_id,)).fetchone()[0] >= MAX_PENDING:
            raise TradeError("Trop d'ordres en attente (max {n}).", n=MAX_PENDING)
        db.execute("INSERT INTO conditional_orders(user_id,asset_id,kind,trigger_price_eur,percent,created_at) VALUES (?,?,?,?,?,?)",
                   (user_id, asset_id, kind, trig, pct, int(time.time())))
        audit(db, "order.conditional.created", user_id, None,
              f"{a['symbol']} {'>=' if kind == 'take_profit' else '<='} {trig} sell {pct}% ({kind})")


def create_limit_buy(db, user_id, asset_id, raw_qty, raw_trigger):
    """Ordre limite d'achat : achète `qty` dès que le cours est <= seuil."""
    try:
        trig = float(str(raw_trigger).replace(",", "."))
    except ValueError:
        raise TradeError("Valeurs invalides.")
    if not math.isfinite(trig) or trig <= 0 or trig > 1e12:
        raise TradeError("Valeurs invalides.")
    with tx(db):
        a = db.execute("SELECT * FROM assets WHERE id=? AND enabled=1", (asset_id,)).fetchone()
        if not a or not a["last_price_eur"]:
            raise TradeError("Actif indisponible ou sans cours.")
        qty = _parse_qty(raw_qty, a["kind"])
        if trig >= a["last_price_eur"]:
            raise TradeError("Pour un achat limite, le prix doit être inférieur au cours actuel ({p} €).",
                             p=f"{a['last_price_eur']:,.2f}")
        if db.execute("SELECT COUNT(*) FROM conditional_orders WHERE user_id=? AND status='pending'",
                      (user_id,)).fetchone()[0] >= MAX_PENDING:
            raise TradeError("Trop d'ordres en attente (max {n}).", n=MAX_PENDING)
        _reserve_check(db, user_id, _buy_estimate(db, {"quantity": qty, "akind": a["kind"], "currency": a["currency"]}, trig))
        db.execute("INSERT INTO conditional_orders(user_id,asset_id,kind,trigger_price_eur,percent,quantity,created_at) "
                   "VALUES (?,?,?,?,?,?,?)", (user_id, asset_id, "limit_buy", trig, 100, qty, int(time.time())))
        audit(db, "order.conditional.created", user_id, None, f"{a['symbol']} <= {trig} buy {qty} (limit_buy)")


def can_queue(db, a, now=None):
    """Vrai si l'ordre peut être mis en file : action dont la bourse est fermée (ou en cours d'ouverture)."""
    from . import hours
    now = now or time.time()
    if a["kind"] != "stock" or get_setting(db, "enforce_market_hours") != "1" or not a["last_price_eur"]:
        return False
    return not hours.is_open(a["market"], now) or (a["last_update"] or 0) < hours.last_open(a["market"], now) + PRICE_SETTLE


def create_queued_order(db, user_id, asset_id, side, raw_qty):
    """Ordre au marché mis en file pendant la fermeture : exécuté à la première mise à jour après l'ouverture."""
    if side not in ("buy", "sell"):
        raise TradeError("Valeurs invalides.")
    with tx(db):
        a = db.execute("SELECT * FROM assets WHERE id=? AND enabled=1", (asset_id,)).fetchone()
        if not a or not a["last_price_eur"]:
            raise TradeError("Actif indisponible ou sans cours.")
        if not can_queue(db, a):
            raise TradeError("Le marché est ouvert : passez l'ordre directement.")
        qty = _parse_qty(raw_qty, a["kind"])
        if side == "sell":
            pos = db.execute("SELECT quantity FROM positions WHERE user_id=? AND asset_id=?", (user_id, asset_id)).fetchone()
            queued = db.execute("SELECT COALESCE(SUM(quantity),0) FROM conditional_orders WHERE user_id=? AND asset_id=? "
                                "AND kind='queued_sell' AND status='pending'", (user_id, asset_id)).fetchone()[0]
            if not pos or qty + queued > pos["quantity"] + EPS:
                raise TradeError("Quantité insuffisante.")
        if db.execute("SELECT COUNT(*) FROM conditional_orders WHERE user_id=? AND status='pending'",
                      (user_id,)).fetchone()[0] >= MAX_PENDING:
            raise TradeError("Trop d'ordres en attente (max {n}).", n=MAX_PENDING)
        if side == "buy":
            _reserve_check(db, user_id, _buy_estimate(db, {"quantity": qty, "akind": a["kind"], "currency": a["currency"]}, a["last_price_eur"]))
        db.execute("INSERT INTO conditional_orders(user_id,asset_id,kind,trigger_price_eur,percent,quantity,created_at) "
                   "VALUES (?,?,?,?,?,?,?)", (user_id, asset_id, "queued_" + side, 0, 100, qty, int(time.time())))
        audit(db, "order.queued.created", user_id, None, f"{a['symbol']} {side} {qty}")


def cancel_conditional(db, user_id, order_id):
    cur = db.execute("UPDATE conditional_orders SET status='cancelled', done_at=? WHERE id=? AND user_id=? AND status='pending'",
                     (int(time.time()), order_id, user_id))
    return cur.rowcount == 1


def run_conditional_orders(db):
    """Appelé après chaque mise à jour des cours : exécute les ventes dont le seuil est atteint."""
    rows = db.execute(
        "SELECT o.*, a.kind AS akind, a.symbol FROM conditional_orders o JOIN assets a ON a.id=o.asset_id "
        "WHERE o.status='pending' AND a.last_price_eur IS NOT NULL AND "
        "(o.kind IN ('queued_buy','queued_sell') "
        " OR (o.kind='take_profit' AND a.last_price_eur >= o.trigger_price_eur) "
        " OR (o.kind IN ('stop_loss','limit_buy') AND a.last_price_eur <= o.trigger_price_eur)) "
        "ORDER BY (o.kind='queued_sell') DESC, o.id").fetchall()
    done = skipped = 0
    for o in rows:
        now = int(time.time())
        asset = db.execute("SELECT * FROM assets WHERE id=?", (o["asset_id"],)).fetchone()
        if trade_block(db, asset):  # bourse fermée / cours périmé : l'ordre reste en attente
            continue
        if o["kind"] in ("queued_buy", "queued_sell"):
            side = "buy" if o["kind"] == "queued_buy" else "sell"
            qty = o["quantity"]
            if side == "sell":   # la position a pu diminuer depuis : on vend au plus ce qui reste
                pos = db.execute("SELECT quantity FROM positions WHERE user_id=? AND asset_id=?", (o["user_id"], o["asset_id"])).fetchone()
                qty = min(qty, round(pos["quantity"])) if pos else 0
            try:
                if qty <= 0:
                    raise TradeError("Vous ne détenez pas cet actif.")
                a, qty, price, fee = place_order(db, o["user_id"], o["asset_id"], side, qty, check_reserve=False)
            except TradeError as e:
                db.execute("UPDATE conditional_orders SET status='expired', done_at=? WHERE id=?", (now, o["id"]))
                notify(db, o["user_id"], "Ordre en file expiré : {s} ({why}).", s=o["symbol"], why=t_fr(e.msg, **e.kw),
                       url=f"/asset/{o['symbol']}")
                skipped += 1
                continue
            db.execute("UPDATE conditional_orders SET status='executed', done_at=?, done_price_eur=?, done_qty=? WHERE id=?",
                       (now, price, qty, o["id"]))
            audit(db, "order.queued.executed", o["user_id"], None, f"{o['symbol']} {side} x{qty} @ {price:.4f}")
            notify(db, o["user_id"], "Ordre en file exécuté : achat de {q} {s} à {p} €." if side == "buy"
                   else "Ordre en file exécuté : vente de {q} {s} à {p} €.", q=f"{qty:g}", s=o["symbol"],
                   p=f"{price:,.2f}", url=f"/asset/{o['symbol']}")
            done += 1
            continue
        if o["kind"] == "limit_buy":
            try:
                a, qty, price, fee = place_order(db, o["user_id"], o["asset_id"], "buy", o["quantity"], check_reserve=False)
            except TradeError as e:
                db.execute("UPDATE conditional_orders SET status='expired', done_at=? WHERE id=?", (now, o["id"]))
                notify(db, o["user_id"], "Ordre limite d'achat expiré : {s} ({why}).", s=o["symbol"], why=t_fr(e.msg, **e.kw),
                       url=f"/asset/{o['symbol']}")
                skipped += 1
                continue
            db.execute("UPDATE conditional_orders SET status='executed', done_at=?, done_price_eur=?, done_qty=? WHERE id=?",
                       (now, price, qty, o["id"]))
            audit(db, "order.conditional.executed", o["user_id"], None, f"{o['symbol']} buy x{qty} @ {price:.4f}")
            notify(db, o["user_id"], "Ordre limite exécuté : achat de {q} {s} à {p} €.", q=f"{qty:g}", s=o["symbol"],
                   p=f"{price:,.2f}", url=f"/asset/{o['symbol']}")
            done += 1
            continue
        pos = db.execute("SELECT quantity FROM positions WHERE user_id=? AND asset_id=?", (o["user_id"], o["asset_id"])).fetchone()
        if not pos:
            db.execute("UPDATE conditional_orders SET status='expired', done_at=? WHERE id=?", (now, o["id"]))
            skipped += 1
            continue
        q = pos["quantity"] * o["percent"] / 100
        if o["percent"] == 100:
            qty = pos["quantity"] if o["akind"] == "crypto" else round(pos["quantity"])
        elif o["akind"] == "stock":
            qty = min(round(pos["quantity"]), max(1, round(q)))  # actions : quantité entière, au moins 1
        else:
            qty = round(q, 8)
        try:
            a, qty, price, fee = place_order(db, o["user_id"], o["asset_id"], "sell", qty)
        except TradeError:
            db.execute("UPDATE conditional_orders SET status='expired', done_at=? WHERE id=?", (now, o["id"]))
            skipped += 1
            continue
        db.execute("UPDATE conditional_orders SET status='executed', done_at=?, done_price_eur=?, done_qty=? WHERE id=?",
                   (now, price, qty, o["id"]))
        audit(db, "order.conditional.executed", o["user_id"], None, f"{o['symbol']} x{qty} @ {price:.4f}")
        notify(db, o["user_id"], "Vente automatique exécutée : {q} {s} à {p} € ({k}).", q=f"{qty:g}", s=o["symbol"],
               p=f"{price:,.2f}", k="stop-loss" if o["kind"] == "stop_loss" else "take-profit", url=f"/asset/{o['symbol']}")
        done += 1
    return f"{done} ordre(s) conditionnel(s) exécuté(s), {skipped} expiré(s)"


# ------------------------------------------------------------------ valorisation
def portfolio(db, user_id):
    rows = db.execute(
        "SELECT p.quantity, p.avg_cost_eur, a.last_update, a.currency, a.id AS asset_id, a.symbol, a.name, a.market, a.kind, "
        "a.last_price_eur AS price FROM positions p JOIN assets a ON a.id=p.asset_id "
        "WHERE p.user_id=? ORDER BY p.quantity*a.last_price_eur DESC", (user_id,)).fetchall()
    out, pv = [], 0.0
    for r in rows:
        price = r["price"] or r["avg_cost_eur"]
        value = r["quantity"] * price
        cost = r["quantity"] * r["avg_cost_eur"]
        pv += value
        from . import hours
        is_stock = r["kind"] == "stock" and r["market"] in hours.SESSIONS
        out.append({**dict(r), "stale": is_stale(db, r), "open": hours.is_open(r["market"], time.time()) if is_stock else None,
                    "next_open": hours.next_open(r["market"], time.time()) if is_stock else None,
                    "next_close": hours.next_close(r["market"], time.time()) if is_stock else None, "value": value, "pnl": value - cost,
                    "pnl_pct": (value / cost - 1) * 100 if cost else 0.0})
    for p in out:
        p["weight"] = p["value"] / pv * 100 if pv else 0.0
    return out, pv


def summary(db, user):
    pos, pv = portfolio(db, user["id"])
    total = user["cash"] + pv
    pnl = total - user["initial_cash"]
    return {"positions": pos, "positions_value": pv, "cash": user["cash"], "total": total, "pnl": pnl,
            "pnl_pct": pnl / user["initial_cash"] * 100 if user["initial_cash"] else 0.0}


def snapshot_user(db, user_id):
    u = db.execute("SELECT cash FROM users WHERE id=?", (user_id,)).fetchone()
    _, pv = portfolio(db, user_id)
    db.execute("INSERT OR REPLACE INTO snapshots VALUES (?,?,?,?,?)",
               (user_id, int(time.time()), u["cash"], pv, u["cash"] + pv))


def snapshot_all(db):
    now = int(time.time())
    n = 0
    for u in db.execute("SELECT * FROM users WHERE is_active=1").fetchall():
        _, pv = portfolio(db, u["id"])
        db.execute("INSERT OR REPLACE INTO snapshots VALUES (?,?,?,?,?)", (u["id"], now, u["cash"], pv, u["cash"] + pv))
        n += 1
    # purge des prix > 1 an
    db.execute("DELETE FROM prices WHERE ts < ?", (now - 365 * 86400,))
    return f"{n} portefeuilles valorisés"


# ------------------------------------------------------------------ classements
def compute_daily_ranking(db, tz):
    day = datetime.now(ZoneInfo(tz)).strftime("%Y-%m-%d")
    users = db.execute("SELECT * FROM users WHERE is_active=1").fetchall()
    rows = []
    for u in users:
        s = summary(db, u)
        prev = db.execute("SELECT total FROM daily_rankings WHERE user_id=? AND day<? ORDER BY day DESC LIMIT 1",
                          (u["id"], day)).fetchone()
        base = prev["total"] if prev else u["initial_cash"]
        rows.append((u["id"], s["total"], s["pnl_pct"], (s["total"] / base - 1) * 100 if base else 0.0))
    rows.sort(key=lambda r: r[2], reverse=True)
    prev_day = db.execute("SELECT MAX(day) d FROM daily_rankings WHERE day<?", (day,)).fetchone()["d"]
    prev_rank = {r["user_id"]: r["rank"] for r in db.execute("SELECT user_id, rank FROM daily_rankings WHERE day=?", (prev_day,))} if prev_day else {}
    with tx(db):
        db.execute("DELETE FROM daily_rankings WHERE day=?", (day,))
        for i, (uid, total, pct, dpct) in enumerate(rows, 1):
            db.execute("INSERT INTO daily_rankings VALUES (?,?,?,?,?,?)", (day, uid, i, total, pct, dpct))
    notify_rank_moves(db, prev_rank, {uid: i for i, (uid, *_r) in enumerate(rows, 1)})
    return f"Classement {day}: {len(rows)} joueurs"


def notify_rank_moves(db, prev, now, min_move=3):
    """Notifications push (sans e-mail) après le classement quotidien : entrée sur le podium, gain ou perte d'au moins `min_move` places,
    et coéquipier qui vous dépasse. Un seul message par joueur et par jour ; rien au premier classement ni avec moins de 3 joueurs."""
    if not prev or len(now) < 3:
        return 0
    sent = set()

    def send(uid, msg, **kw):
        if uid not in sent:
            sent.add(uid)
            notify(db, uid, msg, url="/leaderboard", _email=False, _push=True, **kw)

    # coéquipier qui vous dépasse (priorité : c'est le plus personnel)
    teams = {}
    for r in db.execute("SELECT team_id, user_id FROM team_members"):
        teams.setdefault(r["team_id"], []).append(r["user_id"])
    names = {}
    for members in teams.values():
        ms = [m for m in members if m in prev and m in now]
        for a in ms:
            for b in ms:
                if a != b and prev[a] < prev[b] and now[a] > now[b]:   # a était devant b, b le dépasse
                    if b not in names:
                        u = db.execute("SELECT * FROM users WHERE id=?", (b,)).fetchone()
                        names[b] = public_name(u)
                    send(a, "{name} vous a dépassé dans votre équipe : vous êtes n°{r}.", name=names[b], r=now[a])
    for uid, r in now.items():
        p = prev.get(uid)
        if p is None:
            continue
        if r <= 3 and r < p:
            send(uid, "Bravo, vous êtes n°{r} au classement !", r=r)
        elif p - r >= min_move:
            send(uid, "Vous gagnez {n} places au classement : n°{r}.", n=p - r, r=r)
        elif r - p >= min_move:
            send(uid, "Vous perdez {n} places au classement : n°{r}.", n=r - p, r=r)
    return len(sent)


def overall_leaderboard(db, limit=50):
    out = []
    for u in db.execute("SELECT * FROM users WHERE is_active=1").fetchall():
        s = summary(db, u)
        out.append({"user": u, "total": s["total"], "pnl_pct": s["pnl_pct"], "name": public_name(u)})
    out.sort(key=lambda r: r["pnl_pct"], reverse=True)
    for i, r in enumerate(out, 1):
        r["rank"] = i
    return out[:limit] if limit else out


def daily_leaderboard(db, limit=50):
    d = db.execute("SELECT MAX(day) d FROM daily_rankings").fetchone()["d"]
    if not d:
        return None, []
    rows = db.execute(
        "SELECT r.*, u.* FROM daily_rankings r JOIN users u ON u.id=r.user_id WHERE r.day=? ORDER BY r.rank LIMIT ?",
        (d, limit)).fetchall()
    return d, [{"rank": r["rank"], "user": r, "name": public_name(r), "total": r["total"],
                "pnl_pct": r["pnl_pct"], "day_pct": r["day_pct"]} for r in rows]
