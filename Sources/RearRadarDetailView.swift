import SwiftUI

struct RearRadarDetailView: View {
    @ObservedObject var radar: RearRadarModel
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            ScrollView {
                RearRadarView(model: radar)
                    .padding(24)
            }
            .background(ArgosStyle.background)
            .navigationTitle("Rear radar")
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                        .accessibilityIdentifier("closeRadarDetails")
                }
            }
            .accessibilityIdentifier("rearRadarDetails")
        }
    }
}
