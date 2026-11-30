import Foundation

/// The one seam between the app and the network, so tests can answer requests.
public protocol HTTPTransport: Sendable {
    func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse)
}

public struct URLSessionTransport: HTTPTransport {
    private let session: URLSession

    /// Ephemeral: no disk cache and no cookies, so financial responses never persist.
    public init(session: URLSession = URLSession(configuration: .ephemeral)) {
        self.session = session
    }

    public func send(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw APIError.invalidResponse }
        return (data, http)
    }
}

public enum APIError: Error, Equatable, Sendable {
    /// The request never got an answer (offline, Tailscale off, timeout).
    case network
    /// The server answered with an error status and, when it sent one, a code.
    case http(status: Int, code: String?)
    case invalidResponse
    /// No usable session: sign in again.
    case signedOut
}

enum Wire {
    static let decoder: JSONDecoder = {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return decoder
    }()

    static let encoder: JSONEncoder = {
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        return encoder
    }()

    /// Sends a request and decodes a 2xx body; maps everything else to `APIError`.
    static func exchange<T: Decodable>(
        _ request: URLRequest, with transport: HTTPTransport, as type: T.Type
    ) async throws -> T {
        let data = try await body(request, with: transport)
        do { return try decoder.decode(T.self, from: data) } catch { throw APIError.invalidResponse }
    }

    static func body(_ request: URLRequest, with transport: HTTPTransport) async throws -> Data {
        let data: Data
        let response: HTTPURLResponse
        do {
            (data, response) = try await transport.send(request)
        } catch let error as APIError {
            throw error
        } catch {
            throw APIError.network
        }
        guard (200..<300).contains(response.statusCode) else {
            throw APIError.http(status: response.statusCode, code: errorCode(data))
        }
        return data
    }

    /// The API sends {"error": {"code": ...}}; Supabase Auth sends error_code, code or error.
    static func errorCode(_ data: Data) -> String? {
        guard let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return nil
        }
        if let nested = object["error"] as? [String: Any], let code = nested["code"] as? String {
            return code
        }
        for key in ["error_code", "code", "error"] {
            if let code = object[key] as? String { return code }
        }
        return nil
    }
}
