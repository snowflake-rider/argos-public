import SwiftUI

struct WelcomeView: View {
    @ObservedObject var session: GoogleSession
    @ScaledMetric(relativeTo: .largeTitle) private var titleSize = 54
    @State private var showError = false

    var body: some View {
        ZStack {
            GeometryReader { geometry in
                Image("WelcomeBackground")
                    .resizable()
                    .scaledToFill()
                    .frame(width: geometry.size.width, height: geometry.size.height)
                    .clipped()
                    .overlay {
                        LinearGradient(stops: [
                            .init(color: .black.opacity(0.25), location: 0),
                            .init(color: .black.opacity(0.72), location: 0.55),
                            .init(color: .black.opacity(0.92), location: 1)
                        ], startPoint: .top, endPoint: .bottom)
                    }
            }
            .ignoresSafeArea()
            .accessibilityHidden(true)

            ScrollView {
                VStack(alignment: .leading, spacing: 24) {
                    HStack(spacing: 10) {
                        Rectangle().frame(width: 6, height: 6)
                        Text("WELCOME TO ARGOS").font(.system(size: 12))
                    }
                    .accessibilityElement(children: .combine)
                    Text("Argos")
                        .font(.system(size: titleSize, weight: .regular))
                        .tracking(-2)
                        .accessibilityAddTraits(.isHeader)
                    Text("Smart Riding Experience")
                        .font(.system(size: 17))
                        .tracking(-0.43)
                        .foregroundStyle(Color(white: 161/255))
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 32)
                .padding(.top, 40)
            }
            .safeAreaInset(edge: .bottom, spacing: 0) {
                Button {
                    Task { await session.signIn() }
                } label: {
                    HStack(spacing: 5) {
                        if session.busy {
                            ProgressView().tint(.black)
                            Text("Signing in…")
                        } else {
                            Text("G").font(.system(size: 20, weight: .bold))
                                .accessibilityHidden(true)
                            Text("Continue with Google")
                        }
                    }
                    .font(.system(size: 17, weight: .medium))
                }
                .buttonStyle(ArgosButtonStyle(cornerRadius: 14))
                .disabled(session.busy)
                .accessibilityIdentifier("googleSignIn")
                .padding(.horizontal, 32)
                .padding(.bottom, 32)
            }
        }
        .foregroundStyle(.white)
        .onChange(of: session.error) { _, error in showError = error != nil }
        .alert("Google sign-in", isPresented: $showError) {
            Button("OK", role: .cancel) { session.error = nil }
        } message: {
            Text(session.error ?? "")
        }
    }
}
