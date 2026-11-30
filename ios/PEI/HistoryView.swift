import PEICore
import SwiftUI

struct HistoryView: View {
    let api: APIClient
    let ledger: Ledger
    @State private var transactions: [TransactionSummary] = []
    @State private var nextCursor: String?
    @State private var loaded = false
    @State private var error: String?

    var body: some View {
        NavigationStack {
            List {
                if let error {
                    Text(error).foregroundStyle(.red)
                }
                ForEach(transactions) { transaction in
                    TransactionRow(transaction: transaction)
                        .task { if transaction.id == transactions.last?.id { await loadMore() } }
                }
            }
            .overlay {
                if !loaded && error == nil {
                    ProgressView()
                } else if loaded && transactions.isEmpty && error == nil {
                    ContentUnavailableView(
                        "No payments yet", systemImage: "tray",
                        description: Text("Add one or scan a receipt to get started.")
                    )
                }
            }
            .refreshable { await reload() }
            .task { if !loaded { await reload() } }
            .navigationTitle("History")
        }
    }

    private func reload() async {
        do {
            let page = try await api.transactions(ledger: ledger.id)
            (transactions, nextCursor, error) = (page.transactions, page.nextCursor, nil)
        } catch {
            self.error = AppModel.message(for: error)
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
            self.error = AppModel.message(for: error)
        }
    }
}

struct TransactionRow: View {
    let transaction: TransactionSummary

    private var title: String {
        transaction.merchantDisplayName ?? transaction.sourceName ?? transaction.transactionKind.label
    }

    private var amount: String {
        let shown = Money.display(transaction.amount, currency: transaction.currency)
        return transaction.direction == .inflow ? "+" + shown : shown
    }

    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).lineLimit(1)
                Text("\(transaction.occurredOn) · \(transaction.transactionKind.label)")
                    .font(.footnote).foregroundStyle(.secondary)
            }
            Spacer()
            Text(amount)
                .monospacedDigit()
                .foregroundStyle(transaction.direction == .inflow ? .green : .primary)
        }
        .accessibilityElement(children: .combine)
    }
}
