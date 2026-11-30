import GreenAppleCore
import SwiftUI

/// One option in a filter list; `nil` is the "all" row.
struct FilterChoice<Value: Hashable>: Hashable, Identifiable {
    let value: Value?
    let title: String
    var id: Value? { value }
}

/// The web's History filter, cut to its everyday fields: dates, direction, category,
/// name and type. Edits a draft; only Apply changes what History shows.
struct HistoryFilterSheet: View {
    @Binding var filter: HistoryFilter
    let categories: [GreenAppleCore.Category]
    @State private var draft: HistoryFilter
    @Environment(\.dismiss) private var dismiss

    init(filter: Binding<HistoryFilter>, categories: [GreenAppleCore.Category]) {
        _filter = filter
        self.categories = categories
        _draft = State(initialValue: filter.wrappedValue)
    }

    private static let directions = [
        FilterChoice<Direction>(value: nil, title: "All directions"),
        FilterChoice(value: .outflow, title: "Money out"),
        FilterChoice(value: .inflow, title: "Money in"),
    ]

    private static let kinds = [FilterChoice<TransactionKind>(value: nil, title: "All types")]
        + TransactionKind.allCases.map { FilterChoice(value: $0, title: $0.label) }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    OptionalDateField(label: "From date", date: day(\.dateFrom))
                    OptionalDateField(label: "To date", date: day(\.dateTo))
                    if let rangeError = draft.rangeError {
                        Text(rangeError).font(.subheadline).foregroundStyle(Palette.danger)
                    }
                    ChoiceField(label: "Direction", options: Self.directions, selection: Binding(
                        get: { Self.directions.first { $0.value == draft.direction }! },
                        set: { draft.direction = $0.value }
                    )) { $0.title }
                    MultiChoiceField(label: "Category", allLabel: "All categories",
                                     options: categories, selection: $draft.categoryIDs) { $0.name }
                    Field(label: "Name contains") {
                        TextField("Name contains", text: $draft.nameContains)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .submitLabel(.search)
                            .onSubmit(apply)
                    }
                    ChoiceField(label: "Type", options: Self.kinds, selection: Binding(
                        get: { Self.kinds.first { $0.value == draft.kind }! },
                        set: { draft.kind = $0.value }
                    )) { $0.title }
                }
                .padding(16)
            }
            .scrollDismissesKeyboard(.interactively)
            .background(Palette.canvas.ignoresSafeArea())
            .safeAreaInset(edge: .bottom) {
                VStack(spacing: 12) {
                    Button("Apply filters", action: apply)
                        .buttonStyle(.pill(.primary, fullWidth: true))
                        .disabled(draft.rangeError != nil)
                    Button("Clear filters") {
                        filter = HistoryFilter()
                        dismiss()
                    }
                    .buttonStyle(.pill(.secondary, fullWidth: true))
                }
                .padding(16)
                .background(Palette.canvas)
            }
            .navigationTitle("Filter history")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Close") { dismiss() }.tint(Palette.ink)
                }
            }
        }
    }

    private func apply() {
        guard draft.rangeError == nil else { return }
        filter = draft
        dismiss()
    }

    /// A business-date field of the draft as an optional `Date` for the picker, in the
    /// device's calendar, which is the calendar the picker shows.
    private func day(_ field: WritableKeyPath<HistoryFilter, String?>) -> Binding<Date?> {
        let zone = TimeZone.current.identifier
        return Binding(
            get: { draft[keyPath: field].flatMap { BusinessDate.date(from: $0, timeZone: zone) } },
            set: { draft[keyPath: field] = $0.map { BusinessDate.string(for: $0, timeZone: zone) } }
        )
    }
}

/// The applied filters as removable chips, worded like the web's.
struct AppliedFilters: View {
    @Binding var filter: HistoryFilter
    let categories: [GreenAppleCore.Category]

    private var chips: [(label: String, remove: (inout HistoryFilter) -> Void)] {
        var chips: [(String, (inout HistoryFilter) -> Void)] = []
        if let from = filter.dateFrom { chips.append(("From \(from)", { $0.dateFrom = nil })) }
        if let to = filter.dateTo { chips.append(("To \(to)", { $0.dateTo = nil })) }
        if let direction = filter.direction {
            chips.append((direction == .inflow ? "Money in" : "Money out", { $0.direction = nil }))
        }
        for id in filter.categoryIDs {
            let name = categories.first { $0.id == id }?.name ?? "Selected category unavailable"
            chips.append((name, { $0.categoryIDs.removeAll { $0 == id } }))
        }
        if let name = filter.name { chips.append(("Name contains: \(name)", { $0.nameContains = "" })) }
        if let kind = filter.kind { chips.append(("Type: \(kind.label)", { $0.kind = nil })) }
        return chips
    }

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(chips, id: \.label) { chip in
                    Button { chip.remove(&filter) } label: {
                        HStack(spacing: 6) {
                            Text(chip.label)
                            Image(systemName: "xmark").font(.caption2.weight(.bold))
                        }
                        .font(Typography.tag.weight(.semibold))
                        .foregroundStyle(Palette.leafInk)
                        .padding(.horizontal, 12)
                        .frame(minHeight: 32)
                        .background(Palette.leafSoft, in: .capsule)
                        .contentShape(.capsule)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Remove \(chip.label) filter")
                }
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Applied filters")
    }
}
