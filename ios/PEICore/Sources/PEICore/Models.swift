import Foundation

// Wire types for the parts of the API the app uses. Keys arrive in snake_case and
// unknown fields are ignored, so additive API changes don't break the app.

public struct Me: Decodable, Sendable, Equatable {
    public let user: User
    public let ledgers: [Ledger]

    public struct User: Decodable, Sendable, Equatable {
        public let id: UUID
        public let email: String?
        public let displayName: String?
    }
}

public struct Ledger: Decodable, Sendable, Equatable, Identifiable, Hashable {
    public let id: UUID
    public let name: String
    public let role: Role
    public let baseCurrency: String
    public let timezone: String

    public enum Role: String, Decodable, Sendable {
        case owner, editor, viewer
    }

    public var canEdit: Bool { role != .viewer }
}

public enum Direction: String, Codable, Sendable { case inflow, outflow }

public enum TransactionKind: String, Codable, Sendable, CaseIterable {
    case purchase, income, refund, reimbursement, transfer, adjustment
}

public struct TransactionSummary: Decodable, Sendable, Equatable, Identifiable {
    public let id: UUID
    public let direction: Direction
    public let transactionKind: TransactionKind
    public let amount: String
    public let currency: String
    public let occurredOn: String
    public let merchantDisplayName: String?
    public let sourceName: String?
    public let status: Status

    public enum Status: String, Decodable, Sendable { case confirmed, voided }
}

/// The phone's History filters: the web's everyday fields, sent as the same query.
/// Dates are ledger business dates (yyyy-MM-dd); the server stays the authority.
public struct HistoryFilter: Equatable, Sendable {
    public var dateFrom: String?
    public var dateTo: String?
    public var direction: Direction?
    public var categoryIDs: [UUID] = []
    public var nameContains = ""
    public var kind: TransactionKind?

    public init() {}

    /// The name search as the server accepts it: trimmed, at most 255 characters, no
    /// control characters.
    public var name: String? {
        let cleaned = String(String.UnicodeScalarView(nameContains.unicodeScalars.filter {
            $0.properties.generalCategory != .control
        })).trimmingCharacters(in: .whitespacesAndNewlines)
        return cleaned.isEmpty ? nil : String(cleaned.prefix(255))
    }

    /// The web's rule: the end date can't come before the start date.
    public var rangeError: String? {
        guard let dateFrom, let dateTo, dateTo < dateFrom else { return nil }
        return "End date must be on or after start date."
    }

    public var isEmpty: Bool { queryItems.isEmpty }

    /// How many filters are applied, one per chip.
    public var count: Int {
        [dateFrom != nil, dateTo != nil, direction != nil, name != nil, kind != nil].filter { $0 }.count
            + categoryIDs.count
    }

    var queryItems: [URLQueryItem] {
        var items: [URLQueryItem] = []
        if let dateFrom { items.append(URLQueryItem(name: "date_from", value: dateFrom)) }
        if let dateTo { items.append(URLQueryItem(name: "date_to", value: dateTo)) }
        if let direction { items.append(URLQueryItem(name: "direction", value: direction.rawValue)) }
        items += categoryIDs.map { URLQueryItem(name: "category_id", value: $0.uuidString.lowercased()) }
        if let name { items.append(URLQueryItem(name: "merchant_q", value: name)) }
        if let kind { items.append(URLQueryItem(name: "kind", value: kind.rawValue)) }
        return items
    }
}

public struct TransactionPage: Decodable, Sendable, Equatable {
    public let transactions: [TransactionSummary]
    public let nextCursor: String?
}

public struct Category: Decodable, Sendable, Equatable, Identifiable, Hashable {
    public let id: UUID
    public let name: String
    public let directionScope: Scope
    public let isActive: Bool

    public enum Scope: String, Decodable, Sendable { case inflow, outflow, both }

    public func applies(to direction: Direction) -> Bool {
        directionScope == .both || directionScope.rawValue == direction.rawValue
    }
}

struct CategoryList: Decodable { let categories: [Category] }

public struct UploadedBundle: Decodable, Sendable, Equatable {
    public let id: UUID
}

/// Where a receipt is in reading and filing, as the web's receipt cards show it.
public struct ReceiptProgress: Decodable, Sendable, Equatable {
    public enum Status: String, Decodable, Sendable {
        case uploaded, queued, preprocessing, extracting, interpreting
        case reviewRequired = "review_required"
        case ready, saved, failed, unknown

        public init(from decoder: Decoder) throws {
            self = Status(rawValue: try decoder.singleValueContainer().decode(String.self)) ?? .unknown
        }
    }

    public let id: UUID
    public let title: String?
    public let status: Status
    public let pendingProposalId: UUID?

    public init(id: UUID, title: String?, status: Status, pendingProposalId: UUID?) {
        (self.id, self.title, self.status, self.pendingProposalId) = (id, title, status, pendingProposalId)
    }

    /// 1 reading, 2 sorting, 3 ready to check; nil when there is no stage to show.
    /// Matches the web's `receiptStage`.
    public var stage: Int? {
        switch status {
        case .queued, .preprocessing, .extracting: 1
        case .interpreting: 2
        case .reviewRequired: pendingProposalId == nil ? nil : 3
        default: nil
        }
    }

    /// Still being uploaded or read; worth checking again.
    public var inProgress: Bool {
        [.uploaded, .queued, .preprocessing, .extracting, .interpreting].contains(status)
    }
}

/// A new payment. With no category it is saved as Unclassified; with one, the whole
/// amount goes to it, so the allocation always equals the amount exactly.
public struct NewTransaction: Encodable, Sendable, Equatable {
    public let direction: Direction
    public let transactionKind: TransactionKind
    public let amount: String
    public let currency: String
    public let occurredOn: String
    public let merchantDisplayName: String?
    public let notes: String?
    public let allocations: [Allocation]

    public struct Allocation: Encodable, Sendable, Equatable {
        public let categoryId: UUID
        public let amount: String
    }

    public init(
        kind: QuickAddKind,
        amount: String,
        currency: String,
        occurredOn: String,
        merchant: String?,
        notes: String?,
        category: UUID?
    ) {
        self.direction = kind.direction
        self.transactionKind = kind.transactionKind
        self.amount = amount
        self.currency = currency
        self.occurredOn = occurredOn
        self.merchantDisplayName = merchant.flatMap(Self.trimmed)
        self.notes = notes.flatMap(Self.trimmed)
        self.allocations = category.map { [Allocation(categoryId: $0, amount: amount)] } ?? []
    }

    private static func trimmed(_ text: String) -> String? {
        let value = text.trimmingCharacters(in: .whitespacesAndNewlines)
        return value.isEmpty ? nil : value
    }
}

/// The kinds a quick add offers. Each has exactly one valid direction; transfers and
/// adjustments can go either way, so they stay in the web app.
public enum QuickAddKind: String, CaseIterable, Sendable, Identifiable {
    case purchase, income, refund, reimbursement

    public var id: Self { self }
    public var transactionKind: TransactionKind { TransactionKind(rawValue: rawValue)! }
    public var direction: Direction { self == .purchase ? .outflow : .inflow }
}
