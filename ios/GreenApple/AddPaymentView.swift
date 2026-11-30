import GreenAppleCore
import SwiftUI

struct AddPaymentView: View {
    let api: APIClient
    let ledger: Ledger
    @State private var kind: QuickAddKind = .purchase
    @State private var amount = ""
    @State private var merchant = ""
    @State private var day = Date()
    @State private var category = CategoryChoice.unclassified
    @State private var notes = ""
    @State private var categories: [GreenAppleCore.Category] = []
    @State private var status: String?
    @State private var error: String?
    @State private var working = false
    @Environment(\.dismiss) private var dismiss

    private var normalized: String? { Money.normalize(amount) }

    private var choices: [CategoryChoice] {
        [.unclassified] + categories
            .filter { $0.isActive && $0.applies(to: kind.direction) }
            .map(CategoryChoice.category)
    }

    var body: some View {
        NavigationStack {
            Page(title: "Add payment") {
                if !ledger.canEdit {
                    Notice(kind: .info, text: "You can view this ledger but not add to it.")
                }
                Card {
                    // A dropdown, as on the web form.
                    ChoiceField(label: "Type", options: QuickAddKind.allCases, selection: $kind) { $0.label }
                    Field(
                        label: "Amount (\(ledger.baseCurrency))",
                        error: !amount.isEmpty && normalized == nil
                            ? "Enter an amount above zero with up to four decimals." : nil
                    ) {
                        TextField("", text: $amount)
                            .keyboardType(.decimalPad)
                            .font(.largeTitle.monospacedDigit())
                            .multilineTextAlignment(.trailing)
                    }
                    Field(label: kind == .purchase ? "Merchant" : "From") {
                        TextField("", text: $merchant)
                    }
                    Field(label: "Date") {
                        DatePicker("", selection: $day, in: ...Date(), displayedComponents: .date)
                            .labelsHidden()
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    ChoiceField(label: "Category", options: choices, selection: $category) { $0.title }
                    Field(label: "Notes") {
                        TextField("", text: $notes, axis: .vertical).lineLimit(2...5)
                    }
                }
            }
            // Save stays above the tab bar and in thumb reach, with its result just above it.
            .safeAreaInset(edge: .bottom) {
                VStack(spacing: 12) {
                    if let status { Notice(kind: .info, text: status) }
                    if let error { Notice(kind: .danger, text: error) }
                    Button(working ? "Saving…" : "Save payment", action: save)
                        .buttonStyle(.pill(.primary, fullWidth: true))
                        .disabled(working || normalized == nil || !ledger.canEdit)
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 12)
                .frame(maxWidth: 640)
                .frame(maxWidth: .infinity)
                .background(Palette.canvas)
            }
            // Opened from Add receipt as a sheet; Close takes you back there.
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Close") { dismiss() }.tint(Palette.ink)
                }
            }
            .onChange(of: kind) { _, _ in
                if !choices.contains(category) { category = .unclassified }
            }
            .task { await loadCategories() }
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
            category: category.id
        )
        Task {
            do {
                _ = try await api.create(body, ledger: ledger.id)
                status = "Saved \(Money.display(value, currency: ledger.baseCurrency))."
                (amount, merchant, notes, category, day) = ("", "", "", .unclassified, Date())
            } catch {
                self.error = (error as? APIError) == .network
                    ? AppModel.message(for: error)
                    : "Couldn’t save this payment. " + AppModel.message(for: error)
            }
            working = false
        }
    }
}

/// A category, or none: the payment is then saved as Unclassified.
enum CategoryChoice: Hashable, Identifiable {
    case unclassified
    case category(GreenAppleCore.Category)

    var id: UUID? {
        if case .category(let category) = self { return category.id }
        return nil
    }

    var title: String {
        if case .category(let category) = self { return category.name }
        return "Unclassified"
    }
}
