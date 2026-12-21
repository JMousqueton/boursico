"""Horaires des places boursières (lundi-vendredi, heure locale de la place)."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

# marché -> (fuseau, ouverture (h, m), fermeture (h, m))
SESSIONS = {
    "FR": ("Europe/Paris", (9, 0), (17, 30)),
    "DE": ("Europe/Berlin", (9, 0), (17, 30)),
    "UK": ("Europe/London", (8, 0), (16, 30)),
    "US": ("America/New_York", (9, 30), (16, 0)),
}
CLOSED_DAYS = {(1, 1), (12, 25)}  # jours fériés fixes communs ; les autres (Pâques, etc.) ne sont pas gérés


def _local(market, ts):
    return datetime.fromtimestamp(ts, ZoneInfo(SESSIONS[market][0]))


def _bounds(market, day):
    tz, (oh, om), (ch, cm) = SESSIONS[market]
    z = ZoneInfo(tz)
    return day.replace(hour=oh, minute=om, second=0, microsecond=0, tzinfo=z), \
        day.replace(hour=ch, minute=cm, second=0, microsecond=0, tzinfo=z)


def _trading_day(d):
    return d.weekday() < 5 and (d.month, d.day) not in CLOSED_DAYS


def is_open(market, ts):
    if market not in SESSIONS:
        return True  # crypto : 24h/24
    now = _local(market, ts)
    if not _trading_day(now):
        return False
    o, c = _bounds(market, now.replace(tzinfo=None))
    return o <= now < c


def last_open(market, ts):
    """Dernière ouverture de séance (timestamp) <= ts."""
    now = _local(market, ts)
    d = now.replace(tzinfo=None)
    for _ in range(10):
        if _trading_day(d):
            o, _c = _bounds(market, d)
            if o <= now:
                return o.timestamp()
        d = (d - timedelta(days=1)).replace(hour=23, minute=59)
    return 0


def next_open(market, ts):
    now = _local(market, ts)
    d = now.replace(tzinfo=None)
    for _ in range(10):
        if _trading_day(d):
            o, _c = _bounds(market, d)
            if o > now:
                return o
        d = (d + timedelta(days=1)).replace(hour=0, minute=0)
    return None


def next_close(market, ts):
    """Heure de fermeture de la séance en cours (datetime), None si le marché est fermé."""
    if market not in SESSIONS or not is_open(market, ts):
        return None
    return _bounds(market, _local(market, ts).replace(tzinfo=None))[1]
