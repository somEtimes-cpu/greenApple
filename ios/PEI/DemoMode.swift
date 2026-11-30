#if DEBUG
import Foundation
import PEICore
import Synchronization
import UIKit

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
            let path = request.url!.path.lowercased()  // The app sends UUIDs uppercased.
            let last = URL(filePath: path).lastPathComponent
            let parent = URL(filePath: path).deletingLastPathComponent().lastPathComponent
            let body: Any
            switch (request.httpMethod ?? "GET", path) {
            case ("GET", "/api/v1/me"):
                body = ["user": ["id": UUID().uuidString, "email": "demo@example.invalid", "display_name": NSNull()],
                        "ledgers": [["id": ledger, "name": "Household", "role": "owner",
                                     "base_currency": "USD", "timezone": TimeZone.current.identifier]]]
            case ("GET", _) where path.hasSuffix("/transactions"):
                body = ["transactions": rows, "next_cursor": NSNull()]
            case ("GET", _) where path.contains("/transactions/") && path.hasSuffix("/evidence"):
                body = ["items": Self.payments.first { $0.id == parent }.map(Self.receipts) ?? [], "next_cursor": NSNull()]
            case ("GET", _) where path.contains("/transactions/"):
                body = Self.payments.first { $0.id == last }.map(Self.detail) ?? ["error": ["code": "not_found"]]
            case ("GET", _) where path.hasSuffix("/categories"):
                body = ["categories": Self.categories.map {
                    ["id": $0.id, "name": $0.name, "direction_scope": "both", "is_active": true]
                }]
            case ("GET", _) where path.hasSuffix("/reports/glance"):
                body = Self.glance
            case ("POST", _) where path.hasSuffix("/transactions"):
                body = rows[0]
            case ("POST", _) where path.hasSuffix("/bundles"):
                body = ["id": UUID().uuidString, "status": "uploaded", "files": []]
            case ("GET", _) where path.contains("/evidence/files/"):
                let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
                return (Self.photo(page: Int(parent.suffix(1)) ?? 1), response)
            case ("GET", _) where path.contains("/evidence/bundles/"):
                if let payment = Self.payments.first(where: { Self.bundle($0) == last }) {
                    body = ["id": last, "files": (1...payment.photos).map { page in
                        ["id": Self.file(payment, page: page), "file_order": page - 1,
                         "media_type": "image/png", "state": "processed"]
                    }]
                } else {
                    body = Self.progress(for: last)
                }
            default:
                body = ["error": ["code": "not_found"]]
            }
            let data = try JSONSerialization.data(withJSONObject: body)
            let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
            return (data, response)
        }

        private let ledger = "7f0c3a52-1d2e-4b7a-9c11-2f6b8a1e4d90"

        private static let categories = [
            (id: "1b6f0c2e-4a51-4c8e-9f0a-3d2b7e5a9c01", name: "Groceries"),
            (id: "2c7a1d3f-5b62-4d9f-8a1b-4e3c8f6b0d12", name: "Dining"),
            (id: "3d8b2e4a-6c73-4ea0-9b2c-5f4d9a7c1e23", name: "Transport"),
            (id: "4e9c3f5b-7d84-4fb1-8c3d-6a5e0b8d2f34", name: "Home"),
        ]

        /// A month of made-up totals in the backend's shape, dated around today.
        private static var glance: [String: Any] {
            var calendar = Calendar(identifier: .gregorian)
            calendar.timeZone = .current
            let today = Date()
            let month = calendar.dateInterval(of: .month, for: today)!
            let previous = calendar.date(byAdding: .month, value: -1, to: today)!
            let week = calendar.dateComponents([.weekday], from: today).weekday!
            let monday = calendar.date(byAdding: .day, value: -((week + 5) % 7), to: today)!
            func day(_ date: Date) -> String { BusinessDate.string(for: date, timeZone: TimeZone.current.identifier) }
            func key(_ date: Date) -> String { String(day(date).prefix(7)) }
            func top(_ spent: [(String, String)]) -> [[String: Any]] {
                spent.map { name, amount in
                    ["category_id": categories.first { $0.name == name }?.id ?? "5fad4a6c-8e95-4ac2-9d4e-7b6f1c9e3a45",
                     "name": name, "is_unclassified": name == "Unclassified", "outflows": amount]
                }
            }
            return [
                "today": day(today), "week_from": day(monday),
                "week_to": day(calendar.date(byAdding: .day, value: 6, to: monday)!),
                "month": key(today), "month_from": day(month.start),
                "month_to": day(calendar.date(byAdding: .day, value: -1, to: month.end)!),
                "previous_month": key(previous),
                "currencies": [[
                    "currency": "USD",
                    "today": ["outflows": "48.6800",
                              "top_categories": top([("Groceries", "36.1800"), ("Transport", "12.5000")])],
                    "week": ["outflows": "177.0800",
                             "top_categories": top([("Groceries", "98.3300"), ("Dining", "54.2500"),
                                                    ("Transport", "18.0000"), ("Unclassified", "6.5000")])],
                    "month": ["outflows": "468.8800", "inflows": "2469.9900", "net": "2001.1100",
                              "previous_outflows": "555.1200", "change": "-86.2400",
                              "top_categories": top([("Groceries", "212.4800"), ("Home", "128.4000"),
                                                     ("Dining", "86.2500"), ("Unclassified", "23.7500"),
                                                     ("Transport", "18.0000")])],
                ]],
            ]
        }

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

        /// A made-up payment: its slip, its detail and how many saved photos it has.
        struct Payment {
            let id: String
            let kind: String, direction: String, amount: String, daysAgo: Int
            var merchant: String?
            var source: String?
            var notes: String?
            var allocations: [(category: Int, amount: String)]
            var items: [(name: String, quantity: String?, total: String?)] = []
            var photos = 0
        }

        static let categories = ["Groceries", "Dining", "Transport", "Home", "Income", "Unclassified"]
            .enumerated().map { (id: String(format: "c0000000-0000-4000-8000-%012d", $0.offset), name: $0.element) }

        /// Corner Market has ten items and two photos; Bean & Leaf has neither; Hardware
        /// Depot and Noodle House have one photo each. Item totals add up to the payment.
        static let payments: [Payment] = [
            Payment(id: "d0000000-0000-4000-8000-000000000001", kind: "purchase", direction: "outflow",
                    amount: "42.18", daysAgo: 0, merchant: "Corner Market",
                    allocations: [(0, "35.43"), (3, "6.75")],
                    items: [("Oat milk", nil, "3.49"), ("Sourdough loaf", nil, "4.99"), ("Bananas", "6", "2.79"),
                            ("Dish soap", nil, "6.75"), ("Greek yogurt", "2", "5.29"), ("Spinach", nil, "3.99"),
                            ("Cheddar", nil, "4.50"), ("Limes", "3", "1.89"), ("Coffee beans", nil, "6.20"),
                            ("Sparkling water", nil, "2.29")],
                    photos: 2),
            Payment(id: "d0000000-0000-4000-8000-000000000002", kind: "purchase", direction: "outflow",
                    amount: "6.5", daysAgo: 0, merchant: "Bean & Leaf Coffee", allocations: [(1, "6.5")]),
            Payment(id: "d0000000-0000-4000-8000-000000000003", kind: "refund", direction: "inflow",
                    amount: "19.99", daysAgo: 1, source: "Hardware Depot", notes: "Returned the spare battery.",
                    allocations: [(3, "19.99")], items: [("Drill battery 18V", nil, "19.99")], photos: 1),
            Payment(id: "d0000000-0000-4000-8000-000000000004", kind: "purchase", direction: "outflow",
                    amount: "128.40", daysAgo: 1, merchant: "City Utilities", allocations: [(5, "128.40")]),
            Payment(id: "d0000000-0000-4000-8000-000000000005", kind: "income", direction: "inflow",
                    amount: "2450", daysAgo: 3, source: "Payroll", allocations: [(4, "2450")]),
            Payment(id: "d0000000-0000-4000-8000-000000000006", kind: "purchase", direction: "outflow",
                    amount: "23.75", daysAgo: 3, merchant: "Noodle House", allocations: [(1, "20.00"), (5, "3.75")],
                    items: [("Dan dan noodles", nil, "14.50"), ("Spring rolls", "2", "5.50"), ("Jasmine tea", nil, nil)],
                    photos: 1),
        ]

        private static func day(_ offset: Int) -> String {
            BusinessDate.string(for: Date().addingTimeInterval(Double(-offset) * 86_400), timeZone: TimeZone.current.identifier)
        }

        private static func summary(_ payment: Payment) -> [String: Any] {
            ["id": payment.id, "direction": payment.direction, "transaction_kind": payment.kind,
             "amount": payment.amount, "currency": "USD", "occurred_on": day(payment.daysAgo),
             "merchant_display_name": payment.merchant ?? NSNull(), "source_name": payment.source ?? NSNull(),
             "status": "confirmed"]
        }

        private static func detail(_ payment: Payment) -> [String: Any] {
            summary(payment).merging([
                "notes": payment.notes ?? NSNull(),
                "allocations": payment.allocations.map { ["category_id": categories[$0.category].id, "amount": $0.amount] },
                "items": payment.items.enumerated().map { index, item in
                    ["id": UUID().uuidString, "item_order": index, "raw_description": item.name.uppercased(),
                     "display_name": item.name, "quantity": item.quantity as Any? ?? NSNull(),
                     "total_amount": item.total as Any? ?? NSNull()] as [String: Any]
                },
            ]) { $1 }
        }

        private static func bundle(_ payment: Payment) -> String {
            "b" + payment.id.dropFirst()
        }

        private static func file(_ payment: Payment, page: Int) -> String {
            "f" + payment.id.dropFirst().dropLast() + String(page)
        }

        private static func receipts(_ payment: Payment) -> [[String: Any]] {
            payment.photos == 0 ? [] : [["id": bundle(payment), "title": (payment.merchant ?? payment.source) as Any? ?? NSNull(),
                                         "file_count": payment.photos]]
        }

        /// A placeholder drawn here, never a real receipt: paper, a heading and ruled lines.
        static func photo(page: Int) -> Data {
            let size = CGSize(width: 600, height: 900)
            return UIGraphicsImageRenderer(size: size).pngData { context in
                UIColor(white: 0.97, alpha: 1).setFill()
                context.fill(CGRect(origin: .zero, size: size))
                let heading = "Sample receipt · page \(page)" as NSString
                heading.draw(at: CGPoint(x: 48, y: 56), withAttributes: [
                    .font: UIFont.monospacedSystemFont(ofSize: 30, weight: .bold), .foregroundColor: UIColor.darkGray,
                ])
                UIColor.lightGray.setFill()
                for line in 0..<16 {
                    let width = [420, 360, 400, 300][line % 4]
                    context.fill(CGRect(x: 48, y: 150 + line * 44, width: width, height: 12))
                }
            }
        }

        private var rows: [[String: Any]] { Self.payments.map(Self.summary) }
    }
}
#endif
