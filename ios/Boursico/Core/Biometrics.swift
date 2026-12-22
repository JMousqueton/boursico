import LocalAuthentication

/// Déverrouillage par Face ID / Touch ID / Optic ID, avec le code de l'appareil en secours.
enum Biometrics {
    static var kind: LABiometryType {
        let c = LAContext()
        _ = c.canEvaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, error: nil)
        return c.biometryType
    }

    static var available: Bool { LAContext().canEvaluatePolicy(.deviceOwnerAuthentication, error: nil) }

    static var name: String {
        switch kind {
        case .faceID: "Face ID"
        case .touchID: "Touch ID"
        case .opticID: "Optic ID"
        default: tr("Code de l'appareil", "Device passcode")
        }
    }

    static var icon: String {
        switch kind { case .faceID: "faceid"; case .touchID: "touchid"; case .opticID: "opticid"; default: "lock.fill" }
    }

    /// true si l'utilisateur s'est authentifié (biométrie, sinon code de l'appareil).
    static func authenticate(_ reason: String) async -> Bool {
        let c = LAContext()
        c.localizedCancelTitle = tr("Annuler", "Cancel")
        do { return try await c.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: reason) }
        catch { return false }
    }
}
