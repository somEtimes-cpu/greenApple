import PEICore
import SwiftUI

struct AddPaymentView: View {
    let api: APIClient
    let ledger: Ledger
    @State private var kind: QuickAddKind = .purchase
    @State private var amount = ""
    @State private var merchant = ""
    @State private var day = Date()
    @State private var categoryID: UUID?
    @State private var notes = ""
    @State private var categories: [PEICore.Category] = []
    @State private var status: String?
    @State private var error: String?
    @State private var working = false

    private var normalized: String? { Money.normalize(amount) }
    private var choices: [PEICore.Category] {
        categories.filter { $0.isActive && $0.applies(to: kind.direction) }
    }

    var body: some View {
        NavigationStack {
            Form {
                if !ledger.canEdit {
                    Text("You can view this ledger but not add to it.").foregroundStyle(.secondary)
                }
                Picker("Type", selection: $kind) {
                    ForEach(QuickAddKind.allCases) { Text($0.label).tag($0) }
                }
                .pickerStyle(.segmented)
                Section {
                    TextField("Amount (\(ledger.baseCurrency))", text: $amount)
                        .keyboardType(.decimalPad)
                    TextField(kind == .purchase ? "Merchant" : "From", text: $merchant)
                    DatePicker("Date", selection: $day, in: ...Date(), displayedComponents: .date)
                    Picker("Category", selection: $categoryID) {
                        Text("Unclassified").tag(UUID?.none)
                        ForEach(choices) { Text($0.name).tag(Optional($0.id)) }
                    }
                    TextField("Notes", text: $notes, axis: .vertical)
                } footer: {
                    if !amount.isEmpty && normalized == nil {
                        Text("Enter an amount above zero with up to four decimals.").foregroundStyle(.red)
                    }
                }
                Section {
                    Button(action: save) {
                        if working { ProgressView() } else { Text("Save payment") }
                    }
                    .disabled(working || normalized == nil || !ledger.canEdit)
                } footer: {
                    if let error { Text(error).foregroundStyle(.red) }
                    if let status { Text(status) }
                }
            }
            .onChange(of: kind) { _, _ in
                if let id = categoryID, !choices.contains(where: { $0.id == id }) { categoryID = nil }
            }
            .task { await loadCategories() }
            .navigationTitle("Add payment")
        }
    }

    private func loadCategories() async {
        guard categories.isEmpty else { return }
        categories = (try? await api.categories(ledger: ledger.id)) ?? []
    }

    private func save() {
        guard let value = normalized else { return }
        working = true
        (error, status) = (nil, nil)
        let body = NewTransaction(
            kind: kind,
            amount: value,
            currency: ledger.baseCurrency,
            occurredOn: BusinessDate.string(for: day, timeZone: ledger.timezone),
            merchant: merchant,
            notes: notes,
            category: categoryID
        )
        Task {
            do {
                _ = try await api.create(body, ledger: ledger.id)
                status = "Saved \(Money.display(value, currency: ledger.baseCurrency))."
                (amount, merchant, notes, categoryID, day) = ("", "", "", nil, Date())
            } catch {
                self.error = AppModel.message(for: error)
            }
            working = false
        }
    }
}
