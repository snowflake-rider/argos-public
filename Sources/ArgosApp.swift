import SwiftUI
import GoogleSignIn

@main
struct ArgosApp: App {
    @StateObject private var session = GoogleSession()

    var body: some Scene {
        WindowGroup {
            Group {
                if let user = session.user {
                    MainTabView(userID: user.userID, onSignOut: session.signOut)
                        .id(user.userID)
                } else {
                    WelcomeView(session: session)
                }
            }
            .preferredColorScheme(.dark)
            .task { await session.restore() }
            .onOpenURL { GIDSignIn.sharedInstance.handle($0) }
        }
    }
}
