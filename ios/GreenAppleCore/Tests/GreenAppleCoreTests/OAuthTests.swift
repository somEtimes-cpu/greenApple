import Foundation
import Testing
@testable import GreenAppleCore

@Suite struct OAuthTests {
    @Test func challengeMatchesTheRFC7636Example() {
        let pkce = PKCE(verifier: "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk")
        #expect(pkce.challenge == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM")
    }

    @Test func randomVerifiersAreFreshURLSafeAndLongEnough() {
        let first = PKCE.random(), second = PKCE.random()
        #expect(first != second)
        #expect(first.verifier.count == 43)
        #expect(first.verifier.wholeMatch(of: /[A-Za-z0-9_-]+/) != nil)
        #expect(first.challenge.wholeMatch(of: /[A-Za-z0-9_-]{43}/) != nil)
    }

    @Test func authorizeURLSendsOnlyTheChallengeAndTheAppCallback() throws {
        let auth = AuthClient(config: config, transport: StubTransport { _ in (500, [:]) })
        let pkce = PKCE(verifier: "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk")
        let url = auth.googleSignInURL(pkce: pkce)
        let parts = try #require(URLComponents(url: url, resolvingAgainstBaseURL: false))
        #expect("\(parts.scheme!)://\(parts.host!)\(parts.path)" == "https://project.supabase.co/auth/v1/authorize")
        let query = Dictionary(uniqueKeysWithValues: (parts.queryItems ?? []).map { ($0.name, $0.value ?? "") })
        #expect(query == [
            "provider": "google",
            "redirect_to": "greenapple://auth-callback",
            "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
            "code_challenge_method": "s256",
        ])
        #expect(!url.absoluteString.contains(pkce.verifier))
    }

    @Test func callbackCodeIsExchangedWithTheVerifierForASession() async throws {
        let transport = StubTransport { _ in (200, tokenBody()) }
        let auth = AuthClient(config: config, transport: transport, now: { fixedNow })
        let pkce = PKCE(verifier: "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk")
        let session = try await auth.completeGoogleSignIn(
            callback: URL(string: "greenapple://auth-callback?code=8f2c6a1e-2b7d-4c55-9a3e-0d8f3b1c2a4e")!,
            pkce: pkce
        )
        let request = try #require(transport.requests.first)
        #expect(transport.requests.count == 1)
        #expect(request.httpMethod == "POST")
        #expect(request.url?.absoluteString == "https://project.supabase.co/auth/v1/token?grant_type=pkce")
        #expect(request.value(forHTTPHeaderField: "apikey") == "sb_publishable_synthetic")
        #expect(request.value(forHTTPHeaderField: "Authorization") == nil)
        #expect(request.json as? [String: String] == [
            "auth_code": "8f2c6a1e-2b7d-4c55-9a3e-0d8f3b1c2a4e",
            "code_verifier": pkce.verifier,
        ])
        #expect(session.refreshToken == "r2")
        #expect(session.expiresAt == fixedNow + 3600)
        #expect(session.assuranceLevel == "aal1")
    }

    @Test(arguments: [
        ("greenapple://auth-callback?error=access_denied&error_code=signup_disabled&error_description=x#error=access_denied&error_code=signup_disabled&sb=", OAuthError.notInvited),
        ("greenapple://auth-callback#error=access_denied&error_code=signup_disabled", .notInvited),
        ("greenapple://auth-callback?error=access_denied&error_description=signup_disabled", .failed),
        ("greenapple://auth-callback?code=abc&error=server_error", .failed),
        ("greenapple://auth-callback#access_token=implicit&refresh_token=implicit", .failed),
        ("greenapple://elsewhere?code=abc", .failed),
        ("other://auth-callback?code=abc", .failed),
    ])
    func callbackErrorsSendNothingToSupabase(callback: String, expected: OAuthError) async {
        let transport = StubTransport { _ in (200, tokenBody()) }
        let auth = AuthClient(config: config, transport: transport)
        await #expect(throws: expected) {
            try await auth.completeGoogleSignIn(callback: URL(string: callback)!, pkce: .random())
        }
        #expect(transport.requests.isEmpty)
    }

    @Test func aRejectedCodeIsAFailedSignInButAnOutageIsNot() async {
        let callback = URL(string: "greenapple://auth-callback?code=abc")!
        let rejected = AuthClient(config: config, transport: StubTransport { _ in
            (404, ["error_code": "flow_state_not_found", "msg": "x"])
        })
        await #expect(throws: OAuthError.failed) {
            try await rejected.completeGoogleSignIn(callback: callback, pkce: .random())
        }
        let down = AuthClient(config: config, transport: StubTransport { _ in (503, [:]) })
        await #expect(throws: APIError.http(status: 503, code: nil)) {
            try await down.completeGoogleSignIn(callback: callback, pkce: .random())
        }
    }
}
