import SwiftUI
import GoogleSignIn

struct GoogleConfiguration {
    let clientID: String

    static func read(info: [String: Any]) throws -> GoogleConfiguration {
        guard let id = info["GIDClientID"] as? String,
              id.hasSuffix(".apps.googleusercontent.com"),
              !id.contains("YOUR_"), !id.contains("$("), !id.contains(" "),
              id.count > ".apps.googleusercontent.com".count else {
            throw ConfigurationError("Add your Google iOS client ID in Configuration/Local.xcconfig, then rebuild Argos.")
        }
        let expected = id.split(separator: ".").reversed().joined(separator: ".")
        let types = info["CFBundleURLTypes"] as? [[String: Any]] ?? []
        let schemes = types.flatMap { $0["CFBundleURLSchemes"] as? [String] ?? [] }
        guard schemes.contains(expected) else {
            throw ConfigurationError("The Google callback URL scheme must match your reversed iOS client ID. Update GOOGLE_REVERSED_CLIENT_ID, then rebuild.")
        }
        return GoogleConfiguration(clientID: id)
    }

    struct ConfigurationError: LocalizedError {
        let message: String
        init(_ message: String) { self.message = message }
        var errorDescription: String? { message }
    }
}

@MainActor
final class GoogleSession: ObservableObject {
    @Published private(set) var user: GIDGoogleUser?
    @Published private(set) var busy = false
    @Published var error: String?
    private var attemptedRestore = false

    private func configure() throws {
        let config = try GoogleConfiguration.read(info: Bundle.main.infoDictionary ?? [:])
        GIDSignIn.sharedInstance.configuration = GIDConfiguration(clientID: config.clientID)
    }

    func restore() async {
        guard !attemptedRestore, !busy else { return }
        attemptedRestore = true
        // An unconfigured build remains on Welcome; it never creates a local user.
        guard (try? configure()) != nil, GIDSignIn.sharedInstance.hasPreviousSignIn() else { return }
        busy = true
        defer { busy = false }
        do {
            user = try await GIDSignIn.sharedInstance.restorePreviousSignIn()
        } catch {
            self.error = "Your Google session could not be restored. Please sign in again."
        }
    }

    func signIn() async {
        guard !busy else { return }
        error = nil
        do { try configure() } catch { self.error = error.localizedDescription; return }
        guard let scene = UIApplication.shared.connectedScenes
            .compactMap({ $0 as? UIWindowScene })
            .first(where: { $0.activationState == .foregroundActive }),
              var presenter = scene.windows.first(where: \.isKeyWindow)?.rootViewController else {
            error = "Argos cannot open Google sign-in right now. Please try again."
            return
        }
        while let presented = presenter.presentedViewController { presenter = presented }
        busy = true
        defer { busy = false }
        do {
            let result = try await GIDSignIn.sharedInstance.signIn(withPresenting: presenter)
            user = result.user
        } catch {
            let nsError = error as NSError
            if nsError.domain == kGIDSignInErrorDomain,
               nsError.code == GIDSignInError.Code.canceled.rawValue { return }
            self.error = "Google sign-in failed. \(error.localizedDescription)"
        }
    }

    func signOut() {
        GIDSignIn.sharedInstance.signOut()
        user = nil
        error = nil
    }
}
