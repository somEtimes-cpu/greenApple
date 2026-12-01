import CryptoKit
import Foundation

/// RFC 7636 proof key for one sign-in. The app keeps the verifier; Supabase only ever
/// sees its SHA-256 challenge until the one-time code comes back to this app.
public struct PKCE: Sendable, Equatable {
    public let verifier: String

    public init(verifier: String) { self.verifier = verifier }

    /// 32 random bytes, so a 43-character verifier (the RFC's minimum length).
    public static func random() -> PKCE {
        var generator = SystemRandomNumberGenerator()
        return PKCE(verifier: Data((0..<32).map { _ in generator.next() }).base64URL)
    }

    public var challenge: String { Data(SHA256.hash(data: Data(verifier.utf8))).base64URL }
}

/// Why a Google sign-in ended without a session. Server text is never shown.
public enum OAuthError: Error, Equatable, Sendable {
    /// Supabase sign-ups are off and this Google email has no account there.
    case notInvited
    /// Cancelled at Google, an expired or reused code, or anything else unexpected.
    case failed
}

extension AuthClient {
    /// The custom scheme `ASWebAuthenticationSession` waits for. Listed in the Supabase
    /// redirect allowlist as `greenapple://auth-callback`.
    public static let callbackScheme = "greenapple"
    static let callbackHost = "auth-callback"

    /// Supabase's page that sends the person to Google and back to this app.
    public func googleSignInURL(pkce: PKCE) -> URL {
        var components = URLComponents(
            url: config.supabaseURL.appending(path: "auth/v1/authorize"), resolvingAgainstBaseURL: false
        )!
        components.queryItems = [
            URLQueryItem(name: "provider", value: "google"),
            URLQueryItem(name: "redirect_to", value: "\(Self.callbackScheme)://\(Self.callbackHost)"),
            URLQueryItem(name: "code_challenge", value: pkce.challenge),
            URLQueryItem(name: "code_challenge_method", value: "s256"),
        ]
        return components.url!
    }

    /// Reads the callback and trades its one-time code, with the verifier, for a session.
    public func completeGoogleSignIn(callback: URL, pkce: PKCE) async throws -> AuthSession {
        let code = try Self.code(in: callback)
        do {
            return try await token(grant: "pkce", body: ["auth_code": code, "code_verifier": pkce.verifier])
        } catch APIError.http(let status, _) where (400..<500).contains(status) {
            throw OAuthError.failed
        }
    }

    /// Supabase puts the code in the query, and errors in both the query and the fragment.
    static func code(in callback: URL) throws -> String {
        guard let parts = URLComponents(url: callback, resolvingAgainstBaseURL: false),
              parts.scheme == callbackScheme, parts.host == callbackHost
        else { throw OAuthError.failed }
        let query = parts.queryItems ?? []
        let fragment = URLComponents(string: "?\(parts.fragment ?? "")")?.queryItems ?? []
        func value(_ name: String) -> String? {
            (query + fragment).first { $0.name == name }?.value
        }
        if value("error_code") == "signup_disabled" { throw OAuthError.notInvited }
        guard value("error") == nil,
              let code = query.first(where: { $0.name == "code" })?.value,
              code.wholeMatch(of: /[A-Za-z0-9_-]{1,512}/) != nil
        else { throw OAuthError.failed }
        return code
    }
}

extension Data {
    var base64URL: String {
        base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }
}
