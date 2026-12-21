"""Fuseau d'affichage : celui choisi par le joueur dans son profil, sinon celui de l'application.
(Les périodes de classement, saisons et défis restent calés sur le fuseau du serveur, identique pour tous.)"""
from zoneinfo import ZoneInfo, available_timezones

from flask import current_app, g, has_request_context

_VALID = None


def valid_zones():
    global _VALID
    if _VALID is None:
        _VALID = sorted(z for z in available_timezones() if "/" in z and not z.startswith(("Etc/", "posix", "right", "SystemV", "US/", "Brazil/", "Canada/", "Chile/", "Mexico/")))
        _VALID.append("UTC")
    return _VALID


def display_name():
    u = g.get("user") if has_request_context() else None
    z = u["timezone"] if u and "timezone" in u.keys() else None
    return z if z and z in valid_zones() else current_app.config["TIMEZONE"]


def display_tz():
    return ZoneInfo(display_name())
