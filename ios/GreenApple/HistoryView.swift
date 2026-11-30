import GreenAppleCore
import SwiftUI

/// The web's History at phone width: a mono legend per day (Today, Yesterday, then
/// "Sat, Nov 28") over a white card of its payments, one per row. Money in is deep green
/// with a plus sign and a "Refund" or "Income" label. Tapping a row opens `ReceiptSheet`.
struct HistoryView: View {
    let api: APIClient
    let ledger: Ledger
    /// Set by Reports to open History on a filter; taken and cleared here.
    @Binding var requested: HistoryFilter?
    @State private var transactions: [TransactionSummary] = []
    @State private var nextCursor: String?
    @State private var loaded = false
    @State private var error: String?
    @State private var filter = HistoryFilter()
    @State private var shownFilter: HistoryFilter?
    @State private var filtering = false
    @State private var categories: [GreenAppleCore.Category] = []
    @State private var opened: TransactionSummary?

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
            TabPage(title: "History") {
                GlassIconButton(
                    label: filter.isEmpty ? "Filter" : "Filter, \(filter.count) applied",
                    systemImage: "slider.horizontal.3"
                ) { filtering = true }
                .overlay(alignment: .topTrailing) {
                    if !filter.isEmpty {
                        Text("\(filter.count)")
                            .font(.caption2.weight(.semibold)).monospacedDigit()
                            .foregroundStyle(Palette.onLeaf)
                            .frame(minWidth: 18, minHeight: 18)
                            .background(Palette.leaf, in: .capsule)
                            .accessibilityHidden(true)
                    }
                }
            } content: {
                if !filter.isEmpty { AppliedFilters(filter: $filter, categories: categories) }
                if let error { Notice(kind: .danger, text: error) }
                if !loaded && error == nil {
                    ProgressView().tint(Palette.inkMuted).frame(maxWidth: .infinity).padding(.top, 40)
                } else if loaded && transactions.isEmpty && error == nil {
                    if filter.isEmpty {
                        EmptyState(title: "No payments yet", message: "Add a payment or a receipt to get started.")
                    } else {
                        EmptyState(title: "Nothing matches these filters.", message: "Change or clear them to see more.")
                        Button("Clear filters") { filter = HistoryFilter() }
                            .buttonStyle(.pill(.secondary, fullWidth: true))
                    }
                }
                ForEach(days, id: \.day) { group in
                    RowGroup(title: DayLabel.text(for: group.day, timeZone: ledger.timezone)) {
                        ForEach(group.rows) { row in
                            Button { opened = row } label: { PaymentRow(transaction: row) }
                                .buttonStyle(.plain)
                                .accessibilityHint("Opens the receipt.")
                                .task { if row.id == transactions.last?.id { await loadMore() } }
                        }
                    }
                }
            }
            .sheet(isPresented: $filtering) {
                HistoryFilterSheet(filter: $filter, categories: categories)
            }
            .sheet(item: $opened) { row in
                ReceiptSheet(api: api, ledger: ledger, summary: row, categories: categories)
            }
            .onChange(of: requested, initial: true) {
                if let requested { (filter, self.requested) = (requested, nil) }
            }
            .refreshable { await reload() }
            // Loads once per filter, not on every return to the tab.
            .task(id: filter) { if shownFilter != filter { await reload() } }
            .task { if categories.isEmpty { categories = (try? await api.categories(ledger: ledger.id)) ?? [] } }
        }
    }

    private func reload() async {
        let asked = filter
        do {
            let page = try await api.transactions(ledger: ledger.id, filter: asked)
            guard asked == filter else { return }  // A newer filter's load owns the list.
            (transactions, nextCursor, error, shownFilter) = (page.transactions, page.nextCursor, nil, asked)
        } catch {
            self.error = Self.failure(error)
        }
        loaded = true
    }

    private func loadMore() async {
        guard let cursor = nextCursor else { return }
        nextCursor = nil
        do {
            let page = try await api.transactions(ledger: ledger.id, filter: filter, cursor: cursor)
            transactions += page.transactions.filter { new in !transactions.contains { $0.id == new.id } }
            nextCursor = page.nextCursor
        } catch {
            nextCursor = cursor
            self.error = Self.failure(error)
        }
    }

    private static func failure(_ error: Error) -> String {
        error as? APIError == .network ? AppModel.message(for: error) : "Couldn’t load history. Pull down to try again."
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

/// A payment row: the name with a "Refund" or "Income" label under it when it isn't a
/// purchase, and the amount, which is never truncated or shrunk.
struct PaymentRow: View {
    let transaction: TransactionSummary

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
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .center, spacing: 12) {
                name
                Spacer(minLength: 0)
                money
            }
            VStack(alignment: .leading, spacing: 4) { name; money }
        }
        .padding(.vertical, 12)
        .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
        .contentShape(.rect)
        .accessibilityElement(children: .combine)
    }

    private var name: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(counterparty).font(Typography.body).foregroundStyle(Palette.ink)
            if transaction.transactionKind != .purchase {
                Text(transaction.transactionKind.label)
                    .font(Typography.tag.weight(.semibold)).foregroundStyle(Palette.inflow)
            }
        }
    }

    private var money: some View {
        Text(amount)
            .font(Typography.amount)
            .foregroundStyle(inflow ? Palette.inflow : Palette.ink)
            .fixedSize()
    }
}
