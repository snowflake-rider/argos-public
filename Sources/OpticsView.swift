import SwiftUI

struct OpticsView: View {
    @StateObject private var radar = RearRadarModel()
    @State private var visible = false
    @Environment(\.scenePhase) private var phase

    var body: some View {
        NavigationStack {
            ScrollView {
                RearRadarView(model: radar)
                    .padding(24)
            }
            .background(ArgosStyle.background)
            .navigationTitle("Optics")
            .onAppear {
                visible = true
                if phase == .active { radar.start() }
            }
            .onDisappear { visible = false; radar.stop() }
            .onChange(of: phase) { _, phase in
                if phase == .active, visible { radar.start() }
                else if phase != .active { radar.stop() }
            }
            .accessibilityIdentifier("opticsScreen")
        }
    }
}
