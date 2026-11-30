#if DEBUG
import Foundation
import PEICore
import Synchronization

/// Debug builds only: launch with `-demo` to see the signed-in screens with made-up data.
/// Nothing leaves the device; every request is answered here.
enum DemoMode {
    static var enabled: Bool { ProcessInfo.processInfo.arguments.contains("-demo") }

    static let config = try! AppConfig(
        apiOrigin: "https://demo.invalid", supabaseURL: "https://demo.invalid",
        publishableKey: "sb_publishable_demo"
    )

    static let session = AuthSession(
        accessToken: "demo.e30.demo", refreshToken: "demo", expiresAt: .distantFuture
    )

    final class Store: SessionStore, @unchecked Sendable {
        private var held: AuthSession? = DemoMode.session
        func load() -> AuthSession? { held }
        func save(_ session: AuthSession) { held = session }
        func clear() { held = nil }
    }

    struct Transport: HTTPTransport {
        func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
            try await Task.sleep(for: .milliseconds(300))
            let path = request.url!.path
            let body: Any
            switch (request.httpMethod ?? "GET", path) {
            case ("GET", "/api/v1/me"):
                body = ["user": ["id": UUID().uuidString, "email": "demo@example.invalid", "display_name": NSNull()],
                        "ledgers": [["id": ledger, "name": "Household", "role": "owner",
                                     "base_currency": "USD", "timezone": TimeZone.current.identifier]]]
            case ("GET", _) where path.hasSuffix("/transactions"):
                body = ["transactions": rows, "next_cursor": NSNull()]
            case ("GET", _) where path.hasSuffix("/categories"):
                body = ["categories": ["Groceries", "Dining", "Transport", "Home"].map {
                    ["id": UUID().uuidString, "name": $0, "direction_scope": "outflow", "is_active": true]
                }]
            case ("POST", _) where path.hasSuffix("/transactions"):
                body = rows[0]
            case ("POST", _) where path.hasSuffix("/bundles"):
                body = ["id": UUID().uuidString, "status": "uploaded", "files": []]
            case ("GET", _) where path.contains("/evidence/bundles/"):
                body = Self.progress(for: request.url!.lastPathComponent)
            default:
                body = ["error": ["code": "not_found"]]
            }
            let data = try JSONSerialization.data(withJSONObject: body)
            let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
            return (data, response)
        }

        private let ledger = "7f0c3a52-1d2e-4b7a-9c11-2f6b8a1e4d90"

        private static let polls = Mutex<[String: Int]>([:])

        /// Each check moves a receipt one step: reading, sorting, then ready to check.
        static func progress(for id: String) -> [String: Any] {
            let count = polls.withLock { counts in
                counts[id, default: 0] += 1
                return counts[id]!
            }
            let status = ["extracting", "interpreting", "review_required"][min(count, 3) - 1]
            return ["id": id, "title": count >= 3 ? "Corner Market" : NSNull(), "status": status,
                    "pending_proposal_id": count >= 3 ? UUID().uuidString : NSNull()]
        }

        private var rows: [[String: Any]] {
            func day(_ offset: Int) -> String {
                BusinessDate.string(for: Date().addingTimeInterval(Double(-offset) * 86_400), timeZone: TimeZone.current.identifier)
            }
            func row(_ kind: String, _ direction: String, _ amount: String, _ day: String, merchant: String? = nil, source: String? = nil) -> [String: Any] {
                ["id": UUID().uuidString, "direction": direction, "transaction_kind": kind, "amount": amount,
                 "currency": "USD", "occurred_on": day, "merchant_display_name": merchant ?? NSNull(),
                 "source_name": source ?? NSNull(), "status": "confirmed"]
            }
            return [
                row("purchase", "outflow", "42.18", day(0), merchant: "Corner Market"),
                row("purchase", "outflow", "6.5", day(0), merchant: "Bean & Leaf Coffee"),
                row("refund", "inflow", "19.99", day(1), source: "Hardware Depot"),
                row("purchase", "outflow", "128.40", day(1), merchant: "City Utilities"),
                row("income", "inflow", "2450", day(3), source: "Payroll"),
                row("purchase", "outflow", "23.75", day(3), merchant: "Noodle House"),
            ]
        }
    }
}
#endif
