import SwiftUI
import GoogleSignIn

@main
struct ArgosApp: App {
    @StateObject private var session = GoogleSession()

    var body: some Scene {
        WindowGroup {
            Group {
                if session.user != nil {
                    MainTabView(onSignOut: session.signOut)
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
