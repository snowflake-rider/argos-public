import Foundation
import Security

struct CameraConnection: Codable {
    var address: String
    var username: String
    var password: String

    static func endpoint(_ text: String) throws -> URL {
        guard let parts = URLComponents(string: text.trimmingCharacters(in: .whitespacesAndNewlines)),
              ["http", "https"].contains(parts.scheme?.lowercased() ?? ""),
              let host = parts.host, !host.isEmpty,
              parts.user == nil, parts.password == nil, parts.query == nil, parts.fragment == nil,
              parts.path.hasSuffix("/whep"), let url = parts.url else {
            throw CameraError("Enter a camera address ending in /camera/whep.")
        }
        return url
    }

    static func load() -> Self {
        let address = PiSelection.cameraAddress(for: PiConfiguration.load().address)
        let username = UserDefaults.standard.string(forKey: "cameraUsername." + PiSelection.canonicalAddress(address)) ?? "argos"
        let password = PiSelection.credentialAddresses(address).lazy
            .map { readPassword(address: $0, username: username) }.first { !$0.isEmpty } ?? ""
        return .init(address: address, username: username, password: password)
    }

    private static func readPassword(address: String, username: String) -> String {
        var query = keychainQuery(address: address, username: username)
        query[kSecReturnData as String] = true
        var result: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        return status == errSecSuccess ? (result as? Data).flatMap { String(data: $0, encoding: .utf8) } ?? "" : ""
    }

    func save() throws {
        let normalized = PiSelection.canonicalAddress(try Self.endpoint(address).absoluteString)
        guard !username.isEmpty, !username.contains(":"), !password.isEmpty else {
            throw CameraError("Enter the camera viewer username and password.")
        }
        let query = Self.keychainQuery(address: normalized, username: username)
        let value = [kSecValueData as String: Data(password.utf8)]
        var status = SecItemUpdate(query as CFDictionary, value as CFDictionary)
        if status == errSecItemNotFound {
            var item = query.merging(value) { _, new in new }
            item[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
            status = SecItemAdd(item as CFDictionary, nil)
        }
        guard status == errSecSuccess else { throw CameraError("Could not securely save the camera password.") }
        UserDefaults.standard.set(username, forKey: "cameraUsername." + normalized)
    }

    static func importProvisioningFile() throws {
        let file = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("CameraConnection.json")
        guard FileManager.default.fileExists(atPath: file.path) else { return }
        try JSONDecoder().decode(Self.self, from: Data(contentsOf: file)).save()
        try FileManager.default.removeItem(at: file)
    }

    private static func keychainQuery(address: String, username: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: "com.argos.ride.camera",
         kSecAttrAccount as String: "\(username)@\(address)"]
    }
}

struct CameraError: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}
