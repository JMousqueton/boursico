# Boursico — simulation de bourse & crypto

Jeu multijoueur (Flask + SQLite) : chaque joueur démarre avec un capital virtuel et investit dans des actions
françaises, américaines, allemandes, britanniques et des cryptos (BTC, XMR, ETH, SOL, LTC).

* Cours mis à jour **toutes les heures** (prix, valorisation des portefeuilles, snapshots pour les graphiques)
* **Classement quotidien** (heure réglable dans l'admin) + classement en direct
* Profil **public** (pseudo) ou **privé** (affiché `User#xxxx`)
* Connexion par **code à usage unique** envoyé par email (sans lien, à saisir dans le navigateur qui l'a demandé), puis **passkeys** (WebAuthn)
* Admins = emails listés dans `ADMIN_EMAILS` du `.env` : paramètres, joueurs, actifs, supervision (tâches, audit, cours périmés)

## Démarrage

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env        # puis éditer ADMIN_EMAILS, BASE_URL, SMTP_*
.venv/bin/python run.py     # http://localhost:5000
```

`LOCALMODE=yes` (défaut `no`) : désactive la vérification TLS pour les cours (proxy Zscaler) et écrit les codes de connexion dans `./tmp/magic_links.log` au lieu d'envoyer un email. Dev uniquement.

Sans `SMTP_SERVER`, le code de connexion est affiché dans la console. `MARKET_PROVIDER=mock` permet de jouer sans réseau.

Production : `gunicorn -w 1 --threads 4 -b 127.0.0.1:8000 run:app` derrière un reverse proxy HTTPS
(`BASE_URL=https://...`, `TRUSTED_PROXIES=1`). **Un seul worker** : le planificateur horaire et la limitation de débit sont en mémoire.
Le `RP_ID` des passkeys est le domaine de `BASE_URL` : ne le changez pas après coup, sinon les passkeys existantes deviennent inutilisables.

## Sauvegarde et restauration

Chaque nuit (`BACKUP_HOUR`, 3 h par défaut) la base est copiée à chaud (API `backup` de SQLite, `integrity_check` à la clé), compressée
dans `backups/finsim-AAAAMMJJ-HHMMSS.db.gz` et les plus anciennes sont supprimées (`BACKUP_KEEP`). Bouton « Sauvegarder maintenant » dans l'admin,
ou en ligne de commande (cron) : `.venv/bin/python -m app.backup`.

Restauration : arrêter l'application, puis `gunzip -c backups/<fichier>.db.gz > instance/simfin.db` (supprimer d'abord `simfin.db-wal` et `simfin.db-shm`).
**Copiez aussi `backups/` hors de la machine** : une sauvegarde sur le même disque ne protège pas d'une panne du disque.

## Sécurité

CSRF sur tous les POST · CSP stricte (aucun script/style inline, tout est servi en local) · cookies HttpOnly/SameSite/Secure ·
codes de connexion hachés (SHA-256), 15 min, usage unique, 5 essais · pas d'énumération d'emails · limitation de débit (IP + email) ·
SQL paramétré · droits admin dérivés du `.env` à chaque requête (retirer un email révoque l'accès) · journal d'audit.

## Règles du jeu

Ordres au dernier cours connu, frais de courtage configurables, actions par quantité entière, cryptos fractionnables (8 décimales).
Tous les montants sont convertis en EUR (devises via `EUR<DEV>=X`; LSE en pence = `GBX`). Le capital initial modifié dans l'admin
ne s'applique qu'aux **nouveaux** joueurs ; la performance de chacun est calculée par rapport à son propre capital initial.

## Limites connues

* Les ordres ne tiennent pas compte des horaires d'ouverture des places boursières.
* Cours via `yfinance` (non officiel, parfois instable, usage non commercial). Derrière un proxy d'entreprise qui intercepte TLS,
  définir `CURL_CA_BUNDLE` vers le bundle de certificats de l'entreprise.

## Fonctions de jeu avancées

- **Ordres automatiques** (page d'un actif) : vente auto (take-profit), stop-loss, **achat limite**. Vérifiés à chaque mise à jour horaire des cours.
- **Alertes de prix, favoris, notifications** (cloche dans le menu) ; emails désactivables dans le profil. En `LOCALMODE=yes` les emails vont dans `./tmp/magic_links.log`.
- **Réalisme** (réglable en admin) : écart achat/vente (`spread_pct`, 0,10 %) et frais de change (`fx_fee_pct`, 0,25 %, actions hors euro).
- **Dividendes** : vérifiés une fois par jour via Yahoo, versés aux détenteurs avant la date de détachement (14 derniers jours).
- **Classements** : quotidien, semaine, mois, en direct, par marché, **Hall of Fame** (saison = mois, figée par la tâche quotidienne).
- **Badges** (calculés à la volée), **export CSV** (`/export/{transactions,positions,history,dividends}.csv`), comparaison de courbes sur la page d'un actif, profil public enrichi.

## Nouveautés : ligues, ordres à l'ouverture, indices, thèmes

- **Ligues privées** (`/leagues`) : création, code d'invitation (8 caractères), classement en direct / semaine / mois, expulsion et suppression par le créateur.
- **Ordres à l'ouverture** : quand la bourse est fermée, achat/vente mis en file, exécutés à l'ouverture (tâche à la minute 6 de chaque heure).
- **Indices de référence** (CAC 40, S&P 500, DAX, FTSE 100, Bitcoin) : table `benchmarks`, comparaison sur la page Stats.
- **Page d'un actif** : courbe ou chandeliers (bougies calculées sur les cours enregistrés).
- **Thèmes** sombre / clair / auto (cookie `theme`).
- **Supervision** : graphiques sur 30 jours (inscriptions, joueurs actifs, ordres, volume, frais) ; verrou en base (`locks`) pour qu'un seul processus exécute chaque tâche planifiée.

## Équipes

Un joueur peut créer ou rejoindre **une** équipe (code d'invitation, page `/teams`). Le classement des équipes (en direct, semaine, mois) compare la **performance moyenne** de leurs membres. Le chef peut retirer des membres ou dissoudre l'équipe.

## Production (gunicorn, Docker, cookies sécurisés)

- **Cookies** : `SESSION_COOKIE_SECURE` est activé automatiquement quand `LOCALMODE=no` (`COOKIE_SECURE=0|1` pour forcer). Les cookies `Secure` exigent du HTTPS (sauf sur `http://localhost`) : mettez `BASE_URL=https://…` et `TRUSTED_PROXIES=1` derrière un proxy ; l'en-tête HSTS n'est envoyé qu'en HTTPS. Un avertissement est journalisé si `BASE_URL` est en http hors localhost.
- **gunicorn** : `.venv/bin/gunicorn -c gunicorn.conf.py wsgi:app` (écoute sur `GUNICORN_BIND`, 127.0.0.1:8000 par défaut). **Un seul worker** (+ threads) : le planificateur tourne dans le processus web.
- **Docker** : `docker compose up -d --build` ; la base et les sauvegardes vivent dans le volume `/data`. Renseignez `.env` (`BASE_URL`, `SECRET_KEY`, `ADMIN_EMAILS`, `SMTP_*`, `TRUSTED_PROXIES=1`). Sonde de santé : `/healthz`.
- **Proxy HTTPS** : exemple Caddy (certificat automatique) — `finsim.example.com { reverse_proxy 127.0.0.1:8000 }`.
- Renseignez `SECRET_KEY` (`python -c "import secrets;print(secrets.token_hex(32))"`) et ne gardez jamais `LOCALMODE=yes` en production (certificats TLS non vérifiés).

## Mise à jour

`python3 update.py` (inspiré du `update.sh` de Yet-Another-Blog) :

1. `git fetch` et liste des commits en attente (dit si `requirements.txt` a changé) ;
2. sauvegarde de la base avant de toucher à quoi que ce soit (`backups/preupdate-*.db.gz`, 5 conservées, vérification de l'espace disque et de l'intégrité) ;
3. `git pull --ff-only` (refuse s'il y a des modifications locales, sauf `--stash`) ;
4. `pip install -r requirements.txt` uniquement si `requirements.txt` a changé ;
5. redémarrage du service (par défaut, sauf `--no-restart`)  (systemd `finsim` par défaut, `--service NOM`, sinon `docker compose up -d --build`, ou `--restart-cmd "…"` ; `sudo` ajouté automatiquement hors root), puis contrôle de `/healthz` ;
6. si l'application ne répond pas après la mise à jour, **retour automatique** au commit précédent (`git reset --hard`, dépendances, redémarrage).

Options : `--no-restart` (ne redémarre pas ; l'ancien `--restart` reste accepté et ne change rien), `--check` (ne modifie rien ; code de sortie 0 = à jour, 10 = mise à jour disponible, 1 = erreur), `--force-pip`, `--no-backup`, `--no-health`, `--url`, `--log FICHIER` (ou variable `LOG`). L'URL de santé est déduite de `GUNICORN_BIND` (sinon `http://127.0.0.1:8000`, comme `gunicorn.conf.py`). Les migrations de la base sont appliquées automatiquement au démarrage.

## Application iOS

Application native SwiftUI (iOS 17+) dans [`ios/`](ios/) : portefeuille, marchés et graphiques, ordres (au marché, stop-loss, take-profit, limite, « à l'ouverture »), alertes, classement, équipes, défis, statistiques, notifications, Face ID, connexion par passkey, widget d'écran d'accueil et notifications push. Elle utilise l'API `/api/v1` (section suivante). Build, lancement et publication TestFlight : voir [`ios/README.md`](ios/README.md).

## API mobile (`/api/v1`)

JSON, pour l'application iOS. Authentification par jeton : `POST /api/v1/auth/code {email}` (renvoie `request_id`, envoie le code à 8 chiffres),
puis `POST /api/v1/auth/verify {request_id, code, device_name}` (renvoie `token`), ensuite `Authorization: Bearer bsc_…`. Les cookies de session
sont ignorés (pas de CSRF) ; jetons hachés en base, valables 90 jours glissants, révoqués par `POST /auth/logout`. Les erreurs suivent `Accept-Language`.

| Domaine | Routes |
|---|---|
| Compte | `GET/PATCH /me`, `DELETE /me` (suppression définitive, `{"confirm": "<e-mail>"}`), `GET /health` |
| Portefeuille | `GET /portfolio`, `GET /portfolio/history?range=` , `GET /stats`, `GET /badges` |
| Marchés | `GET /assets?market=&q=&watchlist=1&held=1`, `GET /assets/<symbole>`, `GET /assets/<symbole>/history?range=&candles=1`, `POST /assets/<symbole>/watch` |
| Ordres | `POST /orders`, `POST /orders/conditional` (take_profit, stop_loss, limit_buy), `POST /orders/queued`, `GET /orders/pending`, `POST /orders/<id>/cancel`, `DELETE /orders/<id>`, `GET /transactions`, `GET /transactions/<id>` |
| Alertes | `POST /alerts`, `POST /alerts/<id>/cancel` |
| Classements | `GET /leaderboard?view=overall|daily|week|month|market`, `GET /players/<handle>`, `GET /challenges` |
| Équipes | `GET/POST /teams`, `GET /teams/<id>`, `POST /teams/join`, `POST /teams/<id>/leave`, `POST /teams/<id>/kick/<uid>`, `DELETE /teams/<id>` |
| Notifications | `GET /notifications`, `POST /notifications/read` |
| Passkeys | `POST /auth/passkey/options` puis `/auth/passkey/verify` (connexion, renvoie un jeton), `GET /passkeys`, `POST /passkeys/options` + `/passkeys/verify` (ajout), `DELETE /passkeys/<id>`. Défis à usage unique, 5 min. |

## Notifications push

* **Web** : bouton « Activer les notifications push » dans le profil (service worker `/sw.js`, Web Push avec clés VAPID générées au premier usage dans `instance/vapid_private.pem` — à sauvegarder, sinon les abonnements existants sont perdus). Envoyées pour les mêmes événements que les emails (ordres automatiques, alertes de prix, dividendes, défis), pas pour les ordres passés à la main. Les abonnements expirés sont supprimés automatiquement. Nécessite HTTPS (ou `localhost`).
* **Apple (app iOS)** : envoi APNs (HTTP/2, jeton JWT signé avec la clé `.p8`) vers les appareils enregistrés par `POST /api/v1/push/register` (`/push/unregister` à la déconnexion). **Désactivé tant que `APNS_KEY_ID`, `APNS_TEAM_ID`, `APNS_KEY_FILE` (chemin de la clé `.p8`, hors dépôt, par ex. `instance/AuthKey_XXXX.p8` en `chmod 600`) et `APNS_BUNDLE_ID` ne sont pas tous renseignés dans `.env`** ; `/api/v1/health` indique `"apns"`. Les builds Debug utilisent le serveur Apple *sandbox*, TestFlight/App Store la production. Les jetons refusés par Apple (410, `BadDeviceToken`) sont supprimés.

## Passkeys, widget et bannière de l'app iOS

* **Passkeys dans l'app** : même clé que sur le web (une par compte). Le serveur publie `/.well-known/apple-app-site-association` (`webcredentials`, `APPLE_APP_ID`, par défaut `H9Q849FY93.app.boursico.ios`) ; le domaine associé est `boursico.app`, donc **à tester uniquement une fois déployé** (pas en local).
* **Widget** (petit et moyen) : total, gain/perte et rang, plus une courbe sur 7 jours en taille moyenne. Il lit le jeton dans un trousseau partagé avec l'app.
* **Bannière « Télécharger l'app »** : affichée sur iPhone/iPad/iPod (Safari ou autre) si `IOS_APP_URL` est renseigné dans `.env` (lien TestFlight public ou App Store) ; masquée 14 jours après fermeture. Vide = pas de bannière.
* **Accueil** : un joueur sans position voit une carte de démarrage (web et iOS) avec des actifs suggérés.

## Compte de démonstration (relecteurs App Store)

`APPLE_DEMO_ACCOUNT=True` (faux par défaut), `DEMO_EMAIL` et `DEMO_CODE` (8 chiffres) dans `.env` : cette adresse seule se connecte avec ce code fixe, sans e-mail, sans limite de demandes, sur le web comme dans l'app. Avec `APPLE_DEMO_ACCOUNT` absent ou à False, le code fixe est ignoré même si les deux autres lignes restent. Le compte est créé au premier login avec le capital de départ. Utilise une adresse jetable (par ex. `review@boursico.app`) et un code que tu ne réutilises nulle part ; donne-les uniquement dans les notes de revue Apple, et repasse `APPLE_DEMO_ACCOUNT` à False une fois l'app validée.
