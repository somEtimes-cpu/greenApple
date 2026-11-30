import PEICore
import SwiftUI

/// The web's History at phone width: a handwritten heading per day (Today, Yesterday,
/// then "Sat, Nov 28") over its payments as torn receipt slips, two to a row. Money in
/// gets the leaf slip and a plus sign. Tapping a slip unrolls it as a `ReceiptSheet`.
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
    @State private var categories: [PEICore.Category] = []
    @State private var opened: TransactionSummary?
    @Environment(\.dynamicTypeSize) private var typeSize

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
                    VStack(alignment: .leading, spacing: 8) {
                        Text(DayLabel.text(for: group.day, timeZone: ledger.timezone))
                            .font(Typography.dayHeading).foregroundStyle(Palette.inkMuted)
                            .accessibilityAddTraits(.isHeader)
                        // One slip per row at accessibility sizes, so names and money never squeeze.
                        LazyVGrid(columns: columns, alignment: .leading, spacing: 12) {
                            ForEach(Array(group.rows.enumerated()), id: \.element.id) { index, row in
                                Button { opened = row } label: {
                                    PaymentSlip(transaction: row, tilt: index.isMultiple(of: 2) ? -0.8 : 0.8)
                                }
                                .buttonStyle(.plain)
                                .accessibilityHint("Opens the receipt.")
                                .task { if row.id == transactions.last?.id { await loadMore() } }
                            }
                        }
                    }
                }
            }
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button(filter.isEmpty ? "Filter" : "Filter (\(filter.count))") { filtering = true }
                        .tint(Palette.ink)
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

    private var columns: [GridItem] {
        Array(repeating: GridItem(.flexible(), spacing: 12, alignment: .top),
              count: typeSize.isAccessibilitySize ? 1 : 2)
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

/// A payment as a receipt slip: name, a kind tag for anything but a purchase, then the
/// amount, which is never truncated or shrunk.
struct PaymentSlip: View {
    let transaction: TransactionSummary
    let tilt: Double
    @Environment(\.dynamicTypeSize) private var typeSize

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
        VStack(alignment: .leading, spacing: 4) {
            Text(counterparty)
                .font(Typography.body.weight(.semibold))
                .foregroundStyle(inflow ? Palette.leafInk : Palette.ink)
                .lineLimit(typeSize.isAccessibilitySize ? nil : 2)
            if transaction.transactionKind != .purchase {
                Tag(text: transaction.transactionKind.label)
            }
            Text(amount)
                .font(Typography.amount)
                .foregroundStyle(inflow ? Palette.inflow : Palette.ink)
                .fixedSize()
                .padding(.top, 2)
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .padding(.horizontal, 12)
        .padding(.top, 12)
        .padding(.bottom, 12 + TornEdge.depth)
        .background(inflow ? Palette.leafSoft : Palette.card, in: TornEdge())
        .overlay(TornEdge().stroke(inflow ? Palette.leafSoft : Palette.line))
        .rotationEffect(.degrees(typeSize.isAccessibilitySize ? 0 : tilt))
        .accessibilityElement(children: .combine)
    }
}
