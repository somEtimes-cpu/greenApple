import PEICore
import SwiftUI

@main
struct PEIApp: App {
    @State private var model = AppModel()
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(model)
                // Keep financial data out of the app switcher snapshot.
                .overlay { if scenePhase != .active { PrivacyCover() } }
                .task { await model.start() }
                .onChange(of: scenePhase) { _, phase in
                    if phase == .background { model.lock() }
                }
        }
    }
}

struct RootView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        switch model.phase {
        case .unconfigured:
            MessageView(
                title: "Not set up",
                message: "Copy ios/Config.example.plist to ios/PEI/Config.plist, fill it in, then build again."
            )
        case .starting:
            ProgressView("Connecting securely…")
        case .signedOut:
            SignInView()
        case .needsCode(let factorID):
            CodeView(factorID: factorID)
        case .locked:
            LockView()
        case .failed(let message):
            MessageView(title: "Can’t open your expenses", message: message, retry: true)
        case .ready(let me):
            if model.ledger == nil {
                NavigationStack { LedgerPicker(ledgers: me.ledgers).navigationTitle("Choose ledger") }
            } else {
                MainView(me: me)
            }
        }
    }
}

struct PrivacyCover: View {
    var body: some View {
        ZStack {
            Rectangle().fill(.background)
            Image(systemName: "lock.fill").font(.largeTitle).foregroundStyle(.secondary)
        }
        .ignoresSafeArea()
        .accessibilityHidden(true)
    }
}
