import Foundation
import Testing
@testable import GreenAppleCore

@Suite struct ConfigTests {
    @Test func acceptsHTTPSOriginsAndPublishableKey() throws {
        let parsed = try AppConfig(plist: [
            "APIOrigin": "https://greenapple.example.ts.net/",
            "SupabaseURL": "https://project.supabase.co",
            "SupabasePublishableKey": "sb_publishable_abc-123",
        ])
        #expect(parsed.apiOrigin.absoluteString == "https://greenapple.example.ts.net")
    }

    @Test(arguments: [
        "http://greenapple.example.ts.net", "https://greenapple.example.ts.net/api", "https://user@greenapple.example.ts.net",
        "https://greenapple.example.ts.net?x=1", "greenapple.example.ts.net",
    ])
    func rejectsAnythingButAnHTTPSOrigin(origin: String) {
        #expect(throws: ConfigError.invalid("APIOrigin")) {
            try AppConfig(apiOrigin: origin, supabaseURL: "https://p.supabase.co", publishableKey: "sb_publishable_x")
        }
    }

    @Test func rejectsSecretKeysAndMissingValues() {
        #expect(throws: ConfigError.invalid("SupabasePublishableKey")) {
            try AppConfig(apiOrigin: "https://a.ts.net", supabaseURL: "https://p.supabase.co", publishableKey: "sb_secret_x")
        }
        #expect(throws: ConfigError.missing("APIOrigin")) { try AppConfig(plist: [:]) }
    }
}

@Suite struct MoneyTests {
    @Test(arguments: [
        ("12.5", "12.5"), ("1,234.50", "1234.50"), ("12,5", "12.5"), ("0012.30", "12.30"),
        ("0.5", "0.5"), (" 7 ", "7"), ("999999999999999.9999", "999999999999999.9999"),
    ])
    func normalizesValidAmountsWithoutChangingDigits(input: String, expected: String) {
        #expect(Money.normalize(input) == expected)
    }

    @Test(arguments: ["0", "0.00", "", "abc", "-5", "12.34567", "1.2.3", "1000000000000000", "1e3"])
    func rejectsZeroNegativeAndOverPreciseAmounts(input: String) {
        #expect(Money.normalize(input) == nil)
    }

    @Test func displayKeepsEveryReturnedDigit() {
        let us = Locale(identifier: "en_US")
        #expect(Money.display("12.5", currency: "USD", locale: us) == "$12.50")
        #expect(Money.display("12.3456", currency: "USD", locale: us) == "$12.3456")
        #expect(Money.display("1200", currency: "JPY", locale: us) == "¥1,200")
        // Report totals pad to four places; the padding isn't shown.
        #expect(Money.display("86.0000", currency: "USD", locale: us) == "$86.00")
        #expect(Money.display("0.0001", currency: "USD", locale: us) == "$0.0001")
        #expect(Money.display("10.1230", currency: "USD", locale: us) == "$10.123")
    }

    @Test func businessDateUsesTheLedgerTimezone() {
        let instant = Date(timeIntervalSince1970: 1_767_225_600)  // 2026-01-01T00:00:00Z
        #expect(BusinessDate.string(for: instant, timeZone: "UTC") == "2026-01-01")
        #expect(BusinessDate.string(for: instant, timeZone: "America/Los_Angeles") == "2025-12-31")
    }
}

@Suite struct NewTransactionTests {
    @Test func allocatesTheExactAmountToOneCategory() throws {
        let category = UUID()
        let body = NewTransaction(
            kind: .purchase, amount: "12.50", currency: "USD", occurredOn: "2026-11-29",
            merchant: "  Corner Store ", notes: "   ", category: category
        )
        let json = try JSONSerialization.jsonObject(with: Wire.encoder.encode(body)) as! [String: Any]
        #expect(json["direction"] as? String == "outflow")
        #expect(json["transaction_kind"] as? String == "purchase")
        #expect(json["occurred_on"] as? String == "2026-11-29")
        #expect(json["merchant_display_name"] as? String == "Corner Store")
        #expect(json["notes"] == nil)
        let allocations = json["allocations"] as! [[String: Any]]
        #expect(allocations.count == 1)
        #expect(allocations[0]["amount"] as? String == "12.50")
        #expect(allocations[0]["category_id"] as? String == category.uuidString)
    }

    @Test func withoutACategoryItStaysUnclassified() throws {
        let body = NewTransaction(
            kind: .refund, amount: "3", currency: "EUR", occurredOn: "2026-11-29",
            merchant: nil, notes: nil, category: nil
        )
        let json = try JSONSerialization.jsonObject(with: Wire.encoder.encode(body)) as! [String: Any]
        #expect(json["direction"] as? String == "inflow")
        #expect((json["allocations"] as? [Any])?.isEmpty == true)
        #expect(json["merchant_display_name"] == nil)
    }

    @Test func quickAddKindsHaveTheirOnlyValidDirection() {
        #expect(QuickAddKind.allCases.map(\.direction) == [.outflow, .inflow, .inflow, .inflow])
    }
}
