"""Fournisseurs de cours + mise à jour horaire des prix."""
import logging
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor

from .db import audit, tx

log = logging.getLogger("finsim.market")

# (symbole, nom, marché, type, devise)
SEED_ASSETS = [
    # France (Euronext Paris)
    ("MC.PA", "LVMH", "FR", "stock", "EUR"), ("OR.PA", "L'Oréal", "FR", "stock", "EUR"),
    ("TTE.PA", "TotalEnergies", "FR", "stock", "EUR"), ("SAN.PA", "Sanofi", "FR", "stock", "EUR"),
    ("AIR.PA", "Airbus", "FR", "stock", "EUR"), ("BNP.PA", "BNP Paribas", "FR", "stock", "EUR"),
    ("SU.PA", "Schneider Electric", "FR", "stock", "EUR"), ("AI.PA", "Air Liquide", "FR", "stock", "EUR"),
    ("RMS.PA", "Hermès", "FR", "stock", "EUR"), ("CAP.PA", "Capgemini", "FR", "stock", "EUR"),
    ("ORA.PA", "Orange", "FR", "stock", "EUR"), ("DG.PA", "Vinci", "FR", "stock", "EUR"),
    ("GLE.PA", "Société Générale", "FR", "stock", "EUR"), ("STMPA.PA", "STMicroelectronics", "FR", "stock", "EUR"),
    # USA
    ("AAPL", "Apple", "US", "stock", "USD"), ("MSFT", "Microsoft", "US", "stock", "USD"),
    ("NVDA", "NVIDIA", "US", "stock", "USD"), ("AMZN", "Amazon", "US", "stock", "USD"),
    ("GOOGL", "Alphabet", "US", "stock", "USD"), ("META", "Meta Platforms", "US", "stock", "USD"),
    ("TSLA", "Tesla", "US", "stock", "USD"), ("JPM", "JPMorgan Chase", "US", "stock", "USD"),
    ("KO", "Coca-Cola", "US", "stock", "USD"), ("NFLX", "Netflix", "US", "stock", "USD"),
    # Allemagne (Xetra)
    ("SAP.DE", "SAP", "DE", "stock", "EUR"), ("SIE.DE", "Siemens", "DE", "stock", "EUR"),
    ("ALV.DE", "Allianz", "DE", "stock", "EUR"), ("DTE.DE", "Deutsche Telekom", "DE", "stock", "EUR"),
    ("BMW.DE", "BMW", "DE", "stock", "EUR"), ("VOW3.DE", "Volkswagen", "DE", "stock", "EUR"),
    ("MBG.DE", "Mercedes-Benz", "DE", "stock", "EUR"), ("ADS.DE", "Adidas", "DE", "stock", "EUR"),
    ("IFX.DE", "Infineon", "DE", "stock", "EUR"),
    # Royaume-Uni (LSE, cotés en pence = GBX)
    ("SHEL.L", "Shell", "UK", "stock", "GBX"), ("AZN.L", "AstraZeneca", "UK", "stock", "GBX"),
    ("HSBA.L", "HSBC", "UK", "stock", "GBX"), ("ULVR.L", "Unilever", "UK", "stock", "GBX"),
    ("BP.L", "BP", "UK", "stock", "GBX"), ("GSK.L", "GSK", "UK", "stock", "GBX"),
    ("RR.L", "Rolls-Royce", "UK", "stock", "GBX"), ("BARC.L", "Barclays", "UK", "stock", "GBX"),
    # Crypto
    ("BTC-USD", "Bitcoin", "CRYPTO", "crypto", "USD"), ("XMR-USD", "Monero", "CRYPTO", "crypto", "USD"),
    ("ETH-USD", "Ethereum", "CRYPTO", "crypto", "USD"), ("SOL-USD", "Solana", "CRYPTO", "crypto", "USD"),
    ("LTC-USD", "Litecoin", "CRYPTO", "crypto", "USD"),
]

MARKETS = {"FR": "France", "US": "États-Unis", "DE": "Allemagne", "UK": "Royaume-Uni", "CRYPTO": "Crypto"}

_MOCK_BASE = {"BTC-USD": 95000, "XMR-USD": 210, "ETH-USD": 3400, "SOL-USD": 190, "LTC-USD": 105,
              "MC.PA": 600, "RMS.PA": 2300, "OR.PA": 380, "AAPL": 240, "MSFT": 430, "NVDA": 135,
              "AMZN": 220, "GOOGL": 190, "META": 600, "TSLA": 420, "SAP.DE": 240, "SHEL.L": 2600,
              "AZN.L": 11000, "HSBA.L": 800}
_MOCK_FX = {"EUR": 1.0, "USD": 1 / 1.05, "GBP": 1.2, "GBX": 0.012}


def seed_assets(db):
    for sym, name, market, kind, cur in SEED_ASSETS:
        db.execute("INSERT OR IGNORE INTO assets(symbol,name,market,kind,currency) VALUES (?,?,?,?,?)",
                   (sym, name, market, kind, cur))


# ------------------------------------------------------------------ fournisseurs
_US_EX = {"NMS", "NYQ", "NGM", "NCM", "ASE", "PCX", "BTS", "NYS", "NAS", "NIM"}
_SUFFIX = {".PA": "FR", ".DE": "DE", ".L": "UK"}


def classify(q):
    """Résultat de recherche Yahoo -> marché du jeu (FR/US/DE/UK/CRYPTO) ou None si non supporté."""
    sym, typ, ex = (q.get("symbol") or "").upper(), q.get("quoteType"), q.get("exchange")
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,14}", sym):
        return None
    if typ == "CRYPTOCURRENCY":
        return "CRYPTO" if sym.endswith(("-USD", "-EUR")) else None
    if typ not in ("EQUITY", "ETF"):
        return None
    for suf, m in _SUFFIX.items():
        if sym.endswith(suf):
            return m
    return "US" if "." not in sym and ex in _US_EX else None


class MockProvider:
    """Marche aléatoire : démo et tests, sans réseau."""
    name = "mock"

    def fx(self, currencies):
        return {c: _MOCK_FX.get(c, 1.0) for c in currencies}

    def quotes(self, assets):
        out = {}
        for a in assets:
            last = a["last_price_native"] or _MOCK_BASE.get(a["symbol"]) or random.uniform(20, 300)
            vol = 0.015 if a["kind"] == "crypto" else 0.006
            out[a["symbol"]] = max(0.01, last * (1 + random.gauss(0, vol)))
        return out

    def search(self, query):
        return []

    def lookup(self, symbol):
        return {"currency": "USD", "price": _MOCK_BASE.get(symbol, 100.0)}

    def dividends(self, asset):
        return []

    def history(self, asset, days=7):
        """Historique fictif (marche aléatoire) pour que les graphiques ne soient pas vides."""
        vol = 0.015 if asset["kind"] == "crypto" else 0.006
        price = asset["last_price_native"] or _MOCK_BASE.get(asset["symbol"]) or 100.0
        now = int(time.time()) // 3600 * 3600
        out = []
        for i in range(1, days * 24):
            price = max(0.01, price * (1 + random.gauss(0, vol)))
            out.append((now - i * 3600, price))
        return out


class YahooProvider:
    name = "yahoo"

    def __init__(self, insecure=False):
        self.insecure = insecure  # LOCALMODE : ne pas vérifier les certificats (proxy Zscaler)
        self._session = None

    def _ticker(self, symbol):
        import yfinance as yf
        if not self.insecure:
            return yf.Ticker(symbol)
        return yf.Ticker(symbol, session=self._get_session())

    def _get_session(self):
        if self._session is None:
            from curl_cffi import requests as cr
            self._session = cr.Session(impersonate="chrome", verify=False)
        return self._session

    def search(self, query):
        import yfinance as yf
        s = yf.Search(query, max_results=10, news_count=0, lists_count=0, recommended=0, raise_errors=False,
                      **({"session": self._get_session()} if self.insecure else {}))
        out = []
        for q in s.quotes:
            m = classify(q)
            if m:
                out.append({"symbol": q["symbol"].upper(), "name": (q.get("longname") or q.get("shortname") or q["symbol"])[:60],
                            "market": m})
        return out

    def lookup(self, symbol):
        info = self._ticker(symbol).fast_info
        price, cur = info["last_price"], info["currency"]
        if not price or not cur:
            return None
        return {"currency": "GBX" if cur == "GBp" else cur.upper(), "price": float(price)}

    def dividends(self, asset):
        """[(timestamp de détachement, montant par action en devise d'origine)]"""
        ser = self._ticker(asset["symbol"]).dividends
        return [(int(ts.timestamp()), float(v)) for ts, v in ser.items()] if ser is not None else []

    def fx(self, currencies):
        import yfinance as yf
        out = {}
        for c in currencies:
            if c == "EUR":
                out[c] = 1.0
                continue
            base, div = ("GBP", 100.0) if c == "GBX" else (c, 1.0)
            try:
                rate = self._ticker(f"EUR{base}=X").fast_info["last_price"]
                if rate and rate > 0:
                    out[c] = 1.0 / rate / div
            except Exception as e:  # noqa: BLE001
                log.warning("FX %s indisponible: %s", c, e)
        return out

    def quotes(self, assets):
        import yfinance as yf

        def one(a):
            try:
                p = self._ticker(a["symbol"]).fast_info["last_price"]
                return a["symbol"], float(p) if p and p > 0 else None
            except Exception as e:  # noqa: BLE001
                log.warning("Cours %s indisponible: %s", a["symbol"], e)
                return a["symbol"], None
        with ThreadPoolExecutor(max_workers=8) as ex:
            return {s: p for s, p in ex.map(one, assets) if p is not None}

    def history(self, asset, days=7):
        import yfinance as yf
        try:
            h = self._ticker(asset["symbol"]).history(period=f"{days}d", interval="1h")["Close"].dropna()
            return [(int(ts.timestamp()), float(v)) for ts, v in h.items()]
        except Exception as e:  # noqa: BLE001
            log.warning("Historique %s indisponible: %s", asset["symbol"], e)
            return None


def get_provider(name, localmode=False):
    return MockProvider() if name == "mock" else YahooProvider(insecure=localmode)


# ------------------------------------------------------------------ jobs
def run_job(db, name, fn):
    """Exécute fn(db) et trace le résultat dans job_runs (supervision admin)."""
    cur = db.execute("INSERT INTO job_runs(name,started_at,status) VALUES (?,?,?)",
                     (name, int(time.time()), "running"))
    rid = cur.lastrowid
    try:
        msg = fn(db) or "ok"
        status = "ok"
    except Exception as e:  # noqa: BLE001
        log.exception("job %s", name)
        status, msg = "error", f"{type(e).__name__}: {e}"
    db.execute("UPDATE job_runs SET finished_at=?, status=?, message=? WHERE id=?",
               (int(time.time()), status, msg[:500], rid))
    return status == "ok"


def update_prices(db, provider, only_ids=None):
    now = int(time.time())
    assets = [a for a in db.execute("SELECT * FROM assets WHERE enabled=1").fetchall()
              if only_ids is None or a["id"] in only_ids]
    currencies = {a["currency"] for a in assets} | {"EUR"}
    fx = provider.fx(currencies)
    with tx(db):
        for c, r in fx.items():
            db.execute("INSERT INTO fx(currency,to_eur,ts) VALUES (?,?,?) "
                       "ON CONFLICT(currency) DO UPDATE SET to_eur=excluded.to_eur, ts=excluded.ts", (c, r, now))
    rates = {r["currency"]: r["to_eur"] for r in db.execute("SELECT currency,to_eur FROM fx")}
    quotes = provider.quotes(assets)
    ok = 0
    for a in assets:
        native = quotes.get(a["symbol"])
        rate = rates.get(a["currency"])
        if native is None or rate is None:
            continue
        eur = round(native * rate, 6)
        with tx(db):
            # historique initial (une seule fois) pour que les graphiques ne soient pas vides
            n = db.execute("SELECT COUNT(*) FROM prices WHERE asset_id=?", (a["id"],)).fetchone()[0]
            if n < 2:
                hist = provider.history(a)
                if hist:
                    for ts, v in hist:
                        db.execute("INSERT OR IGNORE INTO prices(asset_id,ts,price_eur) VALUES (?,?,?)",
                                   (a["id"], ts, round(v * rate, 6)))
            db.execute("UPDATE assets SET last_price_native=?, last_price_eur=?, last_update=? WHERE id=?",
                       (native, eur, now, a["id"]))
            db.execute("INSERT OR REPLACE INTO prices(asset_id,ts,price_eur) VALUES (?,?,?)", (a["id"], now, eur))
        ok += 1
    return f"{ok}/{len(assets)} cours mis à jour ({provider.name})"


def update_benchmarks(db, provider):
    """Indices de référence (CAC 40, S&P 500…) : valeur native, utilisée seulement pour comparer des performances en %."""
    now = int(time.time())
    bms = db.execute("SELECT symbol FROM benchmarks WHERE enabled=1").fetchall()
    fake = [{"symbol": b["symbol"], "kind": "stock", "last_price_native": None} for b in bms]
    quotes = provider.quotes(fake)
    ok = 0
    for a in fake:
        v = quotes.get(a["symbol"])
        if v is None:
            continue
        with tx(db):
            n = db.execute("SELECT COUNT(*) FROM bench_prices WHERE symbol=?", (a["symbol"],)).fetchone()[0]
            if n < 2:   # historique initial (7 jours) pour que la comparaison ne soit pas vide
                a["last_price_native"] = v
                for ts, hv in (provider.history(a, days=30) or []):
                    db.execute("INSERT OR IGNORE INTO bench_prices(symbol,ts,value) VALUES (?,?,?)", (a["symbol"], ts, hv))
            db.execute("INSERT OR REPLACE INTO bench_prices(symbol,ts,value) VALUES (?,?,?)", (a["symbol"], now, v))
        ok += 1
    return f"{ok}/{len(fake)} indices mis à jour"


def hourly_update(app):
    from . import features, game
    from .db import connect, job_lock
    db = connect(app.config["DATABASE"])
    try:
        with job_lock(db, "hourly_update") as got:
            if not got:
                log.info("hourly_update déjà en cours dans un autre processus : ignoré")
                return
            provider = get_provider(app.config["MARKET_PROVIDER"], app.config["LOCALMODE"])
            with app.app_context():  # nécessaire pour l'envoi des notifications par email
                run_job(db, "prix", lambda d: update_prices(d, provider))
                run_job(db, "indices", lambda d: update_benchmarks(d, provider))
                run_job(db, "ordres", game.run_conditional_orders)
                run_job(db, "alertes", features.check_price_alerts)
                last = db.execute("SELECT MAX(started_at) m FROM job_runs WHERE name='dividendes'").fetchone()["m"]
                if not last or last < time.time() - 20 * 3600:   # une fois par jour
                    run_job(db, "dividendes", lambda d: features.pay_dividends(d, provider))
                run_job(db, "snapshots", game.snapshot_all)
    finally:
        db.close()


def queued_update(app):
    """Minute 6 de chaque heure : exécute les ordres en file dès que la séance est lancée (le cours d'ouverture est
    exploitable 5 min après l'ouverture), sans attendre la mise à jour horaire suivante."""
    from . import game, hours
    from .db import connect, job_lock
    db = connect(app.config["DATABASE"])
    try:
        rows = db.execute("SELECT DISTINCT a.id, a.market FROM conditional_orders o JOIN assets a ON a.id=o.asset_id "
                          "WHERE o.status='pending' AND o.kind IN ('queued_buy','queued_sell')").fetchall()
        now = time.time()
        ids = {r["id"] for r in rows if hours.is_open(r["market"], now) and hours.last_open(r["market"], now) + game.PRICE_SETTLE <= now}
        if not ids:
            return
        with job_lock(db, "queued_update") as got:
            if not got:
                return
            provider = get_provider(app.config["MARKET_PROVIDER"], app.config["LOCALMODE"])
            with app.app_context():
                run_job(db, "prix (ouverture)", lambda d: update_prices(d, provider, only_ids=ids))
                run_job(db, "ordres", game.run_conditional_orders)
    finally:
        db.close()


def daily_ranking(app):
    from . import features, game
    from .db import connect, job_lock
    db = connect(app.config["DATABASE"])
    try:
        with job_lock(db, "daily_ranking") as got:
            if not got:
                log.info("daily_ranking déjà en cours dans un autre processus : ignoré")
                return
            with app.app_context():
                run_job(db, "classement", lambda d: game.compute_daily_ranking(d, app.config["TIMEZONE"]))
                run_job(db, "saisons", lambda d: features.finalize_seasons(d, app.config["TIMEZONE"]))
                run_job(db, "défis", lambda d: features.finalize_challenges(d, app.config["TIMEZONE"]))
    finally:
        db.close()


def provider_for(app):
    p = app.extensions.get("market_provider")
    if p is None:
        p = app.extensions["market_provider"] = get_provider(app.config["MARKET_PROVIDER"], app.config["LOCALMODE"])
    return p
