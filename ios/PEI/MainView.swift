import PEICore
import SwiftUI

struct MainView: View {
    @Environment(AppModel.self) private var model
    let me: Me

    var body: some View {
        if let ledger = model.ledger, let api = model.api {
            TabView {
                Tab("History", systemImage: "list.bullet") {
                    HistoryView(api: api, ledger: ledger)
                }
                Tab("Add", systemImage: "plus.circle") {
                    AddPaymentView(api: api, ledger: ledger)
                }
                Tab("Scan", systemImage: "doc.viewfinder") {
                    ScanView(api: api, ledger: ledger)
                }
                Tab("Account", systemImage: "person.crop.circle") {
                    AccountView(me: me, ledger: ledger)
                }
            }
            // A new ledger starts every tab fresh.
            .id(ledger.id)
        }
    }
}

struct AccountView: View {
    @Environment(AppModel.self) private var model
    let me: Me
    let ledger: Ledger

    var body: some View {
        NavigationStack {
            List {
                Section("Signed in as") {
                    Text(me.user.email ?? "Unknown email")
                }
                Section("Ledger") {
                    NavigationLink {
                        LedgerPicker(ledgers: me.ledgers).navigationTitle("Choose ledger")
                    } label: {
                        LabeledContent(ledger.name, value: ledger.role.label)
                    }
                }
                Section {
                    Text("Reports, targets, claims and settings are on the web app.")
                        .font(.footnote).foregroundStyle(.secondary)
                }
                Button("Sign out", role: .destructive) { Task { await model.signOut() } }
            }
            .navigationTitle("Account")
        }
    }
}
