import GreenAppleCore
import SwiftUI

/// The web's Reports at phone width: one summary for today, this week or this month,
/// and that period's top categories. Every number and date comes from the backend;
/// tapping a category opens History filtered to it for the chosen period.
struct ReportsView: View {
    let api: APIClient
    let ledger: Ledger
    let showHistory: (HistoryFilter) -> Void
    @State private var glance: Glance?
    @State private var error: String?
    @State private var period = Glance.Period.month

    var body: some View {
        NavigationStack {
            // The figure panel straddles the band's edge once it has loaded.
            TabPage(title: "Reports", bandBottom: glance == nil ? 30 : 16) {
                Segmented(label: "Period", options: Glance.Period.allCases, selection: $period,
                          title: { $0.title }, showsLabel: false, onGlass: true)
            } content: {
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
        let spending = summary.spending(period)
        let title = switch period {
        case .today: "Today"
        case .week: "This week"
        case .month: month
        }
        // "Top spending today", "… this week", "… in November".
        let scope = period == .month ? "in \(month)" : title.lowercased()
        // The frosted figure panel, across the band's edge.
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(title).accessibilityAddTraits(.isHeader)
                Spacer(minLength: 12)
                Text("Money out")
            }
            .legend().foregroundStyle(Palette.inkMuted)
            FigureText(text: Money.display(spending.outflows, currency: currency))
                .foregroundStyle(Palette.ink)
                .minimumScaleFactor(0.5).lineLimit(1)
            if period == .month {
                Text(Comparison.text(summary.month.change, currency: currency, previousMonth: glance.previousMonth))
                    .font(Typography.label).foregroundStyle(Palette.inflow)
                VStack(spacing: 0) {
                    TotalRow(title: "Money in", amount: Signed.text(summary.month.inflows, currency: currency))
                    Hairline()
                    TotalRow(title: "Net", amount: Signed.text(summary.month.net, currency: currency))
                }
                .padding(.top, 6)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .figurePanel(frosted: true)
        .straddlesBand()
        .accessibilityElement(children: .contain)
        VStack(alignment: .leading, spacing: 10) {
            Text("Top spending \(scope)").legend().foregroundStyle(Palette.inkMuted)
                .accessibilityAddTraits(.isHeader)
                .padding(.horizontal, 4)
            if spending.topCategories.isEmpty {
                Text("No spending \(scope) yet.").font(Typography.body).foregroundStyle(Palette.inkMuted)
            } else {
                CategoryBars(categories: spending.topCategories, currency: currency,
                             scope: period == .month ? month : title.lowercased()) {
                    showHistory(glance.history(for: $0, in: period))
                }
            }
        }
        if glance.currencies.count > 1 {
            let others = glance.currencies.count - 1
            Text("\(others) more \(others == 1 ? "currency" : "currencies") in the full report")
                .font(Typography.caption).foregroundStyle(Palette.inkMuted)
        }
        // The full report lives on the web; it opens in the browser.
        Link(destination: api.fullReportURL) {
            Label("See full report", systemImage: "arrow.up.right")
        }
        .buttonStyle(.pill(.secondary, fullWidth: true))
    }

    private func load() async {
        do {
            glance = try await api.glance(ledger: ledger.id)
            error = nil
        } catch {
            self.error = (error as? APIError) == .http(status: 409, code: "report_state_conflict")
                ? "Some saved transactions need fixing before this report can load."
                : "Couldn’t load your totals. " + AppModel.message(for: error)
        }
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
                Text(amount).font(Typography.amount).foregroundStyle(Palette.ink)
            }
            VStack(alignment: .leading, spacing: 2) {
                Text(title).foregroundStyle(Palette.ink)
                Text(amount).font(Typography.amount).foregroundStyle(Palette.ink)
            }
        }
        .font(Typography.body)
        .padding(.vertical, 10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
    }
}

/// `.bar-list`: one row per category, a 5pt deep-green bar relative to the largest.
private struct CategoryBars: View {
    let categories: [Glance.TopCategory]
    let currency: String
    /// "November", "this week" or "today", for the VoiceOver hint.
    let scope: String
    let open: (UUID) -> Void

    var body: some View {
        // Bar length is drawing only; every amount shown is the API's exact text.
        let largest = categories.compactMap { Double($0.outflows) }.max() ?? 0
        VStack(spacing: 0) {
            ForEach(categories) { category in
                Button { open(category.id) } label: {
                    VStack(alignment: .leading, spacing: 7) {
                        ViewThatFits(in: .horizontal) {
                            HStack(alignment: .firstTextBaseline) { name(category); Spacer(minLength: 12); amount(category) }
                            VStack(alignment: .leading, spacing: 2) { name(category); amount(category) }
                        }
                        GeometryReader { bar in
                            Capsule().fill(Palette.line).overlay(alignment: .leading) {
                                Capsule().fill(Palette.leaf)
                                    .frame(width: largest > 0 ? bar.size.width * (Double(category.outflows) ?? 0) / largest : 0)
                            }
                        }
                        .frame(height: 5)
                        .accessibilityHidden(true)
                    }
                    .padding(.vertical, 7)
                    .padding(.horizontal, 4)
                    .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                    .contentShape(.rect)
                }
                .buttonStyle(.plain)
                .accessibilityElement(children: .combine)
                .accessibilityHint("Shows \(scope) in History")
            }
        }
    }

    private func name(_ category: Glance.TopCategory) -> some View {
        Text(category.name).font(Typography.body)
            .foregroundStyle(category.isUnclassified ? Palette.inkMuted : Palette.ink)
    }

    private func amount(_ category: Glance.TopCategory) -> some View {
        Text(Money.display(category.outflows, currency: currency))
            .font(Typography.amount).foregroundStyle(Palette.ink)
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

extension Glance.Period {
    var title: String {
        switch self {
        case .today: "Today"
        case .week: "Week"
        case .month: "Month"
        }
    }
}
