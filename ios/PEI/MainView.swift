import PEICore
import SwiftUI

/// The phone tabs, the same four as the web at phone width. Capturing a receipt is the
/// main job, so the app opens there (viewers, who can't add, open on History); typing a
/// payment in is offered from Add receipt. Active tabs take the web's leaf-ink color.
struct MainView: View {
    enum Section: Hashable { case receipt, history, reports, account }

    @Environment(AppModel.self) private var model
    let me: Me
    @State private var section: Section?
    /// A filter Reports asks History to show, such as one category this month.
    @State private var historyRequest: HistoryFilter?

    var body: some View {
        if let ledger = model.ledger, let api = model.api {
            TabView(selection: Binding(
                get: { section ?? (ledger.canEdit ? .receipt : .history) },
                set: { section = $0 }
            )) {
                Tab("Add receipt", systemImage: "camera", value: .receipt) {
                    ScanView(api: api, ledger: ledger)
                }
                Tab("History", systemImage: "list.bullet", value: .history) {
                    HistoryView(api: api, ledger: ledger, requested: $historyRequest)
                }
                Tab("Reports", systemImage: "chart.bar", value: .reports) {
                    ReportsView(api: api, ledger: ledger) { filter in
                        historyRequest = filter
                        section = .history
                    }
                }
                Tab("Account", systemImage: "person", value: Section.account) {
                    AccountView(me: me, ledger: ledger)
                }
            }
            .tint(Palette.leafInk)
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
            Page(title: "Account") {
                Card {
                    Text("Signed in as").font(Typography.label).foregroundStyle(Palette.inkMuted)
                    Text(me.user.email ?? "Unknown email")
                        .font(Typography.body.weight(.semibold)).foregroundStyle(Palette.ink)
                }
                VStack(alignment: .leading, spacing: 8) {
                    Text("Ledger").font(Typography.label).foregroundStyle(Palette.inkMuted)
                    LedgerList(ledgers: me.ledgers)
                }
                Notice(kind: .info, text: "The full report, targets, claims and settings are in the web app.")
                Button("Sign out") { Task { await model.signOut() } }
                    .buttonStyle(.pill(.secondary, fullWidth: true))
            }
            .tint(Palette.ink)
        }
    }
}
