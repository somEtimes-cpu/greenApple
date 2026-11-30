import Foundation
import Testing
@testable import GreenAppleCore

@Suite struct AuthClientTests {
    @Test func signInPostsThePasswordGrantWithThePublishableKeyOnly() async throws {
        let transport = StubTransport { _ in (200, tokenBody()) }
        let auth = AuthClient(config: config, transport: transport, now: { fixedNow })
        let signedIn = try await auth.signIn(email: "a@example.invalid", password: "pw")
        let request = try #require(transport.requests.first)
        #expect(request.url?.absoluteString == "https://project.supabase.co/auth/v1/token?grant_type=password")
        #expect(request.value(forHTTPHeaderField: "apikey") == "sb_publishable_synthetic")
        #expect(request.value(forHTTPHeaderField: "Authorization") == nil)
        #expect(request.json["email"] as? String == "a@example.invalid")
        #expect(signedIn.refreshToken == "r2")
        #expect(signedIn.expiresAt == fixedNow + 3600)
        #expect(signedIn.assuranceLevel == "aal1")
    }

    @Test func wrongPasswordSurfacesTheAuthErrorCode() async {
        let transport = StubTransport { _ in (400, ["error_code": "invalid_credentials", "msg": "x"]) }
        let auth = AuthClient(config: config, transport: transport)
        await #expect(throws: APIError.http(status: 400, code: "invalid_credentials")) {
            try await auth.signIn(email: "a@example.invalid", password: "bad")
        }
    }

    @Test func totpChallengeThenVerifyReturnsAnAAL2Session() async throws {
        let factor = "0b5a1a52-2f8e-4c39-9d43-0b2d0c0f4a11"
        let transport = StubTransport { request in
            switch request.url!.path {
            case "/auth/v1/user":
                return (200, ["factors": [
                    ["id": factor, "factor_type": "totp", "status": "verified"],
                    ["id": "x", "factor_type": "totp", "status": "unverified"],
                ]])
            case "/auth/v1/factors/\(factor)/challenge": return (200, ["id": "challenge-1"])
            case "/auth/v1/factors/\(factor)/verify": return (200, tokenBody(access: token(aal: "aal2")))
            default: return (404, [:])
            }
        }
        let auth = AuthClient(config: config, transport: transport, now: { fixedNow })
        let held = session(expiresIn: 3600)
        #expect(try await auth.verifiedTOTPFactors(held) == [factor])
        let upgraded = try await auth.verifyTOTP(factorID: factor, code: "123456", session: held)
        #expect(upgraded.assuranceLevel == "aal2")
        let verify = transport.requests.last!
        #expect(verify.json["challenge_id"] as? String == "challenge-1")
        #expect(verify.json["code"] as? String == "123456")
        #expect(verify.value(forHTTPHeaderField: "Authorization") == "Bearer \(held.accessToken)")
    }
}

@Suite struct SessionManagerTests {
    @Test func freshTokensAreUsedWithoutARefresh() async throws {
        let transport = StubTransport { _ in Issue.record("unexpected request"); return (500, [:]) }
        let held = session(expiresIn: 600)
        let manager = SessionManager(
            auth: AuthClient(config: config, transport: transport), store: MemoryStore(held), now: { fixedNow }
        )
        #expect(try await manager.accessToken() == held.accessToken)
    }

    @Test func concurrentCallersShareOneRefreshAndTheRotatedTokenIsSaved() async throws {
        let transport = StubTransport { _ in (200, tokenBody(refresh: "rotated")) }
        let store = MemoryStore(session(expiresIn: 30))
        let manager = SessionManager(
            auth: AuthClient(config: config, transport: transport, now: { fixedNow }), store: store, now: { fixedNow }
        )
        async let first = manager.accessToken()
        async let second = manager.accessToken()
        _ = try await (first, second)
        #expect(transport.requests.count == 1)
        #expect(transport.requests[0].json["refresh_token"] as? String == "r1")
        #expect(store.load()?.refreshToken == "rotated")
    }

    @Test func aRejectedRefreshSignsOutAndClearsTheStore() async {
        let transport = StubTransport { _ in (400, ["error_code": "refresh_token_already_used"]) }
        let store = MemoryStore(session(expiresIn: 0))
        let manager = SessionManager(
            auth: AuthClient(config: config, transport: transport), store: store, now: { fixedNow }
        )
        await #expect(throws: APIError.signedOut) { try await manager.accessToken() }
        #expect(store.load() == nil)
    }
}

@Suite struct APIClientTests {
    func client(_ transport: StubTransport, session held: AuthSession = session(expiresIn: 600)) -> APIClient {
        let manager = SessionManager(
            auth: AuthClient(config: config, transport: transport, now: { fixedNow }),
            store: MemoryStore(held), now: { fixedNow }
        )
        return APIClient(origin: config.apiOrigin, transport: transport, sessions: manager)
    }

    @Test func meDecodesWithTheBearerToken() async throws {
        let ledger = UUID()
        let transport = StubTransport { _ in
            (200, ["user": ["id": UUID().uuidString, "email": "a@example.invalid", "display_name": NSNull()],
                   "ledgers": [["id": ledger.uuidString, "name": "Home", "role": "viewer",
                                "base_currency": "USD", "timezone": "America/New_York"]]])
        }
        let me = try await client(transport).me()
        #expect(me.user.email == "a@example.invalid")
        #expect(me.ledgers.first?.id == ledger)
        #expect(me.ledgers.first?.canEdit == false)
        #expect(transport.requests[0].url?.absoluteString == "https://greenapple.example.ts.net/api/v1/me")
        #expect(transport.requests[0].value(forHTTPHeaderField: "Authorization")?.hasPrefix("Bearer ") == true)
    }

    @Test func historyAsksForConfirmedPaymentsOnly() async throws {
        let ledger = UUID()
        let transport = StubTransport { _ in (200, ["transactions": [], "next_cursor": NSNull()]) }
        _ = try await client(transport).transactions(ledger: ledger, cursor: "c1")
        let url = try #require(transport.requests.first?.url)
        #expect(url.path == "/api/v1/ledgers/\(ledger)/transactions")
        let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
        #expect(items.contains(URLQueryItem(name: "status", value: "confirmed")))
        #expect(items.contains(URLQueryItem(name: "cursor", value: "c1")))
    }

    @Test func historyFiltersUseTheWebQuery() async throws {
        let (ledger, category) = (UUID(), UUID())
        var filter = HistoryFilter()
        filter.dateFrom = "2026-10-01"
        filter.dateTo = "2026-10-31"
        filter.direction = .outflow
        filter.categoryIDs = [category]
        filter.nameContains = "  Corner\u{7}  "
        filter.kind = .refund
        let transport = StubTransport { _ in (200, ["transactions": [], "next_cursor": NSNull()]) }
        _ = try await client(transport).transactions(ledger: ledger, filter: filter, cursor: "c2")
        let url = try #require(transport.requests.first?.url)
        let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
        for (name, value) in [("date_from", "2026-10-01"), ("date_to", "2026-10-31"), ("direction", "outflow"),
                              ("category_id", category.uuidString.lowercased()), ("merchant_q", "Corner"),
                              ("kind", "refund"), ("status", "confirmed"), ("cursor", "c2")] {
            #expect(items.contains(URLQueryItem(name: name, value: value)))
        }
        #expect(filter.rangeError == nil)
        filter.dateTo = "2026-09-30"
        #expect(filter.rangeError == "End date must be on or after start date.")
        #expect(HistoryFilter().isEmpty)
        var blank = HistoryFilter()
        blank.nameContains = "   "
        #expect(blank.isEmpty && blank.queryItems.isEmpty)
    }

    @Test func glanceReadsTheLedgerReportAndLinksToFilteredHistory() async throws {
        let (ledger, category) = (UUID(), UUID())
        let transport = StubTransport { _ in
            (200, ["today": "2026-11-30", "week_from": "2026-11-30", "week_to": "2026-12-06",
                   "month": "2026-11", "month_from": "2026-11-01", "month_to": "2026-11-30",
                   "previous_month": "2026-10",
                   "currencies": [["currency": "USD",
                                   "today": ["outflows": "0.0001", "top_categories": []],
                                   "week": ["outflows": "2.5001", "top_categories": []],
                                   "month": ["outflows": "10.1235", "inflows": "5.0000", "net": "-5.1235",
                                             "previous_outflows": "20.0000", "change": "-9.8765",
                                             "top_categories": [["category_id": category.uuidString.lowercased(),
                                                                 "name": "Unclassified", "is_unclassified": true,
                                                                 "outflows": "10.1234"]]]]]])
        }
        let api = client(transport)
        let glance = try await api.glance(ledger: ledger)
        let request = try #require(transport.requests.first)
        #expect(request.url?.path == "/api/v1/ledgers/\(ledger)/reports/glance")
        #expect(request.url?.query == nil)
        let usd = try #require(glance.currencies.first)
        #expect((usd.week.outflows, usd.month.change) == ("2.5001", "-9.8765"))
        #expect(usd.spending(.month).topCategories.first?.isUnclassified == true)
        #expect(usd.spending(.today).outflows == "0.0001")
        let filter = glance.history(for: category, in: .month)
        #expect(filter.categoryIDs == [category])
        #expect((filter.dateFrom, filter.dateTo) == ("2026-11-01", "2026-11-30"))
        let week = glance.history(for: category, in: .week)
        #expect((week.dateFrom, week.dateTo) == ("2026-11-30", "2026-12-06"))
        let today = glance.history(for: category, in: .today)
        #expect((today.dateFrom, today.dateTo) == ("2026-11-30", "2026-11-30"))
        #expect(api.fullReportURL.absoluteString == "https://greenapple.example.ts.net/reports?view=cash-flow")
    }

    @Test func receiptProgressFollowsTheWebStages() async throws {
        let (ledger, id, proposal) = (UUID(), UUID(), UUID())
        let transport = StubTransport { _ in
            (200, ["id": id.uuidString, "title": "Corner Market", "created_at": "2026-11-29T10:00:00Z",
                   "status": "review_required", "pending_proposal_id": proposal.uuidString,
                   "files": [], "next_file_order": NSNull()])
        }
        let progress = try await client(transport).receipt(id, ledger: ledger)
        #expect(transport.requests[0].url?.path == "/api/v1/ledgers/\(ledger)/evidence/bundles/\(id)")
        #expect(progress.title == "Corner Market")
        #expect(progress.stage == 3)
        #expect(progress.inProgress == false)

        func status(_ raw: String, proposal: UUID? = nil) throws -> ReceiptProgress {
            let body: [String: Any] = ["id": id.uuidString, "title": NSNull(), "status": raw,
                                       "pending_proposal_id": proposal?.uuidString ?? NSNull()]
            return try Wire.decoder.decode(ReceiptProgress.self, from: JSONSerialization.data(withJSONObject: body))
        }
        #expect(try status("extracting").stage == 1)
        #expect(try status("interpreting").stage == 2)
        #expect(try status("uploaded").inProgress)
        #expect(try status("review_required").stage == nil)
        #expect(try status("saved").inProgress == false)
        #expect(try status("something_new").status == .unknown)
    }

    @Test func transactionDetailKeepsTheAPIsMoneyAndUnknownItemAmounts() async throws {
        let (ledger, id, category) = (UUID(), UUID(), UUID())
        let transport = StubTransport { _ in
            (200, ["id": id.uuidString, "direction": "inflow", "transaction_kind": "refund", "amount": "19.9900",
                   "currency": "USD", "occurred_on": "2026-11-28", "occurred_at": NSNull(),
                   "merchant_display_name": "Hardware Depot", "source_name": "Hardware Depot",
                   "payment_method_id": NSNull(), "status": "confirmed", "notes": "Returned the drill",
                   "created_at": "2026-11-28T10:00:00Z", "updated_at": "2026-11-28T10:00:00Z",
                   "allocations": [["category_id": category.uuidString, "amount": "19.9900"]],
                   "items": [["id": UUID().uuidString, "item_order": 0, "raw_description": "DRILL 18V",
                              "display_name": "Cordless drill", "quantity": NSNull(), "unit_price": NSNull(),
                              "total_amount": NSNull(), "category_id": NSNull(), "user_confirmed": false]]])
        }
        let detail = try await client(transport).transaction(id, ledger: ledger)
        #expect(transport.requests[0].url?.path == "/api/v1/ledgers/\(ledger)/transactions/\(id)")
        #expect(detail.amount == "19.9900")
        #expect(detail.allocations == [.init(categoryId: category, amount: "19.9900")])
        #expect(detail.items.first?.name == "Cordless drill")
        #expect(detail.items.first?.totalAmount == nil)
        #expect(detail.isInflow)
        #expect(detail.counterparty == "Hardware Depot")
        #expect(detail.otherParty?.label == "Merchant")
    }

    @Test func receiptPhotosAreListedThenDownloadedOnlyWhenAsked() async throws {
        let (ledger, transaction, bundle, file) = (UUID(), UUID(), UUID(), UUID())
        let jpeg = Data([0xFF, 0xD8, 0xFF, 0xE0])
        let transport = StubTransport { request in
            switch request.url!.path {
            case "/api/v1/ledgers/\(ledger)/transactions/\(transaction)/evidence":
                return (200, ["items": [["id": bundle.uuidString, "title": NSNull(), "status": "saved",
                                         "created_at": "2026-11-28T10:00:00Z", "pending_proposal_id": NSNull(),
                                         "file_count": 2, "first_file": NSNull()]],
                              "next_cursor": NSNull()])
            case "/api/v1/ledgers/\(ledger)/evidence/bundles/\(bundle)":
                return (200, ["id": bundle.uuidString, "title": NSNull(), "status": "saved",
                              "created_at": "2026-11-28T10:00:00Z", "pending_proposal_id": NSNull(),
                              "next_file_order": NSNull(), "files": [
                                ["id": file.uuidString, "file_order": 0, "media_type": "image/jpeg", "state": "processed"],
                                ["id": UUID().uuidString, "file_order": 1, "media_type": "application/pdf",
                                 "state": "document"],
                              ]])
            case "/api/v1/ledgers/\(ledger)/evidence/files/\(file)/download":
                return (200, jpeg)
            default:
                return (404, ["error": ["code": "not_found"]])
            }
        }
        let api = client(transport)
        let receipts = try await api.receipts(for: transaction, ledger: ledger)
        #expect(receipts.map(\.fileCount) == [2])
        let query = URLComponents(url: transport.requests[0].url!, resolvingAgainstBaseURL: false)?.queryItems
        #expect(query == [URLQueryItem(name: "limit", value: "20")])
        let files = try await api.receiptFiles(bundle, ledger: ledger)
        #expect(files.map(\.hasPhoto) == [true, false])
        #expect(transport.requests.count == 2)
        #expect(try await api.photo(file, ledger: ledger, full: true) == jpeg)
        let download = transport.requests[2]
        #expect(download.url?.query == "variant=archival")
        #expect(download.value(forHTTPHeaderField: "Accept") == "image/*")
        #expect(download.value(forHTTPHeaderField: "Authorization")?.hasPrefix("Bearer ") == true)
        _ = try await api.photo(file, ledger: ledger)
        #expect(transport.requests[3].url?.query == "variant=thumbnail")
    }

    @Test func anotherLedgersPaymentIsNotFound() async {
        let transport = StubTransport { _ in (404, ["error": ["code": "not_found", "message": "x", "details": [:]]]) }
        await #expect(throws: APIError.http(status: 404, code: "not_found")) {
            try await client(transport).transaction(UUID(), ledger: UUID())
        }
    }

    @Test func aRejectedTokenIsRefreshedOnceThenRetried() async throws {
        let transport = StubTransport { request in
            if request.url!.path.hasPrefix("/auth/v1/token") { return (200, tokenBody(access: "new.token.x")) }
            if request.value(forHTTPHeaderField: "Authorization") == "Bearer new.token.x" {
                return (200, ["categories": []])
            }
            return (401, ["error": ["code": "invalid_token", "message": "x", "details": [:]]])
        }
        #expect(try await client(transport).categories(ledger: UUID()).isEmpty)
        #expect(transport.requests.count == 3)
    }

    @Test func mfaRequiredIsReportedNotRetried() async {
        let transport = StubTransport { _ in (401, ["error": ["code": "mfa_required", "message": "x", "details": [:]]]) }
        let api = client(transport)
        await #expect(throws: APIError.http(status: 401, code: "mfa_required")) { try await api.me() }
        #expect(transport.requests.count == 1)
    }

    @Test func receiptPagesUploadAsOneMultipartBundle() throws {
        let form = Multipart.receipt(pages: [Data([0xFF, 0xD8, 0xFF, 0x01]), Data([0xFF, 0xD8, 0xFF, 0x02])])
        let boundary = try #require(form.contentType.split(separator: "=").last.map(String.init))
        #expect(boundary.wholeMatch(of: /[0-9A-Za-z'()+_,.\/:=?-]{1,70}/) != nil)
        let text = String(decoding: form.body, as: UTF8.self)
        #expect(text.contains("name=\"source_type\"\r\n\r\nreceipt_photo\r\n"))
        #expect(text.components(separatedBy: "name=\"files\"").count == 3)
        #expect(text.hasSuffix("--\(boundary)--\r\n"))
    }
}
