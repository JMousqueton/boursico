import Foundation

struct APIError: LocalizedError {
    let message: String
    let status: Int
    var errorDescription: String? { message }
}

/// Client de l'API /api/v1 : jeton Bearer, JSON snake_case, messages d'erreur du serveur (déjà traduits).
final class APIClient {
    static let shared = APIClient()
    var token: String?
    var onUnauthorized: (() -> Void)?

    private let session: URLSession = {
        let c = URLSessionConfiguration.default
        c.timeoutIntervalForRequest = 20
        c.requestCachePolicy = .reloadIgnoringLocalCacheData
        return URLSession(configuration: c)
    }()
    private let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return d
    }()

    func get<T: Decodable>(_ path: String, _ query: [String: String] = [:]) async throws -> T {
        try await call("GET", path, query: query, body: nil)
    }
    func post<T: Decodable>(_ path: String, _ body: [String: Any] = [:]) async throws -> T {
        try await call("POST", path, query: [:], body: body)
    }
    func patch<T: Decodable>(_ path: String, _ body: [String: Any]) async throws -> T {
        try await call("PATCH", path, query: [:], body: body)
    }
    func delete<T: Decodable>(_ path: String, _ body: [String: Any]? = nil) async throws -> T {
        try await call("DELETE", path, query: [:], body: body)
    }

    private func call<T: Decodable>(_ method: String, _ path: String, query: [String: String], body: [String: Any]?) async throws -> T {
        var comps = URLComponents(url: Config.baseURL.appendingPathComponent("api/v1" + path), resolvingAgainstBaseURL: false)!
        if !query.isEmpty { comps.queryItems = query.map { URLQueryItem(name: $0.key, value: $0.value) } }
        var req = URLRequest(url: comps.url!)
        req.httpMethod = method
        req.setValue(Config.isFrench ? "fr" : "en", forHTTPHeaderField: "Accept-Language")
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        if let token { req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        if let body {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        let (data, resp): (Data, URLResponse)
        do { (data, resp) = try await session.data(for: req) }
        catch let e as URLError where e.code == .cancelled { throw CancellationError() }
        catch is CancellationError { throw CancellationError() }
        catch { throw APIError(message: tr("Connexion au serveur impossible.", "Cannot reach the server."), status: 0) }
        let status = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(status) else {
            let msg = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["error"] as? String
            if status == 401, token != nil { await MainActor.run { onUnauthorized?() } }
            throw APIError(message: msg ?? tr("Erreur serveur (\(status)).", "Server error (\(status))."), status: status)
        }
        do { return try decoder.decode(T.self, from: data) }
        catch { throw APIError(message: tr("Réponse inattendue du serveur.", "Unexpected server response.") + " \(error)", status: status) }
    }
}
