# Boursico pour iOS (SwiftUI)

Application native iOS 17+ (SwiftUI, Swift Charts), sans dépendance externe. Elle parle à l'API `/api/v1` du serveur (voir le README principal).

## Ouvrir et lancer

```bash
brew install xcodegen          # une seule fois
cd ios && xcodegen generate    # régénère Boursico.xcodeproj depuis project.yml
open Boursico.xcodeproj
```

* **Debug** (simulateur) : le serveur est `http://127.0.0.1:5000` ; il se change depuis l'écran de connexion (champ « Serveur (debug) »). Avec `LOCALMODE=yes` côté serveur, le code de connexion est écrit dans `tmp/magic_links.log`.
* **Release** : le serveur est `https://boursico.app` (voir `Core/Config.swift`).
* Le jeton d'API est stocké dans le trousseau (Keychain), jamais dans les préférences.

## TestFlight

1. Dans Xcode, onglet *Signing & Capabilities* : choisir votre équipe (compte Apple Developer) ; l'identifiant est `app.boursico.ios` (à adapter dans `project.yml`).
2. *Product → Archive*, puis *Distribute App → App Store Connect*.
3. Dans App Store Connect : créer l'app, ajouter des testeurs internes ou externes dans TestFlight.

## Structure

`Core/` : configuration, client API, modèles, trousseau, état global · `Views/` : un fichier par écran (connexion, portefeuille, marchés, fiche actif et ordres, ordres, classement, équipes, défis, statistiques, notifications, profil).
Textes : français ou anglais selon la langue de l'appareil (`tr("fr", "en")`) ; les messages d'erreur viennent déjà traduits du serveur.
