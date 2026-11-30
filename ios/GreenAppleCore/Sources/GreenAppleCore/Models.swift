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

/// One payment in full, as the web's detail reads it. Amounts stay the API's strings:
/// the app shows them and never adds them up.
public struct TransactionDetail: Decodable, Sendable, Equatable, Identifiable {
    public let id: UUID
    public let direction: Direction
    public let transactionKind: TransactionKind
    public let amount: String
    public let currency: String
    public let occurredOn: String
    public let merchantDisplayName: String?
    public let sourceName: String?
    public let notes: String?
    public let status: TransactionSummary.Status
    public let allocations: [Allocation]
    public let items: [Item]

    public struct Allocation: Decodable, Sendable, Equatable {
        public let categoryId: UUID
        public let amount: String
    }

    /// A line read from the receipt. Any of its numbers may be unknown.
    public struct Item: Decodable, Sendable, Equatable, Identifiable {
        public let id: UUID
        public let itemOrder: Int
        public let rawDescription: String
        public let displayName: String?
        public let quantity: String?
        public let totalAmount: String?

        public var name: String { displayName ?? rawDescription }
    }

    /// Money in, except a transfer, which is neither income nor spending.
    public var isInflow: Bool { direction == .inflow && transactionKind != .transfer }

    /// Merchant for money out, source for money in: the web's counterparty.
    public var counterparty: String? { direction == .outflow ? merchantDisplayName : sourceName }

    /// The other party, when there is one: the source of money out, the merchant of money in.
    public var otherParty: (label: String, name: String)? {
        if direction == .outflow { return sourceName.map { ("Source", $0) } }
        return merchantDisplayName.map { ("Merchant", $0) }
    }
}

/// A receipt attached to a payment, without its bytes.
public struct AttachedReceipt: Decodable, Sendable, Equatable, Identifiable {
    public let id: UUID
    public let title: String?
    public let fileCount: Int
}

struct AttachedReceiptPage: Decodable { let items: [AttachedReceipt] }

/// One page of a receipt. Only processed images have a photo to show; a PDF doesn't.
public struct ReceiptFile: Decodable, Sendable, Equatable, Identifiable {
    public let id: UUID
    public let fileOrder: Int
    public let mediaType: String
    public let state: String

    public var hasPhoto: Bool { state == "processed" && mediaType.hasPrefix("image/") }
}

struct ReceiptFiles: Decodable { let files: [ReceiptFile] }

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

/// The phone Reports page, as the web shows it. The backend computes every total and
/// every period in the ledger's timezone (weeks run Monday to Sunday); the app only
/// formats them. The ledger's own currency comes first.
public struct Glance: Decodable, Sendable, Equatable {
    public let today: String
    public let weekFrom: String
    public let weekTo: String
    public let month: String
    public let monthFrom: String
    public let monthTo: String
    public let previousMonth: String
    public let currencies: [Currency]

    /// The periods Reports switches between; the backend sends each one's totals.
    public enum Period: String, CaseIterable, Sendable, Identifiable {
        case today, week, month
        public var id: Self { self }
    }

    public struct Currency: Decodable, Sendable, Equatable {
        public let currency: String
        public let today: Spending
        public let week: Spending
        public let month: Month

        public func spending(_ period: Period) -> Spending {
            switch period {
            case .today: today
            case .week: week
            case .month: Spending(outflows: month.outflows, topCategories: month.topCategories)
            }
        }
    }

    /// Money out in one period and where it went, largest first.
    public struct Spending: Decodable, Sendable, Equatable {
        public let outflows: String
        public let topCategories: [TopCategory]
    }

    public struct Month: Decodable, Sendable, Equatable {
        public let outflows: String
        public let topCategories: [TopCategory]
        public let inflows: String
        public let net: String
        public let previousOutflows: String
        /// This month's money out minus all of last month's; negative is less.
        public let change: String
    }

    public struct TopCategory: Decodable, Sendable, Equatable, Identifiable {
        public let categoryId: UUID
        public let name: String
        public let isUnclassified: Bool
        public let outflows: String

        public var id: UUID { categoryId }
    }

    /// The backend's dates for a period, so the app never works them out.
    public func dates(_ period: Period) -> (from: String, to: String) {
        switch period {
        case .today: (today, today)
        case .week: (weekFrom, weekTo)
        case .month: (monthFrom, monthTo)
        }
    }

    /// History showing one category's payments in a period.
    public func history(for category: UUID, in period: Period) -> HistoryFilter {
        var filter = HistoryFilter()
        filter.categoryIDs = [category]
        (filter.dateFrom, filter.dateTo) = dates(period)
        return filter
    }
}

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
