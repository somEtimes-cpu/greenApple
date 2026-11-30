import Foundation

/// Amounts travel as decimal strings, exactly as the API defines them. The app only
/// validates and formats them; the backend does every calculation.
public enum Money {
    /// Turns what someone typed ("12.5", "1,234.50", "12,5") into the API's money
    /// string, or nil when it isn't a positive amount with at most four decimals.
    public static func normalize(_ input: String) -> String? {
        var text = input.filter { !$0.isWhitespace }
        if text.contains(","), !text.contains(".") {
            // A single comma followed by 1-4 digits is a decimal comma; otherwise grouping.
            let parts = text.split(separator: ",", omittingEmptySubsequences: false)
            text = parts.count == 2 && (1...4).contains(parts[1].count)
                ? parts.joined(separator: ".")
                : parts.joined()
        } else {
            text = text.replacingOccurrences(of: ",", with: "")
        }
        guard let match = text.wholeMatch(of: /([0-9]+)(?:\.([0-9]{1,4}))?/) else { return nil }
        let whole = String(match.1.drop { $0 == "0" })
        let fraction = match.2.map(String.init) ?? ""
        guard whole.count <= 15, !(whole.isEmpty && fraction.allSatisfy { $0 == "0" }) else {
            return nil
        }
        return (whole.isEmpty ? "0" : whole) + (fraction.isEmpty ? "" : "." + fraction)
    }

    /// Formats an API amount for display, never rounding away digits the API returned.
    public static func display(_ amount: String, currency: String, locale: Locale = .current) -> String {
        guard let value = Decimal(string: amount, locale: Locale(identifier: "en_US_POSIX")) else {
            return "\(amount) \(currency)"
        }
        let formatter = NumberFormatter()
        formatter.numberStyle = .currency
        formatter.locale = locale
        formatter.currencyCode = currency
        // Report totals always carry four places ("86.0000"); trailing zeros add nothing.
        let decimals = amount.split(separator: ".").dropFirst().first?.reversed().drop { $0 == "0" }.count ?? 0
        formatter.maximumFractionDigits = max(formatter.minimumFractionDigits, decimals)
        return formatter.string(from: value as NSDecimalNumber) ?? "\(amount) \(currency)"
    }
}

/// Business dates are calendar days in the ledger's timezone, sent as YYYY-MM-DD.
public enum BusinessDate {
    public static func string(for date: Date, timeZone identifier: String) -> String {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: identifier) ?? .gmt
        let day = calendar.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", day.year!, day.month!, day.day!)
    }

    /// Noon on a yyyy-MM-dd day in the zone, so `string(for:timeZone:)` gives it back.
    public static func date(from day: String, timeZone identifier: String) -> Date? {
        let parts = day.split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3 else { return nil }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: identifier) ?? .gmt
        return calendar.date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2], hour: 12))
    }
}
