import SwiftUI

struct MetricsView: View {
    var body: some View {
        NavigationStack {
            ContentUnavailableView {
                Label("Metrics coming soon", systemImage: "chart.bar")
            } description: {
                Text("Your ride insights will appear here in a future update.")
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(ArgosStyle.background)
            .navigationTitle("Metrics")
            .accessibilityIdentifier("metricsScreen")
        }
    }
}

#Preview("Metrics") {
    MetricsView().preferredColorScheme(.dark)
}
