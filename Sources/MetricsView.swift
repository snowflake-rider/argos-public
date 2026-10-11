import SwiftUI

struct MetricsView: View {
    var body: some View {
        NavigationStack {
            ContentUnavailableView {
                Label("No ride metrics", systemImage: "chart.bar")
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
