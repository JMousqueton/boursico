import Foundation
import Observation
import SwiftUI
import WidgetKit

@MainActor @Observable
final class AppState {
    var user: User?
    var toast: String?
    var unread = 0
    var locked = false              // verrou biométrique en attente de déverrouillage
    var offerBiometric = false      // proposer d'activer Face ID après la première connexion
    private var backgroundedAt: Date?
    private let tokenKey = "apiToken"
    private let api = APIClient.shared
    static weak var current: AppState?

    var isAuthenticated: Bool { user != nil }

    /// Réglage conservé sur l'appareil ; le jeton reste dans le trousseau.
    var biometricLock: Bool {
        get { UserDefaults.standard.bool(forKey: "biometricLock") }
        set { UserDefaults.standard.set(newValue, forKey: "biometricLock") }
    }

    init() {
        AppState.current = self
        api.onUnauthorized = { [weak self] in self?.clearSession() }
        if let t = Keychain.get(tokenKey) { api.token = t; locked = biometricLock }
    }

    /// Au lancement : vérifie le jeton enregistré.
    func restore() async {
        guard api.token != nil, !locked else { return }
        do { user = try await api.get("/me"); publishToWidget(); await enablePush() }
        catch let e as APIError where e.status == 401 { clearSession() }
        catch { /* hors-ligne : on garde le jeton et on réessaiera */ }
    }

    func requestCode(email: String) async throws -> AuthCode {
        try await api.post("/auth/code", ["email": email])
    }

    func verify(requestId: String, code: String) async throws {
        let r: AuthToken = try await api.post("/auth/verify", ["request_id": requestId, "code": code, "device_name": "iOS"])
        finishLogin(r, offerBiometricAlert: true)
    }

    /// Enregistre le jeton, charge le compte, active les notifications ; propose Face ID après une première connexion par e-mail.
    func finishLogin(_ r: AuthToken, offerBiometricAlert: Bool) {
        Keychain.set(r.token, for: tokenKey)
        api.token = r.token
        user = r.user
        publishToWidget()
        Task { await enablePush() }
        if offerBiometricAlert, !biometricLock, Biometrics.available, !UserDefaults.standard.bool(forKey: "biometricAsked") { offerBiometric = true }
    }

    /// Déverrouille avec Face ID, puis charge le compte.
    func unlock() async {
        guard locked else { return }
        if await Biometrics.authenticate(tr("Déverrouiller Boursico", "Unlock Boursico")) {
            locked = false
            await restore()
        }
    }

    func enableBiometric() async {
        UserDefaults.standard.set(true, forKey: "biometricAsked")
        offerBiometric = false
        if await Biometrics.authenticate(tr("Activer le déverrouillage", "Enable unlock")) { biometricLock = true }
    }

    func declineBiometric() {
        UserDefaults.standard.set(true, forKey: "biometricAsked")
        offerBiometric = false
    }

    /// Reverrouille après un moment en arrière-plan.
    func scenePhaseChanged(_ phase: ScenePhase) {
        switch phase {
        case .background: backgroundedAt = Date()
        case .active:
            if biometricLock, isAuthenticated, let t = backgroundedAt, Date().timeIntervalSince(t) > 30 { locked = true }
            backgroundedAt = nil
        default: break
        }
    }

    func logout() async {
        await removePushToken()
        let _: OkResponse? = try? await api.post("/auth/logout")
        clearSession()
    }

    /// Suppression définitive du compte et de toutes ses données (exigée par l'App Store). `confirm` = e-mail du compte.
    func deleteAccount(confirm: String) async throws {
        let _: OkResponse = try await api.delete("/me", ["confirm": confirm])
        clearSession()
    }

    /// Donne au widget le jeton et le serveur (trousseau partagé) puis le fait se rafraîchir.
    func publishToWidget() {
        guard let t = api.token else { return }
        Keychain.setShared(t, for: "widgetToken")
        Keychain.setShared(Config.baseURL.absoluteString, for: "widgetServer")
        WidgetCenter.shared.reloadAllTimelines()
    }

    func clearSession() {
        biometricLock = false
        locked = false
        UserDefaults.standard.removeObject(forKey: "biometricAsked")
        Keychain.delete(tokenKey)
        Keychain.deleteShared("widgetToken"); Keychain.deleteShared("widgetServer")
        WidgetCenter.shared.reloadAllTimelines()
        api.token = nil
        user = nil
        unread = 0
    }

    func refreshUnread() async {
        if let n: NotificationList = try? await api.get("/notifications") { unread = n.unread }
    }

    func show(_ message: String) {
        toast = message
        Task { try? await Task.sleep(for: .seconds(4)); if toast == message { toast = nil } }
    }
}
