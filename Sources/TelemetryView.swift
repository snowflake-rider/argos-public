import SwiftUI

struct TelemetryView: View {
    @ObservedObject var tracker: PiRideTracker
    @ObservedObject var team: TeamModel
    @StateObject private var radar = RearRadarModel()
    @Environment(\.scenePhase) private var scenePhase
    @State private var isVisible = false

    var body: some View {
        NavigationStack {
            TimelineView(.periodic(from: .now, by: 0.25)) { context in
                TelemetrySensorList(
                    gps: tracker.currentPoint(at: context.date) != nil,
                    uwb: team.connected && team.members.contains {
                        $0.uwb?.distance(receivedAt: team.receivedAt, now: context.date) != nil
                    },
                    rearRadar: radar.hasFreshReading(at: context.date))
            }
        }
        .onAppear { isVisible = true; updateRadar() }
        .onDisappear { isVisible = false; radar.stop() }
        .onChange(of: scenePhase) { _, _ in updateRadar() }
        .onChange(of: tracker.address) { _, _ in
            radar.stop()
            updateRadar()
        }
    }

    private func updateRadar() {
        if isVisible && scenePhase == .active { radar.start() }
        else { radar.stop() }
    }
}

struct TelemetrySensorList: View {
    let gps: Bool
    let uwb: Bool
    let rearRadar: Bool

    var body: some View {
        List {
            sensor("GPS (Pi)", readable: gps, id: "telemetry-gps")
            sensor("UWB", readable: uwb, id: "telemetry-uwb")
            sensor("Rear Radar", readable: rearRadar, id: "telemetry-radar")
        }
        .listStyle(.insetGrouped)
        .scrollContentBackground(.hidden)
        .background(ArgosStyle.background)
        .navigationTitle("Telemetry")
    }

    private func sensor(_ name: String, readable: Bool, id: String) -> some View {
        HStack {
            Text(name).font(.body.weight(.medium))
            Spacer()
            Circle()
                .fill(readable ? Color.green : .red)
                .frame(width: 12, height: 12)
                .shadow(color: (readable ? Color.green : .red).opacity(0.35), radius: 5)
        }
        .padding(.vertical, 12)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(name)
        .accessibilityValue(readable ? "Receiving data" : "No current data")
        .accessibilityIdentifier(id)
    }
}
