"""Internationalisation minimale : le français sert de clé (msgid), EN le traduit."""
from flask import g, request

from .translations import EN

LANGS = {"fr": "Français", "en": "English"}
DEFAULT = "fr"


def pick_lang():
    c = request.cookies.get("lang")
    if c in LANGS:
        return c
    return request.accept_languages.best_match(list(LANGS)) or DEFAULT


def t(msg, **kw):
    if getattr(g, "lang", DEFAULT) == "en":
        msg = EN.get(msg, msg)
    return msg.format(**kw) if kw else msg


def js_i18n():
    keys = ["Estimation : —", "Estimation : {a} € + {f} € de frais", "Opération annulée.", "Erreur",
            "Liquidités", "Aucun résultat.", "Ajouter et trader", "Ajout impossible", "Recherche…", "Frais du jour", "Cumul des frais", "Total : {t} ({p} % du capital)", "Portefeuille", "Ouverture", "Plus haut", "Plus bas", "Clôture", "Joueurs", "Inscriptions", "Joueurs actifs", "Volume", "Ordres", "Frais", "dont {r} réservés pour des achats programmés"]
    from .tz import display_name
    return {"locale": "fr-FR" if g.lang == "fr" else "en-GB", "tz": display_name(), "m": {k: t(k) for k in keys}}


def init_app(app):
    @app.before_request
    def _set_lang():
        g.lang = pick_lang()

    app.jinja_env.globals.update(_=t, js_i18n=js_i18n, languages=LANGS)
