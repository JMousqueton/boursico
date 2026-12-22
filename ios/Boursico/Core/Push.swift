import SwiftUI
import UserNotifications

/// Notifications Apple (APNs) : le jeton d'appareil est envoyé à /api/v1/push/register une fois connecté.
/// Le serveur n'envoie rien tant que APNS_* n'est pas configuré dans son .env.
final class AppDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    func application(_ application: UIApplication, didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        return true
    }

    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        let token = deviceToken.map { String(format: "%02x", $0) }.joined()
        UserDefaults.standard.set(token, forKey: "apnsToken")
        Task { @MainActor in await AppState.current?.sendPushToken() }
    }

    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error) {
        // Simulateur sans compte ou réseau absent : sans conséquence, on réessaiera au prochain lancement.
    }

    /// Application au premier plan : afficher quand même la bannière.
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification) async -> UNNotificationPresentationOptions {
        [.banner, .sound, .list]
    }
}

extension AppState {
    /// Demande l'autorisation (une seule fois par iOS) puis s'enregistre auprès d'Apple.
    func enablePush() async {
        let c = UNUserNotificationCenter.current()
        let granted = (try? await c.requestAuthorization(options: [.alert, .sound, .badge])) ?? false
        guard granted else { return }
        UIApplication.shared.registerForRemoteNotifications()
        await sendPushToken()
    }

    func sendPushToken() async {
        guard APIClient.shared.token != nil, let t = UserDefaults.standard.string(forKey: "apnsToken") else { return }
        #if DEBUG
        let env = "sandbox"
        #else
        let env = "production"
        #endif
        let _: OkResponse? = try? await APIClient.shared.post("/push/register", ["token": t, "env": env])
    }

    func removePushToken() async {
        guard APIClient.shared.token != nil, let t = UserDefaults.standard.string(forKey: "apnsToken") else { return }
        let _: OkResponse? = try? await APIClient.shared.post("/push/unregister", ["token": t])
    }
}
