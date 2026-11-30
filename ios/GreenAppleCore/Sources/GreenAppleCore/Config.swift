import Foundation

/// Where the app talks to: the private API origin (the Tailscale Serve URL) and the
/// Supabase project. Read from `Config.plist`, which stays out of git.
public struct AppConfig: Sendable, Equatable {
    public let apiOrigin: URL
    public let supabaseURL: URL
    public let publishableKey: String

    public init(apiOrigin: String, supabaseURL: String, publishableKey: String) throws {
        self.apiOrigin = try Self.origin(apiOrigin, name: "APIOrigin")
        self.supabaseURL = try Self.origin(supabaseURL, name: "SupabaseURL")
        // Same shape the web app accepts; a service-role or secret key must never ship here.
        guard publishableKey.wholeMatch(of: /sb_publishable_[A-Za-z0-9_-]+/) != nil else {
            throw ConfigError.invalid("SupabasePublishableKey")
        }
        self.publishableKey = publishableKey
    }

    public init(plist: [String: Any]) throws {
        func value(_ key: String) throws -> String {
            guard let text = plist[key] as? String, !text.isEmpty else { throw ConfigError.missing(key) }
            return text
        }
        try self.init(
            apiOrigin: value("APIOrigin"),
            supabaseURL: value("SupabaseURL"),
            publishableKey: value("SupabasePublishableKey")
        )
    }

    /// HTTPS origins only: no path, query, fragment or credentials.
    private static func origin(_ text: String, name: String) throws -> URL {
        guard let parts = URLComponents(string: text),
              parts.scheme == "https",
              let host = parts.host, !host.isEmpty,
              parts.user == nil, parts.password == nil,
              parts.path.isEmpty || parts.path == "/",
              parts.query == nil, parts.fragment == nil,
              let url = URL(string: "https://\(host)\(parts.port.map { ":\($0)" } ?? "")")
        else { throw ConfigError.invalid(name) }
        return url
    }
}

public enum ConfigError: Error, Equatable {
    case missing(String)
    case invalid(String)
}
