import Foundation

/// A Supabase Auth session. The backend verifies every token itself; the app reads the
/// `aal` claim only to decide whether to ask for an authenticator code.
public struct AuthSession: Codable, Sendable, Equatable {
    public var accessToken: String
    public var refreshToken: String
    public var expiresAt: Date

    public init(accessToken: String, refreshToken: String, expiresAt: Date) {
        (self.accessToken, self.refreshToken, self.expiresAt) = (accessToken, refreshToken, expiresAt)
    }

    public var assuranceLevel: String? { Self.claim("aal", in: accessToken) }

    static func claim(_ name: String, in token: String) -> String? {
        let parts = token.split(separator: ".")
        guard parts.count == 3 else { return nil }
        var payload = parts[1].replacingOccurrences(of: "-", with: "+")
            .replacingOccurrences(of: "_", with: "/")
        payload += String(repeating: "=", count: (4 - payload.count % 4) % 4)
        guard let data = Data(base64Encoded: payload),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
        else { return nil }
        return object[name] as? String
    }
}

/// Talks to Supabase Auth over its REST API with the publishable key. No SDK, so the
/// app has no third-party dependencies.
public struct AuthClient: Sendable {
    private let config: AppConfig
    private let transport: HTTPTransport
    private let now: @Sendable () -> Date

    public init(config: AppConfig, transport: HTTPTransport, now: @escaping @Sendable () -> Date = Date.init) {
        self.config = config
        self.transport = transport
        self.now = now
    }

    public func signIn(email: String, password: String) async throws -> AuthSession {
        try await token(grant: "password", body: ["email": email, "password": password])
    }

    public func refresh(_ session: AuthSession) async throws -> AuthSession {
        try await token(grant: "refresh_token", body: ["refresh_token": session.refreshToken])
    }

    /// Verified authenticator apps on the account. If there are any and the session is
    /// still aal1, the backend will answer `mfa_required` until a code is entered.
    public func verifiedTOTPFactors(_ session: AuthSession) async throws -> [String] {
        struct User: Decodable {
            struct Factor: Decodable { let id: String; let factorType: String; let status: String }
            let factors: [Factor]?
        }
        let user = try await Wire.exchange(
            request("user", method: "GET", session: session), with: transport, as: User.self
        )
        return (user.factors ?? [])
            .filter { $0.factorType == "totp" && $0.status == "verified" }
            .map(\.id)
    }

    /// Exchanges a six-digit code for an aal2 session.
    public func verifyTOTP(factorID: String, code: String, session: AuthSession) async throws -> AuthSession {
        guard factorID.wholeMatch(of: /[0-9a-fA-F-]{36}/) != nil else { throw PEIError.invalidResponse }
        struct Challenge: Decodable { let id: String }
        let challenge = try await Wire.exchange(
            request("factors/\(factorID)/challenge", method: "POST", session: session, body: [:]),
            with: transport, as: Challenge.self
        )
        let verified = try await Wire.exchange(
            request(
                "factors/\(factorID)/verify", method: "POST", session: session,
                body: ["challenge_id": challenge.id, "code": code]
            ),
            with: transport, as: TokenResponse.self
        )
        return verified.session(now: now())
    }

    /// Revokes this device's refresh token. Best effort: the local session is cleared anyway.
    public func signOut(_ session: AuthSession) async {
        _ = try? await Wire.body(
            request("logout", method: "POST", session: session, body: [:], query: "scope=local"),
            with: transport
        )
    }

    private struct TokenResponse: Decodable {
        let accessToken: String
        let refreshToken: String
        let expiresIn: Double

        func session(now: Date) -> AuthSession {
            AuthSession(accessToken: accessToken, refreshToken: refreshToken, expiresAt: now + expiresIn)
        }
    }

    private func token(grant: String, body: [String: String]) async throws -> AuthSession {
        let response = try await Wire.exchange(
            request("token", method: "POST", body: body, query: "grant_type=\(grant)"),
            with: transport, as: TokenResponse.self
        )
        return response.session(now: now())
    }

    private func request(
        _ path: String, method: String, session: AuthSession? = nil,
        body: [String: String]? = nil, query: String? = nil
    ) -> URLRequest {
        var components = URLComponents(
            url: config.supabaseURL.appending(path: "auth/v1/\(path)"), resolvingAgainstBaseURL: false
        )!
        components.percentEncodedQuery = query
        var request = URLRequest(url: components.url!)
        request.httpMethod = method
        request.setValue(config.publishableKey, forHTTPHeaderField: "apikey")
        if let session {
            request.setValue("Bearer \(session.accessToken)", forHTTPHeaderField: "Authorization")
        }
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try? JSONSerialization.data(withJSONObject: body)
        }
        return request
    }
}

/// Persists the session between launches.
public protocol SessionStore: Sendable {
    func load() -> AuthSession?
    func save(_ session: AuthSession)
    func clear()
}

/// Holds the current session and hands out fresh access tokens, refreshing at most
/// once at a time. Supabase rotates refresh tokens, so each new one is saved at once.
public actor SessionManager {
    private let auth: AuthClient
    private let store: SessionStore
    private let now: @Sendable () -> Date
    private var session: AuthSession?
    private var refreshing: Task<AuthSession, Error>?

    public init(auth: AuthClient, store: SessionStore, now: @escaping @Sendable () -> Date = Date.init) {
        self.auth = auth
        self.store = store
        self.now = now
        self.session = store.load()
    }

    public var current: AuthSession? { session }

    public func replace(with session: AuthSession?) {
        self.session = session
        if let session { store.save(session) } else { store.clear() }
    }

    public func accessToken() async throws -> String {
        guard let held = session else { throw PEIError.signedOut }
        if held.expiresAt > now().addingTimeInterval(60) { return held.accessToken }
        return try await refreshed().accessToken
    }

    /// Refreshes now, sharing one request between concurrent callers.
    public func refreshed() async throws -> AuthSession {
        if let refreshing { return try await refreshing.value }
        guard let held = session else { throw PEIError.signedOut }
        let task = Task { try await auth.refresh(held) }
        refreshing = task
        defer { refreshing = nil }
        do {
            let fresh = try await task.value
            replace(with: fresh)
            return fresh
        } catch PEIError.http(let status, _) where (400..<500).contains(status) {
            // The refresh token was revoked, reused or expired: sign in again.
            replace(with: nil)
            throw PEIError.signedOut
        }
    }

    public func signOut() async {
        if let held = session { await auth.signOut(held) }
        replace(with: nil)
    }
}
