import Foundation
import LocalAuthentication
import Observation
import GreenAppleCore

/// The app's one source of truth: where the person is in sign-in and which ledger is open.
@MainActor @Observable
final class AppModel {
    enum Phase: Equatable {
        case unconfigured
        case starting
        case signedOut
        case needsCode(factorID: String)
        case locked
        case ready(Me)
        case failed(String)
    }

    private(set) var phase: Phase = .starting
    var ledgerID: UUID? {
        didSet { UserDefaults.standard.set(ledgerID?.uuidString, forKey: "ledger") }
    }

    private let auth: AuthClient?
    private let sessions: SessionManager?
    let api: APIClient?

    init(bundle: Bundle = .main) {
        var transport: HTTPTransport = URLSessionTransport()
        var store: SessionStore = KeychainSessionStore()
        var loaded = bundle.url(forResource: "Config", withExtension: "plist")
            .flatMap { NSDictionary(contentsOf: $0) as? [String: Any] }
            .flatMap { try? AppConfig(plist: $0) }
        #if DEBUG
        if DemoMode.enabled { (loaded, transport, store) = (DemoMode.config, DemoMode.Transport(), DemoMode.Store()) }
        #endif
        guard let config = loaded else {
            (auth, sessions, api) = (nil, nil, nil)
            phase = .unconfigured
            return
        }
        let auth = AuthClient(config: config, transport: transport)
        let sessions = SessionManager(auth: auth, store: store)
        (self.auth, self.sessions) = (auth, sessions)
        api = APIClient(origin: config.apiOrigin, transport: transport, sessions: sessions)
        ledgerID = UserDefaults.standard.string(forKey: "ledger").flatMap(UUID.init)
    }

    var ledger: Ledger? {
        guard case .ready(let me) = phase else { return nil }
        return me.ledgers.first { $0.id == ledgerID }
    }

    func start() async {
        guard let sessions else { return }
        if await sessions.current == nil {
            phase = .signedOut
        } else {
            phase = .locked
            await unlock()
        }
    }

    /// Hides everything when the app leaves the screen; Face ID or the passcode reopens it.
    func lock() {
        if case .ready = phase { phase = .locked }
    }

    func unlock() async {
        #if DEBUG
        if DemoMode.enabled { return await loadAccount() }
        #endif
        let context = LAContext()
        if context.canEvaluatePolicy(.deviceOwnerAuthentication, error: nil) {
            let passed = (try? await context.evaluatePolicy(
                .deviceOwnerAuthentication, localizedReason: "Unlock your expenses"
            )) ?? false
            guard passed else { return }
        }
        await loadAccount()
    }

    func signIn(email: String, password: String) async throws {
        guard let auth else { return }
        try await begin(try await auth.signIn(email: email, password: password))
    }

    /// Google through Supabase: `authenticate` shows the system web sheet and returns the
    /// callback URL. The PKCE verifier never leaves this device until the code exchange.
    func signInWithGoogle(authenticate: (URL) async throws -> URL) async throws {
        guard let auth else { return }
        let pkce = PKCE.random()
        let callback = try await authenticate(auth.googleSignInURL(pkce: pkce))
        try await begin(try await auth.completeGoogleSignIn(callback: callback, pkce: pkce))
    }

    /// Every sign-in ends the same way: keep the session, then the authenticator code if one is set up.
    private func begin(_ session: AuthSession) async throws {
        guard let auth, let sessions else { return }
        await sessions.replace(with: session)
        if session.assuranceLevel != "aal2", let factor = try await auth.verifiedTOTPFactors(session).first {
            phase = .needsCode(factorID: factor)
        } else {
            await loadAccount()
        }
    }

    func submitCode(_ code: String, factorID: String) async throws {
        guard let auth, let sessions else { return }
        _ = try await sessions.accessToken()
        guard let held = await sessions.current else { return phase = .signedOut }
        await sessions.replace(with: try await auth.verifyTOTP(factorID: factorID, code: code, session: held))
        await loadAccount()
    }

    func signOut() async {
        await sessions?.signOut()
        ledgerID = nil
        phase = .signedOut
    }

    func loadAccount() async {
        guard let api, let sessions else { return }
        phase = .starting
        do {
            let me = try await api.me()
            if let id = ledgerID, !me.ledgers.contains(where: { $0.id == id }) { ledgerID = nil }
            if ledgerID == nil, me.ledgers.count == 1 { ledgerID = me.ledgers[0].id }
            phase = .ready(me)
        } catch APIError.http(status: 401, code: .some("mfa_required")) {
            await askForCode()
        } catch APIError.signedOut, APIError.http(status: 401, code: _) {
            await sessions.replace(with: nil)
            phase = .signedOut
        } catch {
            phase = .failed(Self.message(for: error))
        }
    }

    private func askForCode() async {
        guard let auth, let sessions else { return }
        do {
            _ = try await sessions.accessToken()
            guard let held = await sessions.current else { return phase = .signedOut }
            if let factor = try await auth.verifiedTOTPFactors(held).first {
                phase = .needsCode(factorID: factor)
            } else {
                phase = .failed("No supported authenticator is set up. Ask the person who runs this app for help.")
            }
        } catch {
            phase = .failed(Self.message(for: error))
        }
    }

    /// Plain-language text for every failure the app can show. Never includes server text.
    static func message(for error: Error) -> String {
        switch error as? OAuthError {
        case .notInvited: return "This app is invite-only. Ask the person who runs it for access."
        case .failed: return "Google sign-in didn’t finish. Try again."
        case nil: break
        }
        guard let error = error as? APIError else { return "Something went wrong. Try again." }
        switch error {
        case .network:
            return "Couldn’t reach the server. Check that Tailscale is on, then try again."
        case .signedOut:
            return "Please sign in again."
        case .invalidResponse:
            return "The server sent something unexpected. Try again in a moment."
        case .http(let status, let code):
            switch code {
            case "invalid_credentials", "invalid_grant":
                return "That email and password don’t match. Try again."
            case "mfa_verification_failed", "invalid_code":
                return "That code didn’t work. Enter a fresh one from your authenticator app."
            case "not_invited":
                return "This account isn’t set up here yet. Ask the person who runs this app."
            case "account_deleted":
                return "Your account here has been deleted."
            case "insufficient_ledger_role", "insufficient_role":
                return "You can view this ledger but not change it."
            case "identity_provider_unavailable":
                return "We can’t verify sign-ins right now. Try again in a moment."
            default:
                if status == 429 { return "Too many tries. Wait a minute, then try again." }
                if status >= 500 { return "Something went wrong on the server. Try again in a moment." }
                return "That didn’t work. Check the details and try again."
            }
        }
    }
}
