import Foundation
import GoogleSignIn
import Network

/// Connection preferences, not an authorization boundary. Tailscale and each
/// Pi's credentials still enforce access. Never reuse another account's choice.
enum PiSelection {
    static let tailnet = Rider.tailnet
    static var email: String? { GIDSignIn.sharedInstance.currentUser?.profile?.email }

    static func preferenceKey(email: String?) -> String? {
        guard let email = email?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased(),
              !email.isEmpty else { return nil }
        return "piAddress.account." + email
    }

    static func address(email: String?, defaults: UserDefaults = .standard) -> String {
        guard let key = preferenceKey(email: email) else { return "" }
        if let saved = defaults.string(forKey: key) { return saved }
        let email = email?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() ?? ""
        return Rider.with(email: email)?.piAddress ?? ""
    }

    static func address(magicDNS input: String) throws -> String {
        var host = input.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if host.hasPrefix("["), host.hasSuffix("]") { host = String(host.dropFirst().dropLast()) }
        let port = Rider.phoneAPIPort
        if IPv6Address(host) != nil { return "http://[\(host)]:\(port)" }
        if IPv4Address(host) != nil { return "http://\(host):\(port)" }
        if host.hasSuffix(".") { host.removeLast() }
        if !host.contains(".") { host += "." + tailnet }
        let labels = host.split(separator: ".", omittingEmptySubsequences: false)
        guard host.hasSuffix(".ts.net"), labels.count >= 4,
              labels.allSatisfy({ label in
                  !label.isEmpty && label.count <= 63 && label.first != "-" && label.last != "-"
                      && label.utf8.allSatisfy { (97...122).contains($0) || (48...57).contains($0) || $0 == 45 }
              }) else { throw PiConnectionError.address }
        return "http://\(host):\(port)"
    }

    static func canonicalAddress(_ address: String) -> String {
        guard var parts = URLComponents(string: address) else { return address }
        let host = parts.host?.lowercased().trimmingCharacters(in: CharacterSet(charactersIn: "[]"))
        if let rider = Rider.all.first(where: { $0.piIPv4 == host || $0.piIPv6 == host }) { parts.host = rider.piHost }
        return parts.url?.absoluteString ?? address
    }

    /// Exact, known aliases only. Credentials must never follow arbitrary edits.
    static func credentialAddresses(_ address: String) -> [String] {
        let canonical = canonicalAddress(address)
        guard var parts = URLComponents(string: canonical),
              let rider = Rider.all.first(where: { $0.piHost == parts.host }) else { return [canonical] }
        parts.host = rider.piIPv4
        return [canonical, parts.url!.absoluteString]
    }
}
