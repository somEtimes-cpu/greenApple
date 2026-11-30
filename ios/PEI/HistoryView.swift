import PEICore
import SwiftUI

/// The web's History: one card per day (Today, Yesterday, then "Sat, Nov 28"), dashed
/// rows with a merchant mark, a kind tag for anything but a purchase, and money in on
/// the inflow color with a plus sign.
struct HistoryView: View {
    let api: APIClient
    let ledger: Ledger
    @State private var transactions: [TransactionSummary] = []
    @State private var nextCursor: String?
    @State private var loaded = false
    @State private var error: String?

    private var days: [(day: String, rows: [TransactionSummary])] {
        var order: [String] = []
        var groups: [String: [TransactionSummary]] = [:]
        for row in transactions {
            if groups[row.occurredOn] == nil { order.append(row.occurredOn) }
            groups[row.occurredOn, default: []].append(row)
        }
        return order.map { ($0, groups[$0]!) }
    }

    var body: some View {
        NavigationStack {
            Page(title: "History") {
                if let error { Notice(kind: .danger, text: error) }
                if !loaded && error == nil {
                    ProgressView().tint(Palette.inkMuted).frame(maxWidth: .infinity).padding(.top, 40)
                } else if loaded && transactions.isEmpty && error == nil {
                    EmptyState(title: "No payments yet", message: "Add a payment or a receipt to get started.")
                }
                ForEach(days, id: \.day) { group in
                    VStack(alignment: .leading, spacing: 8) {
                        Text(DayLabel.text(for: group.day, timeZone: ledger.timezone))
                            .font(Typography.label).foregroundStyle(Palette.inkMuted)
                            .accessibilityAddTraits(.isHeader)
                        Card(padding: 0) {
                            VStack(spacing: 0) {
                                ForEach(Array(group.rows.enumerated()), id: \.element.id) { index, row in
                                    if index > 0 { DashedDivider() }
                                    TransactionRow(transaction: row)
                                        .task { if row.id == transactions.last?.id { await loadMore() } }
                                }
                            }
                        }
                    }
                }
            }
            .refreshable { await reload() }
            .task { if !loaded { await reload() } }
        }
    }

    private func reload() async {
        do {
            let page = try await api.transactions(ledger: ledger.id)
            (transactions, nextCursor, error) = (page.transactions, page.nextCursor, nil)
        } catch {
            self.error = Self.failure(error)
        }
        loaded = true
    }

    private func loadMore() async {
        guard let cursor = nextCursor else { return }
        nextCursor = nil
        do {
            let page = try await api.transactions(ledger: ledger.id, cursor: cursor)
            transactions += page.transactions.filter { new in !transactions.contains { $0.id == new.id } }
            nextCursor = page.nextCursor
        } catch {
            nextCursor = cursor
            self.error = Self.failure(error)
        }
    }

    private static func failure(_ error: Error) -> String {
        error as? PEIError == .network ? AppModel.message(for: error) : "Couldn’t load history. Pull down to try again."
    }
}

enum DayLabel {
    static func text(for day: String, timeZone identifier: String, now: Date = Date()) -> String {
        let zone = TimeZone(identifier: identifier) ?? .gmt
        if day == BusinessDate.string(for: now, timeZone: identifier) { return "Today" }
        if day == BusinessDate.string(for: now.addingTimeInterval(-86_400), timeZone: identifier) {
            return "Yesterday"
        }
        let parser = DateFormatter()
        parser.calendar = Calendar(identifier: .gregorian)
        parser.locale = Locale(identifier: "en_US_POSIX")
        parser.timeZone = zone
        parser.dateFormat = "yyyy-MM-dd"
        guard let date = parser.date(from: day) else { return day }
        return date.formatted(.dateTime.weekday(.abbreviated).month(.abbreviated).day().locale(Locale(identifier: "en_US")))
    }
}

struct TransactionRow: View {
    let transaction: TransactionSummary
    @Environment(\.dynamicTypeSize) private var typeSize
    @ScaledMetric(relativeTo: .footnote) private var mark = 32.0

    /// Merchant for money out, source for money in, else the kind: the web's counterparty.
    private var counterparty: String {
        (transaction.direction == .outflow ? transaction.merchantDisplayName : transaction.sourceName)
            ?? transaction.transactionKind.label
    }

    private var inflow: Bool {
        transaction.direction == .inflow && transaction.transactionKind != .transfer
    }

    private var amount: String {
        let shown = Money.display(transaction.amount, currency: transaction.currency)
        return inflow ? "+" + shown : shown
    }

    var body: some View {
        // At accessibility text sizes the amount drops below the name so neither is cut.
        let stacked = typeSize.isAccessibilitySize
        let layout = stacked
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 6))
            : AnyLayout(HStackLayout(spacing: 12))
        layout {
            HStack(spacing: 12) {
                Text(counterparty.prefix(1).uppercased())
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(Palette.walnut)
                    .frame(width: mark, height: mark)
                    .background(Palette.sunken, in: .circle)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 4) {
                    Text(counterparty).font(Typography.body).foregroundStyle(Palette.ink)
                        .lineLimit(stacked ? nil : 1)
                    if transaction.transactionKind != .purchase {
                        Tag(text: transaction.transactionKind.label)
                    }
                }
            }
            if !stacked { Spacer(minLength: 8) }
            // Money is never truncated or shrunk.
            Text(amount)
                .font(Typography.amount)
                .foregroundStyle(inflow ? Palette.inflow : Palette.ink)
                .fixedSize()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
        .frame(minHeight: 58)
        .accessibilityElement(children: .combine)
    }
}
