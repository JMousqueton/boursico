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

## Notifications Apple et Face ID

* Après connexion, l'app demande l'autorisation de notifier et envoie son jeton à `POST /api/v1/push/register` (supprimé à la déconnexion). Les builds Debug passent par le serveur Apple *sandbox*, les builds TestFlight/App Store par la production. Le serveur n'envoie rien tant que `APNS_*` n'est pas renseigné (voir le README principal).
* Face ID / Touch ID : proposé après la première connexion par e-mail, activable dans Profil ; re-verrouillage après 30 s en arrière-plan.

* Passkey : connexion et gestion dans Profil ; nécessite le domaine `boursico.app` (fichier AASA servi par le serveur), donc inutilisable contre `localhost`.
* Widget `BoursicoWidget` : partage jeton + serveur via le groupe trousseau `H9Q849FY93.app.boursico.shared` ; ajouter l'App Group/trousseau au profil se fait automatiquement avec la signature automatique.

## TestFlight

Prérequis : un compte Apple Developer actif (équipe `DEVELOPMENT_TEAM` dans `project.yml`), le compte connecté dans Xcode (*Settings → Accounts*) et l'app créée dans App Store Connect (bundle id `app.boursico.ios`). Signature automatique.

```bash
cd ios && xcodegen generate
export PATH=/usr/bin:/bin:/usr/sbin:/sbin:$PATH      # rsync d'Apple en premier (celui de Homebrew fait échouer l'export : « Copy failed »)
xcodebuild -project Boursico.xcodeproj -scheme Boursico -configuration Release \
  -destination 'generic/platform=iOS' -archivePath build/Boursico.xcarchive -allowProvisioningUpdates archive
xcodebuild -exportArchive -archivePath build/Boursico.xcarchive -exportOptionsPlist ExportOptions.plist \
  -exportPath build/export -allowProvisioningUpdates
```

`ExportOptions.plist` : `method` = `app-store-connect`, `destination` = `upload`, `teamID`, `signingStyle` = `automatic`. L'export envoie directement le build à App Store Connect ; il apparaît ensuite dans *TestFlight* après traitement (10 à 30 min). Ajoutez-vous comme testeur interne (pas de revue Apple), puis installez depuis l'app TestFlight.

* **Chaque envoi doit avoir un numéro de build supérieur** : incrémentez `CURRENT_PROJECT_VERSION` dans `project.yml` (et `MARKETING_VERSION` pour une nouvelle version).
* L'iPad exige les quatre orientations (déjà configurées) ; sans cela Apple refuse le build (« Invalid bundle »).
* Derrière un proxy qui intercepte le TLS (Zscaler), l'envoi peut échouer sur les certificats : installez le certificat du proxy dans le trousseau Système.

## Structure

`Core/` : configuration, client API, modèles, trousseau, état global · `Views/` : un fichier par écran (connexion, portefeuille, marchés, fiche actif et ordres, ordres, classement, équipes, défis, statistiques, notifications, profil).
Textes : français ou anglais selon la langue de l'appareil (`tr("fr", "en")`) ; les messages d'erreur viennent déjà traduits du serveur.
