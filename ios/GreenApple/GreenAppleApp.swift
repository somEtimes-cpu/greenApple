import GreenAppleCore
import SwiftUI

@main
struct GreenAppleApp: App {
    @State private var model = AppModel()
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(model)
                // Keep financial data out of the app switcher snapshot.
                .overlay { if scenePhase != .active { PrivacyCover() } }
                .tint(Palette.ink)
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
                message: "Copy ios/Config.example.plist to ios/GreenApple/Config.plist, fill it in, then build again."
            )
        case .starting:
            ConnectingView()
        case .signedOut:
            SignInView()
        case .needsCode(let factorID):
            CodeView(factorID: factorID)
        case .locked:
            LockView()
        case .failed(let message):
            MessageView(title: "Couldn’t open your account", message: message, retry: true)
        case .ready(let me):
            if model.ledger == nil {
                NavigationStack {
                    Page(title: "Choose ledger") { LedgerList(ledgers: me.ledgers) }
                }
            } else {
                MainView(me: me)
            }
        }
    }
}

struct PrivacyCover: View {
    var body: some View {
        ZStack {
            Palette.canvas
            BrandMark()
        }
        .ignoresSafeArea()
        .accessibilityHidden(true)
    }
}
