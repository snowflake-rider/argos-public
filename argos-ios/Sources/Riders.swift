import Foundation

/// One rider and the hardware that belongs to that rider. `Rider.all` is the only place these values are written.
struct Rider: Equatable {
    /// `rider_id` in the Pi's datagrams.
    let id: Int
    /// Google accounts whose Pi address defaults to this rider's Pi.
    let emails: [String]
    /// The Pi's hostname, which is also the `device` label in its datagrams.
    let pi: String
    /// The Pi's Tailscale addresses.
    let piIPv4: String
    let piIPv6: String
    /// The UWB module on this rider's Pi, and the one it ranges against (the other rider's).
    let uwbAddress: String
    let peerUWBAddress: String

    static let all = [
        Rider(id: 1, emails: ["rider1@example.com"], pi: "pi0805",
              piIPv4: "100.64.10.1", piIPv6: "fd7a:115c:a1e0::a01",
              uwbAddress: "AA01", peerUWBAddress: "AA02"),
        Rider(id: 2, emails: ["rider2@example.com"], pi: "pi2305",
              piIPv4: "100.64.10.3", piIPv6: "fd7a:115c:a1e0::a02",
              uwbAddress: "AA02", peerUWBAddress: "AA01"),
    ]

    static let tailnet = "example-tailnet.ts.net"
    /// The small phone API (`gps-api`) listens on this port on every Pi.
    static let phoneAPIPort = 8766
    /// The local simulator sends as rider 1's Pi.
    static let simulated = all[0]

    /// The Pi's MagicDNS name and the phone API address on it.
    var piHost: String { pi + "." + Self.tailnet }
    var piAddress: String { "http://\(piHost):\(Self.phoneAPIPort)" }

    static func with(device: String) -> Rider? { all.first { $0.pi == device } }
    static func with(email: String) -> Rider? { all.first { $0.emails.contains(email) } }
}
