import AuthenticationServices
import SwiftUI

/// Passkeys natives (WebAuthn) : mêmes comptes et mêmes clés que le site, domaine `boursico.app` (voir l'entitlement associated-domains
/// et /.well-known/apple-app-site-association côté serveur). Fonctionne en production / TestFlight ; en Debug sur un serveur local,
/// le domaine ne correspond pas et iOS refuse la passkey.
struct PasskeyRegOptions: Decodable {
    struct RP: Decodable { let id: String }
    struct UserInfo: Decodable { let id: String; let name: String }
    let rp: RP
    let user: UserInfo
    let challenge: String
}
struct PasskeyAuthOptions: Decodable { let rpId: String; let challenge: String }
struct PasskeyChallenge<O: Decodable>: Decodable { let requestId: String; let options: O }
struct PasskeyItem: Decodable, Identifiable { let id: Int; let name: String; let createdAt: Double }
struct PasskeyList: Decodable { let items: [PasskeyItem] }

extension Data {
    init?(base64URL s: String) {
        var b = s.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        while b.count % 4 != 0 { b += "=" }
        self.init(base64Encoded: b)
    }
    var base64URL: String {
        base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
    }
}

/// Enveloppe async autour d'ASAuthorizationController.
@MainActor
final class PasskeyManager: NSObject, ASAuthorizationControllerDelegate, ASAuthorizationControllerPresentationContextProviding {
    private var continuation: CheckedContinuation<ASAuthorization, Error>?

    func presentationAnchor(for controller: ASAuthorizationController) -> ASPresentationAnchor {
        let scene = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first
        return scene?.keyWindow ?? ASPresentationAnchor()
    }

    private func run(_ request: ASAuthorizationRequest) async throws -> ASAuthorization {
        try await withCheckedThrowingContinuation { c in
            continuation = c
            let ctl = ASAuthorizationController(authorizationRequests: [request])
            ctl.delegate = self
            ctl.presentationContextProvider = self
            ctl.performRequests()
        }
    }

    func authorizationController(controller: ASAuthorizationController, didCompleteWithAuthorization authorization: ASAuthorization) {
        continuation?.resume(returning: authorization); continuation = nil
    }
    func authorizationController(controller: ASAuthorizationController, didCompleteWithError error: Error) {
        continuation?.resume(throwing: error); continuation = nil
    }

    /// Connexion : retourne l'objet « credential » attendu par le serveur.
    func assert(_ o: PasskeyAuthOptions) async throws -> [String: Any] {
        guard let ch = Data(base64URL: o.challenge) else { throw APIError(message: "challenge", status: 0) }
        let req = ASAuthorizationPlatformPublicKeyCredentialProvider(relyingPartyIdentifier: o.rpId).createCredentialAssertionRequest(challenge: ch)
        let auth = try await run(req)
        guard let c = auth.credential as? ASAuthorizationPlatformPublicKeyCredentialAssertion else { throw APIError(message: "credential", status: 0) }
        var resp: [String: Any] = ["clientDataJSON": c.rawClientDataJSON.base64URL, "authenticatorData": c.rawAuthenticatorData.base64URL,
                                   "signature": c.signature.base64URL]
        if let uid = c.userID { resp["userHandle"] = uid.base64URL }
        return ["id": c.credentialID.base64URL, "rawId": c.credentialID.base64URL, "type": "public-key", "response": resp, "clientExtensionResults": [String: String]()]
    }

    /// Création d'une passkey pour le compte connecté.
    func create(_ o: PasskeyRegOptions) async throws -> [String: Any] {
        guard let ch = Data(base64URL: o.challenge), let uid = Data(base64URL: o.user.id) else { throw APIError(message: "challenge", status: 0) }
        let req = ASAuthorizationPlatformPublicKeyCredentialProvider(relyingPartyIdentifier: o.rp.id)
            .createCredentialRegistrationRequest(challenge: ch, name: o.user.name, userID: uid)
        let auth = try await run(req)
        guard let c = auth.credential as? ASAuthorizationPlatformPublicKeyCredentialRegistration, let att = c.rawAttestationObject else {
            throw APIError(message: "credential", status: 0)
        }
        return ["id": c.credentialID.base64URL, "rawId": c.credentialID.base64URL, "type": "public-key",
                "response": ["clientDataJSON": c.rawClientDataJSON.base64URL, "attestationObject": att.base64URL],
                "clientExtensionResults": [String: String]()]
    }
}

extension AppState {
    /// L'utilisateur a annulé la fenêtre système : pas une erreur à afficher.
    static func isCancel(_ e: Error) -> Bool { (e as? ASAuthorizationError)?.code == .canceled }

    func loginWithPasskey() async throws {
        let ch: PasskeyChallenge<PasskeyAuthOptions> = try await APIClient.shared.post("/auth/passkey/options")
        let cred = try await PasskeyManager().assert(ch.options)
        let r: AuthToken = try await APIClient.shared.post("/auth/passkey/verify",
                                                           ["request_id": ch.requestId, "credential": cred, "device_name": "iOS"])
        finishLogin(r, offerBiometricAlert: false)
    }

    func addPasskey(name: String) async throws {
        let ch: PasskeyChallenge<PasskeyRegOptions> = try await APIClient.shared.post("/passkeys/options")
        let cred = try await PasskeyManager().create(ch.options)
        let _: OkResponse = try await APIClient.shared.post("/passkeys/verify", ["request_id": ch.requestId, "credential": cred, "name": name])
    }

    func passkeys() async -> [PasskeyItem] {
        (try? await APIClient.shared.get("/passkeys") as PasskeyList)?.items ?? []
    }

    func deletePasskey(_ id: Int) async throws {
        let _: OkResponse = try await APIClient.shared.delete("/passkeys/\(id)")
    }
}
