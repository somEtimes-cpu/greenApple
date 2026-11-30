import PEICore
import SwiftUI

struct SignInView: View {
    @Environment(AppModel.self) private var model
    @State private var email = ""
    @State private var password = ""
    @State private var error: String?
    @State private var working = false

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Email", text: $email)
                        .textContentType(.username)
                        .keyboardType(.emailAddress)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    SecureField("Password", text: $password)
                        .textContentType(.password)
                        .onSubmit(submit)
                } footer: {
                    if let error { Text(error).foregroundStyle(.red) }
                }
                Button(action: submit) {
                    if working { ProgressView() } else { Text("Sign in") }
                }
                .disabled(working || email.isEmpty || password.isEmpty)
            }
            .navigationTitle("Sign in")
        }
    }

    private func submit() {
        guard !working else { return }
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
        NavigationStack {
            Form {
                Section {
                    TextField("6-digit code", text: $code)
                        .textContentType(.oneTimeCode)
                        .keyboardType(.numberPad)
                        .onChange(of: code) { _, value in code = String(value.filter(\.isNumber).prefix(6)) }
                } header: {
                    Text("Enter the code from your authenticator app.")
                } footer: {
                    if let error { Text(error).foregroundStyle(.red) }
                }
                Button(action: submit) {
                    if working { ProgressView() } else { Text("Verify") }
                }
                .disabled(working || code.count != 6)
                Button("Sign out", role: .destructive) { Task { await model.signOut() } }
            }
            .navigationTitle("Verify it’s you")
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
        VStack(spacing: 20) {
            Image(systemName: "lock.fill").font(.system(size: 44)).foregroundStyle(.secondary)
            Text("Expenses are locked").font(.title3.weight(.semibold))
            Button("Unlock") { Task { await model.unlock() } }
                .buttonStyle(.borderedProminent)
            Button("Sign out", role: .destructive) { Task { await model.signOut() } }
        }
        .padding()
    }
}

struct MessageView: View {
    @Environment(AppModel.self) private var model
    let title: String
    let message: String
    var retry = false

    var body: some View {
        ContentUnavailableView {
            Label(title, systemImage: "exclamationmark.triangle")
        } description: {
            Text(message)
        } actions: {
            if retry {
                Button("Try again") { Task { await model.loadAccount() } }
                    .buttonStyle(.borderedProminent)
                Button("Sign out", role: .destructive) { Task { await model.signOut() } }
            }
        }
    }
}

struct LedgerPicker: View {
    @Environment(AppModel.self) private var model
    let ledgers: [Ledger]

    var body: some View {
        List(ledgers) { ledger in
            Button {
                model.ledgerID = ledger.id
            } label: {
                HStack {
                    VStack(alignment: .leading) {
                        Text(ledger.name).foregroundStyle(.primary)
                        Text("\(ledger.role.label) · \(ledger.baseCurrency)")
                            .font(.footnote).foregroundStyle(.secondary)
                    }
                    Spacer()
                    if ledger.id == model.ledgerID { Image(systemName: "checkmark").accessibilityLabel("Open") }
                }
            }
        }
    }
}
