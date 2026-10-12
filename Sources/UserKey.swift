import CryptoKit
import Foundation

/// A Google user ID as 64 lowercase hex digits (its SHA-256). It names each account's
/// files and saved settings on this iPhone, so the result for a given ID must never change.
enum UserKey {
    static func hash(_ userID: String) -> String {
        SHA256.hash(data: Data(userID.utf8)).map { String(format: "%02x", $0) }.joined()
    }
}
