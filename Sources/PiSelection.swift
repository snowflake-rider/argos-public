import Foundation
import GoogleSignIn
import Network

/// Connection preferences, not an authorization boundary. Tailscale and each
/// Pi's credentials still enforce access. Never reuse another account's choice.
enum PiSelection {
    static let tailnet = "example-tailnet.ts.net"
    static var email: String? { GIDSignIn.sharedInstance.currentUser?.profile?.email }

    static func preferenceKey(email: String?) -> String? {
        guard let email = email?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased(),
              !email.isEmpty else { return nil }
        return "piAddress.account." + email
    }

    static func address(email: String?, defaults: UserDefaults = .standard) -> String {
        guard let key = preferenceKey(email: email) else { return "" }
        if let saved = defaults.string(forKey: key) { return saved }
        switch email?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() {
        case "rider1@example.com": return "http://pi0805.\(tailnet):8766"
        case "rider2@example.com": return "http://pi2304.\(tailnet):8766"
        default: return ""
        }
    }

    static func address(magicDNS input: String) throws -> String {
        var host = input.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if host.hasPrefix("["), host.hasSuffix("]") { host = String(host.dropFirst().dropLast()) }
        if IPv6Address(host) != nil { return "http://[\(host)]:8766" }
        if IPv4Address(host) != nil { return "http://\(host):8766" }
        if host.hasSuffix(".") { host.removeLast() }
        if !host.contains(".") { host += "." + tailnet }
        let labels = host.split(separator: ".", omittingEmptySubsequences: false)
        guard host.hasSuffix(".ts.net"), labels.count >= 4,
              labels.allSatisfy({ label in
                  !label.isEmpty && label.count <= 63 && label.first != "-" && label.last != "-"
                      && label.utf8.allSatisfy { (97...122).contains($0) || (48...57).contains($0) || $0 == 45 }
              }) else { throw PiConnectionError.address }
        return "http://\(host):8766"
    }

    static func canonicalAddress(_ address: String) -> String {
        guard var parts = URLComponents(string: address) else { return address }
        switch parts.host?.lowercased().trimmingCharacters(in: CharacterSet(charactersIn: "[]")) {
        case "100.64.10.1", "fd7a:115c:a1e0::a01": parts.host = "pi0805." + tailnet
        case "100.64.10.2", "fd7a:115c:a1e0::a03": parts.host = "pi2304." + tailnet
        default: break
        }
        return parts.url?.absoluteString ?? address
    }

    /// Exact, known aliases only. Credentials must never follow arbitrary edits.
    static func credentialAddresses(_ address: String) -> [String] {
        let canonical = canonicalAddress(address)
        guard var parts = URLComponents(string: canonical) else { return [canonical] }
        switch parts.host {
        case "pi0805." + tailnet: parts.host = "100.64.10.1"
        case "pi2304." + tailnet: parts.host = "100.64.10.2"
        default: return [canonical]
        }
        return [canonical, parts.url!.absoluteString]
    }

    static func cameraAddress(for piAddress: String) -> String {
        guard var parts = URLComponents(string: piAddress), parts.host != nil else { return "" }
        parts.port = 8889
        parts.path = "/camera/whep"
        return parts.url?.absoluteString ?? ""
    }
}
