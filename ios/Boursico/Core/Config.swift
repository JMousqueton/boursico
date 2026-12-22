import Foundation

enum Config {
    /// Serveur de production ; en Debug, le simulateur parle au serveur local (modifiable depuis l'écran de connexion).
    static let productionURL = URL(string: "https://boursico.app")!
    static let debugDefault = "http://127.0.0.1:5000"
    static let serverKey = "serverURL"

    static var baseURL: URL {
        #if DEBUG
        if let s = UserDefaults.standard.string(forKey: serverKey), let u = URL(string: s), u.scheme != nil { return u }
        return URL(string: debugDefault)!
        #else
        return productionURL
        #endif
    }
    static var isFrench: Bool { (Locale.preferredLanguages.first ?? "en").hasPrefix("fr") }
}

/// Texte bilingue : le français si l'appareil est en français, sinon l'anglais.
func tr(_ fr: String, _ en: String) -> String { Config.isFrench ? fr : en }
