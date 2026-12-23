# Fiche App Store — Boursico

Textes à coller dans App Store Connect → ton app → *iOS App Version 1.0* (onglet français puis anglais via le sélecteur de langue).
Les captures sont dans `screenshots/fr` et `screenshots/en` (1320 × 2868, iPhone 6,9 pouces) ; elles ne sont pas versionnées.

## Informations de l'app (App Information)

| Champ | FR | EN |
|---|---|---|
| Nom (30 max) | Boursico | Boursico |
| Sous-titre (30 max) | Simulateur de bourse et crypto | Stock & crypto trading game |
| Catégorie principale | Finance | Finance |
| Catégorie secondaire | Jeux → Simulation (facultatif) | |
| Droits sur le contenu | Oui, contenu tiers, j'ai les droits | |
| URL de la politique de confidentialité | https://boursico.app/privacy | https://boursico.app/privacy |

## Page produit

**Texte promotionnel (170 max)**

FR (125) : Entraînez-vous à investir sans risque : capital virtuel, vrais cours d'actions et de cryptos, classement et défis entre amis.

EN (124) : Learn to invest with zero risk: virtual cash, real stock and crypto prices, leaderboards and weekly challenges with friends.

**Mots-clés (100 max, séparés par des virgules, sans espace inutile)**

FR (96) : `bourse,actions,crypto,bitcoin,trading,investir,portefeuille,simulation,jeu,CAC 40,classement,ETF`

EN (94) : `stocks,crypto,bitcoin,trading,simulator,portfolio,invest,paper trading,game,leaderboard,market`

**URL d'assistance** : https://boursico.app (ou la page des issues GitHub)
**URL marketing** (facultatif) : https://boursico.app
**Copyright** : 2026 Julien Mousqueton

### Description FR (1457 / 4000)

Boursico est un simulateur de bourse et de crypto gratuit. Vous démarrez avec un capital virtuel, vous achetez et vendez de vraies actions et cryptomonnaies à leurs cours réels, et vous essayez de battre les autres joueurs. Aucun argent réel n'est en jeu.

MARCHÉS RÉELS
• Actions françaises (Euronext Paris), américaines, allemandes et britanniques
• Bitcoin, Ethereum, Solana, Monero et d'autres cryptomonnaies
• Cours mis à jour toutes les heures, graphiques en courbes et en bougies japonaises

DES ORDRES COMME EN VRAI
• Achat et vente au marché
• Ordres automatiques : stop-loss, prise de profit, achat à cours limité
• Ordres « à l'ouverture » quand le marché est fermé
• Alertes de prix

JOUEZ ET PROGRESSEZ
• Classement général, du jour, de la semaine et du mois
• Équipes et ligues privées avec un code d'invitation
• Défis hebdomadaires et badges
• Statistiques de risque : volatilité, rendement, comparaison à des indices de référence

PENSÉ POUR LE MOBILE
• Connexion par code reçu par e-mail, sans mot de passe
• Déverrouillage par Face ID ou Touch ID
• Notifications pour vos ordres automatiques, alertes et défis
• Français et anglais

VOTRE VIE PRIVÉE
Votre profil peut rester anonyme (User#1234). Pas de publicité, pas de pistage, aucune revente de données.

Boursico est un jeu à but éducatif et ludique. Rien dans l'application ne constitue un conseil en investissement, et les performances simulées ne préjugent pas des résultats réels.

### Description EN (1197 / 4000)

Boursico is a free stock-market and crypto simulator. You start with virtual cash, buy and sell real stocks and cryptocurrencies at real prices, and try to beat the other players. No real money is ever involved.

REAL MARKETS
• French (Euronext Paris), US, German and UK stocks
• Bitcoin, Ethereum, Solana, Monero and other cryptocurrencies
• Prices updated hourly, with line charts and candlesticks

ORDERS LIKE THE REAL THING
• Market buy and sell
• Automatic orders: stop-loss, take-profit and limit buy
• "At the open" orders when a market is closed
• Price alerts

PLAY AND IMPROVE
• Overall, daily, weekly and monthly leaderboards
• Private teams and leagues with an invite code
• Weekly challenges and badges
• Risk statistics: volatility, returns, comparison with benchmark indices

BUILT FOR MOBILE
• Passwordless login with a code sent by email
• Face ID or Touch ID unlock
• Notifications for your automatic orders, alerts and challenges
• English and French

YOUR PRIVACY
Your profile can stay anonymous (User#1234). No ads, no tracking, no data resale.

Boursico is a game for fun and education. Nothing in the app is investment advice, and simulated results do not predict real ones.

## Captures d'écran (6,9 pouces, 1320 × 2868)

Ordre conseillé : 1 portefeuille · 2 marchés · 3 fiche actif (bougies) · 4 classement · 5 ordres.
Une seule taille suffit : App Store Connect met les autres appareils à l'échelle.

## Classification par âge (questionnaire)

Tout sur « Aucun » / « Non », sauf à vérifier : *contenu généré par les utilisateurs* (les noms affichés des joueurs apparaissent dans les classements) et *simulation de jeux d'argent* → non (aucun argent réel, aucune mise).
Résultat attendu : 4+ ou 9+. Précisez dans les notes que c'est une simulation sans argent réel.

## Confidentialité de l'app (App Privacy)

Suivi (*tracking*) : **non**. Données collectées, toutes « liées à l'utilisateur », usage « fonctionnement de l'app », jamais pour la publicité :

| Type Apple | Donnée |
|---|---|
| Coordonnées → Adresse e-mail | e-mail de connexion |
| Identifiants → ID utilisateur | identifiant de joueur |
| Identifiants → ID de l'appareil | jeton de notification Apple (si l'utilisateur accepte les notifications) |
| Contenu utilisateur → Autre contenu | nom affiché, équipes, ordres simulés |

Aucune autre donnée : pas de position, contacts, photos, analytics, publicité.

## Notes pour l'équipe de révision (App Review Information)

> Boursico is a stock and crypto trading *simulation* game: virtual money only, no real transactions, no in-app purchases. Sign-in uses a one-time 8-digit code sent by email. Demo account for review: email `<DEMO_EMAIL du .env>` with fixed code `<DEMO_CODE du .env>` (requires APPLE_DEMO_ACCOUNT=True on the server; no email is sent for this account: enter the address, tap continue, then type the code). Prices come from public market data; company logos from logo.dev. Privacy policy: https://boursico.app/privacy

(Compte de démonstration pour les relecteurs : **à créer côté serveur** avant la soumission publique, car ils ne peuvent pas lire un e-mail.)

## Avant de soumettre à la révision publique

- [ ] Compte de démonstration pour les relecteurs (code fixe).
- [x] **Suppression de compte dans l'app** (règle Apple 5.1.1(v)) : Profil → Supprimer mon compte, sur le site et dans l'app (`DELETE /api/v1/me`).
- [-] Signalement / blocage de contenu : décision du propriétaire de ne pas le développer. Risque : la règle Apple 1.2 (contenu généré par les utilisateurs) peut déclencher une question ou un refus ; répondre qu'il s'agit d'un jeu de simulation avec des noms courts, et corriger si Apple le demande.
- [ ] Source des cours : vérifier les conditions d'usage commercial de Yahoo Finance (`yfinance`) ou passer à un fournisseur sous licence.
- [ ] `CONTACT_EMAIL` renseigné dans le `.env` du serveur (affiché sur /privacy).
