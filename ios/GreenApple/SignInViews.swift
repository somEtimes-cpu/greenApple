import AuthenticationServices
import GreenAppleCore
import SwiftUI

/// `.auth-card`: the web's sign-in panel, centered on the canvas.
struct AuthCard<Content: View>: View {
    let title: String
    @ViewBuilder var content: Content

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                HStack(spacing: 12) {
                    BrandMark()
                    Text("greenApple")
                        .font(Typography.button)
                        .foregroundStyle(Palette.ink)
                }
                Text(title)
                    .font(Typography.pageTitle)
                    .foregroundStyle(Palette.ink)
                    .accessibilityAddTraits(.isHeader)
                content
            }
            .padding(24)
            .frame(maxWidth: 440, alignment: .leading)
            .cardSurface(cornerRadius: 28)
            .padding(16)
            .frame(maxWidth: .infinity)
            .padding(.top, 48)
        }
        .scrollDismissesKeyboard(.interactively)
        .background(Palette.canvas.ignoresSafeArea())
    }
}

struct SignInView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.webAuthenticationSession) private var webAuthenticationSession
    @State private var email = ""
    @State private var password = ""
    @State private var error: String?
    @State private var working = false
    @FocusState private var focus: Bool

    var body: some View {
        AuthCard(title: "Sign in") {
            VStack(alignment: .leading, spacing: 16) {
                if let error { Notice(kind: .danger, text: error) }
                Field(label: "Email") {
                    TextField("", text: $email)
                        .textContentType(.username)
                        .keyboardType(.emailAddress)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                }
                Field(label: "Password") {
                    SecureField("", text: $password)
                        .textContentType(.password)
                        .onSubmit(submit)
                }
                Button(working ? "Signing in…" : "Sign in", action: submit)
                    .buttonStyle(.pill(.primary, fullWidth: true))
                    .disabled(working || email.isEmpty || password.isEmpty)
                HStack(spacing: 12) {
                    Hairline()
                    Text("or").font(Typography.caption).foregroundStyle(Palette.inkMuted)
                    Hairline()
                }
                Button("Continue with Google", action: google)
                    .buttonStyle(.pill(.secondary, fullWidth: true))
                    .disabled(working)
            }
        }
    }

    private func google() {
        guard !working else { return }
        working = true
        error = nil
        Task {
            do {
                try await model.signInWithGoogle { url in
                    // Ephemeral: no Google or Supabase cookies are left in the shared browser.
                    try await webAuthenticationSession.authenticate(
                        using: url, callbackURLScheme: AuthClient.callbackScheme,
                        preferredBrowserSession: .ephemeral
                    )
                }
            } catch ASWebAuthenticationSessionError.canceledLogin {
                // Closing the Google sheet is a choice, not an error.
            } catch {
                self.error = AppModel.message(for: error)
            }
            working = false
        }
    }

    private func submit() {
        guard !working, !email.isEmpty, !password.isEmpty else { return }
        working = true
        error = nil
        Task {
            do {
                try await model.signIn(email: email.trimmingCharacters(in: .whitespaces), password: password)
                password = ""
            } catch {
                self.error = AppModel.message(for: error)
            }
            working = false
        }
    }
}

struct CodeView: View {
    @Environment(AppModel.self) private var model
    let factorID: String
    @State private var code = ""
    @State private var error: String?
    @State private var working = false

    var body: some View {
        AuthCard(title: "Verify it’s you") {
            VStack(alignment: .leading, spacing: 16) {
                Text("Verify your authenticator before opening your financial data.")
                    .font(Typography.body).foregroundStyle(Palette.ink)
                if let error { Notice(kind: .danger, text: error) }
                Field(label: "Authenticator code") {
                    TextField("", text: $code)
                        .textContentType(.oneTimeCode)
                        .keyboardType(.numberPad)
                        .monospacedDigit()
                        .onChange(of: code) { _, value in code = String(value.filter(\.isNumber).prefix(6)) }
                }
                Text("Enter the six-digit code from your authenticator app.")
                    .font(.subheadline).foregroundStyle(Palette.inkMuted)
                Button(working ? "Verifying…" : "Verify and continue", action: submit)
                    .buttonStyle(.pill(.primary, fullWidth: true))
                    .disabled(working || code.count != 6)
                Button("Sign out") { Task { await model.signOut() } }
                    .buttonStyle(.pill(.quiet))
            }
        }
    }

    private func submit() {
        working = true
        error = nil
        Task {
            do {
                try await model.submitCode(code, factorID: factorID)
            } catch {
                self.error = AppModel.message(for: error)
                code = ""
            }
            working = false
        }
    }
}

struct LockView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        AuthCard(title: "Locked") {
            VStack(alignment: .leading, spacing: 16) {
                Text("Unlock to see your expenses.")
                    .font(Typography.body).foregroundStyle(Palette.inkMuted)
                Button("Unlock") { Task { await model.unlock() } }
                    .buttonStyle(.pill(.primary, fullWidth: true))
                Button("Sign out") { Task { await model.signOut() } }
                    .buttonStyle(.pill(.quiet))
            }
        }
    }
}

struct MessageView: View {
    @Environment(AppModel.self) private var model
    let title: String
    let message: String
    var retry = false

    var body: some View {
        AuthCard(title: title) {
            VStack(alignment: .leading, spacing: 16) {
                Notice(kind: retry ? .danger : .info, text: message)
                if retry {
                    Button("Try again") { Task { await model.loadAccount() } }
                        .buttonStyle(.pill(.primary, fullWidth: true))
                    Button("Sign out") { Task { await model.signOut() } }
                        .buttonStyle(.pill(.quiet))
                }
            }
        }
    }
}

struct ConnectingView: View {
    var body: some View {
        VStack(spacing: 12) {
            ProgressView().tint(Palette.inkMuted)
            Text("Connecting securely…").font(Typography.body).foregroundStyle(Palette.inkMuted)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Palette.canvas.ignoresSafeArea())
    }
}

/// The web's ledger list: name with role and currency, the open one checked.
struct LedgerList: View {
    @Environment(AppModel.self) private var model
    let ledgers: [Ledger]

    var body: some View {
        Card(padding: 0) {
            VStack(spacing: 0) {
                ForEach(Array(ledgers.enumerated()), id: \.element.id) { index, ledger in
                    if index > 0 { Hairline().padding(.horizontal, 16) }
                    Button { model.ledgerID = ledger.id } label: {
                        HStack(spacing: 12) {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(ledger.name).font(Typography.body)
                                    .foregroundStyle(Palette.ink)
                                Text("\(ledger.role.label) · \(ledger.baseCurrency)")
                                    .font(Typography.caption).foregroundStyle(Palette.inkMuted)
                            }
                            Spacer()
                            if ledger.id == model.ledgerID {
                                Image(systemName: "checkmark").font(.body.weight(.semibold))
                                    .foregroundStyle(Palette.inflow)
                            }
                        }
                        .padding(.horizontal, 16)
                        .padding(.vertical, 12)
                        .frame(minHeight: 44)
                        .contentShape(.rect)
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(ledger.id == model.ledgerID ? .isSelected : [])
                }
            }
        }
    }
}
