import PEICore
import SwiftUI

/// The web's Reports at phone width: money spent today and this week, this month against
/// last month, and the month's top categories. Every number and date comes from the
/// backend; tapping a category opens History filtered to it for this month.
struct ReportsView: View {
    let api: APIClient
    let ledger: Ledger
    let showHistory: (HistoryFilter) -> Void
    @State private var glance: Glance?
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Page(title: "Reports") {
                if let error {
                    Notice(kind: .danger, text: error)
                    Button("Retry") { Task { await load() } }.buttonStyle(.pill(.secondary))
                }
                if let glance, let summary = glance.currencies.first {
                    content(glance, summary)
                } else if error == nil {
                    ProgressView().tint(Palette.inkMuted).frame(maxWidth: .infinity).padding(.top, 40)
                }
            }
            .refreshable { await load() }
            // Loads when the tab first opens; pull to refresh after that.
            .task { if glance == nil { await load() } }
        }
    }

    @ViewBuilder
    private func content(_ glance: Glance, _ summary: Glance.Currency) -> some View {
        let currency = summary.currency
        let month = MonthName.text(glance.month)
        Instrument(label: "Money spent", readouts: [
            ("Today", Money.display(summary.todayOutflows, currency: currency)),
            ("This week", Money.display(summary.weekOutflows, currency: currency)),
        ])
        Card {
            VStack(alignment: .leading, spacing: 2) {
                Text("This month").font(.headline).foregroundStyle(Palette.ink)
                    .accessibilityAddTraits(.isHeader)
                Text(month).font(Typography.body).foregroundStyle(Palette.inkMuted)
            }
            VStack(spacing: 0) {
                TotalRow(title: "Money out", amount: Money.display(summary.monthOutflows, currency: currency))
                DashedDivider()
                TotalRow(title: "Money in", amount: Signed.text(summary.monthInflows, currency: currency))
                DashedDivider()
                TotalRow(title: "Net", amount: Signed.text(summary.monthNet, currency: currency))
            }
            Text(Comparison.text(summary.monthChange, currency: currency, previousMonth: glance.previousMonth))
                .font(Typography.body).foregroundStyle(Palette.inkMuted)
        }
        Text("Top spending in \(month)").font(.headline).foregroundStyle(Palette.ink)
            .accessibilityAddTraits(.isHeader)
        if summary.topCategories.isEmpty {
            Text("No spending in \(month) yet.").font(Typography.body).foregroundStyle(Palette.inkMuted)
        } else {
            CategoryBars(categories: summary.topCategories, currency: currency, month: month) {
                showHistory(glance.history(for: $0))
            }
        }
        if glance.currencies.count > 1 {
            let others = glance.currencies.count - 1
            Text("\(others) more \(others == 1 ? "currency" : "currencies") in the full report")
                .font(.footnote).foregroundStyle(Palette.inkMuted)
        }
        // The full report lives on the web; it opens in the browser.
        Link(destination: api.fullReportURL) {
            Label("See full report", systemImage: "arrow.up.right")
        }
        .buttonStyle(.pill(.secondary))
    }

    private func load() async {
        do {
            glance = try await api.glance(ledger: ledger.id)
            error = nil
        } catch {
            self.error = (error as? PEIError) == .http(status: 409, code: "report_state_conflict")
                ? "Some saved transactions need fixing before this report can load."
                : "Couldn’t load your totals. " + AppModel.message(for: error)
        }
    }
}

/// `.instrument`: the dark summary panel with mono, uppercase labels.
struct Instrument: View {
    let label: String
    let readouts: [(String, String)]
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        let layout = typeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 16))
            : AnyLayout(HStackLayout(alignment: .top, spacing: 20))
        layout {
            ForEach(readouts, id: \.0) { title, amount in
                VStack(alignment: .leading, spacing: 6) {
                    Text(title.uppercased())
                        .font(.caption2.monospaced().weight(.medium)).tracking(0.7)
                        .foregroundStyle(Palette.instrumentLabel)
                    Text(amount).font(.title.weight(.semibold).monospacedDigit())
                        .foregroundStyle(Palette.instrumentInk)
                        .minimumScaleFactor(0.6)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityElement(children: .combine)
            }
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Palette.instrument, in: .rect(cornerRadius: 24))
        .accessibilityElement(children: .contain)
        .accessibilityLabel(label)
    }
}

private struct TotalRow: View {
    let title: String
    let amount: String

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack {
                Text(title).foregroundStyle(Palette.ink)
                Spacer(minLength: 12)
                Text(amount).monospacedDigit().foregroundStyle(Palette.ink)
            }
            VStack(alignment: .leading, spacing: 2) {
                Text(title).foregroundStyle(Palette.ink)
                Text(amount).monospacedDigit().foregroundStyle(Palette.ink)
            }
        }
        .font(Typography.body)
        .padding(.vertical, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
    }
}

/// `.bar-list` in a card: one row per category, bar length relative to the largest.
private struct CategoryBars: View {
    let categories: [Glance.TopCategory]
    let currency: String
    let month: String
    let open: (UUID) -> Void

    var body: some View {
        // Bar length is drawing only; every amount shown is the API's exact text.
        let largest = categories.compactMap { Double($0.outflows) }.max() ?? 0
        Card(padding: 0) {
            VStack(spacing: 0) {
                ForEach(Array(categories.enumerated()), id: \.element.id) { index, category in
                    if index > 0 { Rectangle().fill(Palette.line).frame(height: 1) }
                    Button { open(category.id) } label: {
                        VStack(alignment: .leading, spacing: 12) {
                            ViewThatFits(in: .horizontal) {
                                HStack(alignment: .firstTextBaseline) { name(category); Spacer(minLength: 12); amount(category) }
                                VStack(alignment: .leading, spacing: 2) { name(category); amount(category) }
                            }
                            GeometryReader { bar in
                                Capsule().fill(Palette.sunken).overlay(alignment: .leading) {
                                    Capsule().fill(Palette.ink)
                                        .frame(width: largest > 0 ? bar.size.width * (Double(category.outflows) ?? 0) / largest : 0)
                                }
                            }
                            .frame(height: 6)
                            .accessibilityHidden(true)
                        }
                        .padding(16)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .contentShape(.rect)
                    }
                    .buttonStyle(.plain)
                    .accessibilityElement(children: .combine)
                    .accessibilityHint("Shows \(month)’s payments in History")
                }
            }
        }
    }

    private func name(_ category: Glance.TopCategory) -> some View {
        Text(category.name).font(Typography.body.weight(.semibold))
            .foregroundStyle(category.isUnclassified ? Palette.inkMuted : Palette.ink)
    }

    private func amount(_ category: Glance.TopCategory) -> some View {
        Text(Money.display(category.outflows, currency: currency))
            .font(Typography.body.monospacedDigit()).foregroundStyle(Palette.ink)
    }
}

/// "November" from "2026-11", as the web names months.
enum MonthName {
    static func text(_ month: String) -> String {
        let parts = month.split(separator: "-").compactMap { Int($0) }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = .gmt
        guard parts.count == 2,
              let date = calendar.date(from: DateComponents(year: parts[0], month: parts[1], day: 1))
        else { return month }
        let formatter = DateFormatter()
        formatter.calendar = calendar
        formatter.timeZone = .gmt
        formatter.locale = Locale(identifier: "en_US")
        formatter.setLocalizedDateFormatFromTemplate("LLLL")
        return formatter.string(from: date)
    }
}

/// Money in and net carry their sign, as on the web.
enum Signed {
    static func text(_ amount: String, currency: String) -> String {
        let negative = amount.hasPrefix("-")
        let magnitude = negative ? String(amount.dropFirst()) : amount
        let shown = Money.display(magnitude, currency: currency)
        return Decimal(string: magnitude) == 0 ? shown : (negative ? "-" : "+") + shown
    }
}

/// "$86.00 less than October": this month's money out against all of last month's.
enum Comparison {
    static func text(_ change: String, currency: String, previousMonth: String) -> String {
        let name = MonthName.text(previousMonth)
        let negative = change.hasPrefix("-")
        let magnitude = negative ? String(change.dropFirst()) : change
        if Decimal(string: magnitude) == 0 { return "Same as \(name)" }
        return "\(Money.display(magnitude, currency: currency)) \(negative ? "less" : "more") than \(name)"
    }
}
