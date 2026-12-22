import sqlite3
import time
from contextlib import contextmanager

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  email TEXT NOT NULL UNIQUE,
  handle TEXT NOT NULL UNIQUE,           -- xxxx de "User#xxxx"
  display_name TEXT,
  is_public INTEGER NOT NULL DEFAULT 0,
  is_active INTEGER NOT NULL DEFAULT 1,
  cash REAL NOT NULL,
  initial_cash REAL NOT NULL,
  created_at INTEGER NOT NULL,
  last_login INTEGER
);
CREATE TABLE IF NOT EXISTS push_subscriptions (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  endpoint TEXT NOT NULL UNIQUE,
  p256dh TEXT NOT NULL,
  auth TEXT NOT NULL,
  lang TEXT NOT NULL DEFAULT 'fr',
  created_at INTEGER NOT NULL,
  last_ok INTEGER
);
CREATE INDEX IF NOT EXISTS ix_push_user ON push_subscriptions(user_id);
CREATE TABLE IF NOT EXISTS apns_devices (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token TEXT NOT NULL UNIQUE,            -- jeton d'appareil APNs (hexadécimal)
  env TEXT NOT NULL DEFAULT 'production', -- 'sandbox' (build Debug) ou 'production' (TestFlight / App Store)
  lang TEXT NOT NULL DEFAULT 'fr',
  created_at INTEGER NOT NULL,
  last_ok INTEGER
);
CREATE INDEX IF NOT EXISTS ix_apns_user ON apns_devices(user_id);
CREATE TABLE IF NOT EXISTS api_tokens (
  id INTEGER PRIMARY KEY,
  token_hash TEXT NOT NULL UNIQUE,       -- SHA-256 du jeton (le jeton en clair n'est jamais stocké)
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT,
  created_at INTEGER NOT NULL,
  last_used INTEGER,
  expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_api_tokens_user ON api_tokens(user_id);
CREATE TABLE IF NOT EXISTS api_challenges (   -- défis WebAuthn de l'app iOS (pas de cookie de session) : à usage unique, 5 minutes
  id_hash TEXT PRIMARY KEY,
  kind TEXT NOT NULL,                    -- 'register' | 'login'
  user_id INTEGER,
  challenge TEXT NOT NULL,
  expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS login_codes (
  id INTEGER PRIMARY KEY,
  request_hash TEXT NOT NULL UNIQUE,
  code_hash TEXT NOT NULL,
  email TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  used_at INTEGER,
  attempts INTEGER NOT NULL DEFAULT 0,
  ip TEXT
);
CREATE TABLE IF NOT EXISTS credentials (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  credential_id BLOB NOT NULL UNIQUE,
  public_key BLOB NOT NULL,
  sign_count INTEGER NOT NULL DEFAULT 0,
  name TEXT,
  created_at INTEGER NOT NULL,
  last_used INTEGER
);
CREATE TABLE IF NOT EXISTS assets (
  id INTEGER PRIMARY KEY,
  symbol TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  market TEXT NOT NULL,                  -- FR US DE UK CRYPTO
  kind TEXT NOT NULL,                    -- stock | crypto
  currency TEXT NOT NULL,                -- EUR USD GBX ...
  enabled INTEGER NOT NULL DEFAULT 1,
  last_price_eur REAL,
  last_price_native REAL,
  last_update INTEGER
);
CREATE TABLE IF NOT EXISTS prices (
  asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  ts INTEGER NOT NULL,
  price_eur REAL NOT NULL,
  PRIMARY KEY (asset_id, ts)
);
CREATE TABLE IF NOT EXISTS fx (currency TEXT PRIMARY KEY, to_eur REAL NOT NULL, ts INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS positions (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  asset_id INTEGER NOT NULL REFERENCES assets(id),
  quantity REAL NOT NULL,
  avg_cost_eur REAL NOT NULL,
  PRIMARY KEY (user_id, asset_id)
);
CREATE TABLE IF NOT EXISTS transactions (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  asset_id INTEGER NOT NULL REFERENCES assets(id),
  side TEXT NOT NULL CHECK (side IN ('buy','sell')),
  quantity REAL NOT NULL,
  price_eur REAL NOT NULL,
  fee_eur REAL NOT NULL,
  ts INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_tx_user ON transactions(user_id, ts);
CREATE TABLE IF NOT EXISTS snapshots (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  ts INTEGER NOT NULL,
  cash REAL NOT NULL,
  positions_value REAL NOT NULL,
  total REAL NOT NULL,
  PRIMARY KEY (user_id, ts)
);
CREATE TABLE IF NOT EXISTS daily_rankings (
  day TEXT NOT NULL,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  rank INTEGER NOT NULL,
  total REAL NOT NULL,
  pnl_pct REAL NOT NULL,
  day_pct REAL NOT NULL,
  PRIMARY KEY (day, user_id)
);
CREATE TABLE IF NOT EXISTS conditional_orders (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  asset_id INTEGER NOT NULL REFERENCES assets(id),
  kind TEXT NOT NULL DEFAULT 'take_profit', -- take_profit : cours >= seuil | stop_loss : cours <= seuil
  trigger_price_eur REAL NOT NULL,
  percent INTEGER NOT NULL CHECK (percent BETWEEN 1 AND 100),
  status TEXT NOT NULL DEFAULT 'pending', -- pending | executed | cancelled | expired
  created_at INTEGER NOT NULL,
  done_at INTEGER,
  done_price_eur REAL,
  done_qty REAL
);
CREATE INDEX IF NOT EXISTS ix_co_pending ON conditional_orders(status, asset_id);
CREATE TABLE IF NOT EXISTS watchlist (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  created_at INTEGER NOT NULL,
  PRIMARY KEY (user_id, asset_id)
);
CREATE TABLE IF NOT EXISTS price_alerts (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  direction TEXT NOT NULL CHECK (direction IN ('above','below')),
  price_eur REAL NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',   -- pending | fired | cancelled
  created_at INTEGER NOT NULL,
  done_at INTEGER
);
CREATE INDEX IF NOT EXISTS ix_alert_pending ON price_alerts(status, asset_id);
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  ts INTEGER NOT NULL,
  msg TEXT NOT NULL,            -- msgid français (traduit à l'affichage)
  params TEXT NOT NULL DEFAULT '{}',
  url TEXT,
  read INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_notif_user ON notifications(user_id, read, ts);
CREATE TABLE IF NOT EXISTS dividend_payments (
  asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  ex_ts INTEGER NOT NULL,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  quantity REAL NOT NULL,
  amount_eur REAL NOT NULL,
  paid_at INTEGER NOT NULL,
  PRIMARY KEY (asset_id, ex_ts, user_id)
);
CREATE TABLE IF NOT EXISTS season_results (
  season TEXT NOT NULL,         -- AAAA-MM
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  rank INTEGER NOT NULL,
  pnl_pct REAL NOT NULL,
  total REAL NOT NULL,
  PRIMARY KEY (season, user_id)
);
CREATE TABLE IF NOT EXISTS benchmarks (
  symbol TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS bench_prices (
  symbol TEXT NOT NULL REFERENCES benchmarks(symbol) ON DELETE CASCADE,
  ts INTEGER NOT NULL,
  value REAL NOT NULL,
  PRIMARY KEY (symbol, ts)
);
CREATE TABLE IF NOT EXISTS leagues (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  code TEXT NOT NULL UNIQUE,
  owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS league_members (
  league_id INTEGER NOT NULL REFERENCES leagues(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  joined_at INTEGER NOT NULL,
  PRIMARY KEY (league_id, user_id)
);
CREATE TABLE IF NOT EXISTS teams (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL COLLATE NOCASE UNIQUE,
  code TEXT NOT NULL UNIQUE,
  leader_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS team_members (
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
  joined_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS challenge_wins (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  week TEXT NOT NULL,
  key TEXT NOT NULL,
  ts INTEGER NOT NULL,
  PRIMARY KEY (user_id, week, key)
);
CREATE TABLE IF NOT EXISTS challenge_weeks (week TEXT PRIMARY KEY, finalized_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS locks (
  name TEXT PRIMARY KEY,
  owner TEXT NOT NULL,
  expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS job_runs (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  started_at INTEGER NOT NULL,
  finished_at INTEGER,
  status TEXT NOT NULL,
  message TEXT
);
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY,
  ts INTEGER NOT NULL,
  user_id INTEGER,
  action TEXT NOT NULL,
  ip TEXT,
  detail TEXT
);
"""

DEFAULT_SETTINGS = {
    "starting_cash": "10000",   # appliqué aux NOUVEAUX joueurs
    "fee_pct": "0.10",          # frais de courtage en %
    "signup_open": "1",
    "ranking_hour": "22",       # heure (fuseau TIMEZONE) du classement quotidien
    "leaderboard_size": "50",
    "enforce_market_hours": "1",  # ordres sur actions seulement quand la bourse est ouverte
    "stale_hours": "3",           # cours considéré périmé au-delà de N heures
    "spread_pct": "0.10",         # écart achat/vente total en % (moitié payée à l'achat, moitié à la vente)
    "fx_fee_pct": "0.25",         # frais de change en % sur les actions cotées hors euro
}


DEFAULT_BENCHMARKS = [("^FCHI", "CAC 40"), ("^GSPC", "S&P 500"), ("^GDAXI", "DAX"), ("^FTSE", "FTSE 100"), ("BTC-USD", "Bitcoin")]


def connect(path):
    c = sqlite3.connect(path, timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA busy_timeout=15000")
    return c


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@contextmanager
def tx(db):
    """Transaction explicite (BEGIN IMMEDIATE) : évite les courses sur le cash."""
    db.execute("BEGIN IMMEDIATE")
    try:
        yield db
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise


def init_db(path):
    db = connect(path)
    db.executescript(SCHEMA)
    # migration : bases créées avant l'ajout du stop-loss
    if "kind" not in [r[1] for r in db.execute("PRAGMA table_info(conditional_orders)")]:
        db.execute("ALTER TABLE conditional_orders ADD COLUMN kind TEXT NOT NULL DEFAULT 'take_profit'")
    if "quantity" not in [r[1] for r in db.execute("PRAGMA table_info(conditional_orders)")]:
        db.execute("ALTER TABLE conditional_orders ADD COLUMN quantity REAL")   # ordres limite d'achat
    if "timezone" not in [r[1] for r in db.execute("PRAGMA table_info(users)")]:
        db.execute("ALTER TABLE users ADD COLUMN timezone TEXT")   # fuseau d'affichage choisi par le joueur
    if "notify_email" not in [r[1] for r in db.execute("PRAGMA table_info(users)")]:
        db.execute("ALTER TABLE users ADD COLUMN notify_email INTEGER NOT NULL DEFAULT 1")
    for sym, name in DEFAULT_BENCHMARKS:
        db.execute("INSERT OR IGNORE INTO benchmarks(symbol,name) VALUES (?,?)", (sym, name))
    for k, v in DEFAULT_SETTINGS.items():
        db.execute("INSERT OR IGNORE INTO settings(key,value) VALUES (?,?)", (k, v))
    db.close()


@contextmanager
def job_lock(db, name, ttl=1800):
    """Verrou inter-processus en base : un seul worker exécute une tâche planifiée à la fois.
    Produit True si le verrou est acquis, False si un autre processus l'a (le verrou expire après `ttl` s)."""
    import os
    owner = f"{os.getpid()}-{id(db)}"
    now = int(time.time())
    with tx(db):
        db.execute("DELETE FROM locks WHERE name=? AND expires_at<?", (name, now))
        got = db.execute("INSERT OR IGNORE INTO locks(name,owner,expires_at) VALUES (?,?,?)",
                         (name, owner, now + ttl)).rowcount == 1
    try:
        yield got
    finally:
        if got:
            db.execute("DELETE FROM locks WHERE name=? AND owner=?", (name, owner))


def get_setting(db, key):
    r = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else DEFAULT_SETTINGS.get(key)


def set_setting(db, key, value):
    db.execute("INSERT INTO settings(key,value) VALUES (?,?) "
               "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


def audit(db, action, user_id=None, ip=None, detail=None):
    db.execute("INSERT INTO audit_log(ts,user_id,action,ip,detail) VALUES (?,?,?,?,?)",
               (int(time.time()), user_id, action, ip, detail))
