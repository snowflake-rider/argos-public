import SwiftUI
import GoogleSignIn

@main
struct ArgosApp: App {
    @StateObject private var session = GoogleSession()

    var body: some Scene {
        WindowGroup {
            Group {
                #if DEBUG && targetEnvironment(simulator)
                if ProcessInfo.processInfo.arguments.contains("--history-preview") {
                    MainTabView(userID: "history-preview", onSignOut: {}, historyService: HistoryPreviewService())
                } else { signedInContent }
                #else
                signedInContent
                #endif
            }
            .preferredColorScheme(.dark)
            .task { await session.restore() }
            .onOpenURL { GIDSignIn.sharedInstance.handle($0) }
        }
    }

    @ViewBuilder private var signedInContent: some View {
        if let user = session.user {
            MainTabView(userID: user.userID, onSignOut: session.signOut).id(user.userID)
        } else { WelcomeView(session: session) }
    }
}
