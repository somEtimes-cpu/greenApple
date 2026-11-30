import Foundation

/// The app's calls to the backend. Every ledger-scoped call names the ledger; the
/// backend checks membership on each request, so the app never decides access.
public struct APIClient: Sendable {
    private let origin: URL
    private let transport: HTTPTransport
    private let sessions: SessionManager

    public init(origin: URL, transport: HTTPTransport, sessions: SessionManager) {
        self.origin = origin
        self.transport = transport
        self.sessions = sessions
    }

    public func me() async throws -> Me {
        try await send(.get, "api/v1/me", as: Me.self)
    }

    /// Confirmed payments only, newest first; voided ones stay out of history.
    public func transactions(
        ledger: UUID, filter: HistoryFilter = HistoryFilter(), cursor: String? = nil
    ) async throws -> TransactionPage {
        var query = [URLQueryItem(name: "status", value: "confirmed"), URLQueryItem(name: "limit", value: "50")]
        query += filter.queryItems
        if let cursor { query.append(URLQueryItem(name: "cursor", value: cursor)) }
        return try await send(.get, "api/v1/ledgers/\(ledger)/transactions", query: query, as: TransactionPage.self)
    }

    public func categories(ledger: UUID) async throws -> [Category] {
        try await send(.get, "api/v1/ledgers/\(ledger)/categories", as: CategoryList.self).categories
    }

    public func create(_ transaction: NewTransaction, ledger: UUID) async throws -> TransactionSummary {
        let body = try Wire.encoder.encode(transaction)
        return try await send(
            .post, "api/v1/ledgers/\(ledger)/transactions",
            body: (body, "application/json"), as: TransactionSummary.self
        )
    }

    /// Uploads scanned pages as one receipt; the backend extracts and files it.
    public func uploadReceipt(pages: [Data], ledger: UUID) async throws -> UploadedBundle {
        let form = Multipart.receipt(pages: pages)
        return try await send(
            .post, "api/v1/ledgers/\(ledger)/evidence/bundles",
            body: (form.body, form.contentType), as: UploadedBundle.self
        )
    }

    /// The receipt's current status, for following it while it is read.
    public func receipt(_ id: UUID, ledger: UUID) async throws -> ReceiptProgress {
        try await send(.get, "api/v1/ledgers/\(ledger)/evidence/bundles/\(id)", as: ReceiptProgress.self)
    }

    enum Method: String { case get = "GET", post = "POST" }

    private func send<T: Decodable>(
        _ method: Method, _ path: String, query: [URLQueryItem] = [],
        body: (Data, String)? = nil, as type: T.Type
    ) async throws -> T {
        var components = URLComponents(url: origin.appending(path: path), resolvingAgainstBaseURL: false)!
        components.queryItems = query.isEmpty ? nil : query
        var request = URLRequest(url: components.url!)
        request.httpMethod = method.rawValue
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let (data, contentType) = body {
            request.httpBody = data
            request.setValue(contentType, forHTTPHeaderField: "Content-Type")
        }
        request.setValue("Bearer \(try await sessions.accessToken())", forHTTPHeaderField: "Authorization")
        do {
            return try await Wire.exchange(request, with: transport, as: T.self)
        } catch PEIError.http(401, let code) where code == "invalid_token" || code == "authentication_required" {
            // The token was rejected before it expired (revoked, clock skew): refresh once.
            let fresh = try await sessions.refreshed()
            request.setValue("Bearer \(fresh.accessToken)", forHTTPHeaderField: "Authorization")
            return try await Wire.exchange(request, with: transport, as: T.self)
        }
    }
}

enum Multipart {
    static func receipt(pages: [Data]) -> (body: Data, contentType: String) {
        let boundary = "pei-\(UUID().uuidString)"
        var body = Data()
        func line(_ text: String) { body.append(Data((text + "\r\n").utf8)) }
        line("--\(boundary)")
        line("Content-Disposition: form-data; name=\"source_type\"")
        line("")
        line("receipt_photo")
        for (index, page) in pages.enumerated() {
            line("--\(boundary)")
            line("Content-Disposition: form-data; name=\"files\"; filename=\"page-\(index + 1).jpg\"")
            line("Content-Type: image/jpeg")
            line("")
            body.append(page)
            line("")
        }
        line("--\(boundary)--")
        return (body, "multipart/form-data; boundary=\(boundary)")
    }
}
