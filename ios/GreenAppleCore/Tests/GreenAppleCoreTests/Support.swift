import Foundation
@testable import GreenAppleCore

/// Answers requests from a handler and records what was sent.
final class StubTransport: HTTPTransport, @unchecked Sendable {
    private let lock = NSLock()
    private var sent: [URLRequest] = []
    private let handler: @Sendable (URLRequest) throws -> (Int, Any)

    init(_ handler: @escaping @Sendable (URLRequest) throws -> (Int, Any)) {
        self.handler = handler
    }

    var requests: [URLRequest] { lock.withLock { sent } }

    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        lock.withLock { sent.append(request) }
        let (status, body) = try handler(request)
        // Raw bytes pass through as-is (photo downloads); everything else is JSON.
        let data = try body as? Data ?? JSONSerialization.data(withJSONObject: body)
        let response = HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: nil, headerFields: nil)!
        return (data, response)
    }
}

final class MemoryStore: SessionStore, @unchecked Sendable {
    private let lock = NSLock()
    private var held: AuthSession?
    init(_ session: AuthSession? = nil) { held = session }
    func load() -> AuthSession? { lock.withLock { held } }
    func save(_ session: AuthSession) { lock.withLock { held = session } }
    func clear() { lock.withLock { held = nil } }
}

let fixedNow = Date(timeIntervalSince1970: 1_800_000_000)

let config = try! AppConfig(
    apiOrigin: "https://greenapple.example.ts.net",
    supabaseURL: "https://project.supabase.co",
    publishableKey: "sb_publishable_synthetic"
)

/// An unsigned token carrying only the claims the app reads.
func token(aal: String) -> String {
    let payload = try! JSONSerialization.data(withJSONObject: ["aal": aal])
    let encoded = payload.base64EncodedString()
        .replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_")
        .replacingOccurrences(of: "=", with: "")
    return "e30.\(encoded).sig"
}

func session(expiresIn seconds: TimeInterval, refresh: String = "r1") -> AuthSession {
    AuthSession(accessToken: token(aal: "aal1"), refreshToken: refresh, expiresAt: fixedNow + seconds)
}

func tokenBody(access: String = token(aal: "aal1"), refresh: String = "r2") -> [String: Any] {
    ["access_token": access, "refresh_token": refresh, "expires_in": 3600, "token_type": "bearer"]
}

extension URLRequest {
    var json: [String: Any] {
        (try? JSONSerialization.jsonObject(with: httpBody ?? Data()) as? [String: Any]) ?? [:]
    }
}
