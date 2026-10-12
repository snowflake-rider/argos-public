import SwiftUI

struct TelemetryView: View {
    let address: String
    @StateObject private var model = TelemetryModel()
    @Environment(\.scenePhase) private var scenePhase
    @State private var isVisible = false

    var body: some View {
        NavigationStack {
            TimelineView(.periodic(from: .now, by: 0.5)) { context in
                TelemetrySensorList(rows: model.rows(at: context.date), message: model.message)
            }
        }
        .onAppear { isVisible = true; updateSensors() }
        .onDisappear { isVisible = false; model.stop() }
        .onChange(of: scenePhase) { _, _ in updateSensors() }
        .onChange(of: address) { _, _ in
            model.stop()
            updateSensors()
        }
    }

    private func updateSensors() {
        if isVisible && scenePhase == .active { model.start() }
        else { model.stop() }
    }
}

struct TelemetrySensorList: View {
    let rows: [TelemetryRow]
    var message = ""

    var body: some View {
        List {
            if !message.isEmpty {
                Text(message).font(.subheadline).foregroundStyle(.secondary)
            }
            ForEach(rows) { row in
                Section {
                    VStack(alignment: .leading, spacing: 10) {
                        field("Device", value: row.device, tone: row.deviceTone)
                            .accessibilityElement(children: .ignore)
                            .accessibilityLabel("\(row.sensor.name) device")
                            .accessibilityValue(row.device)
                            .accessibilityIdentifier("telemetry-\(row.id)-device")
                        Divider()
                        VStack(alignment: .leading, spacing: 5) {
                            field("Latest data", value: row.dataState, tone: row.dataTone)
                            Text(row.value).font(.subheadline.weight(.medium)).fixedSize(horizontal: false, vertical: true)
                            if let receivedAt = row.receivedAt, let age = row.ageText {
                                ViewThatFits(in: .horizontal) {
                                    HStack(spacing: 8) {
                                        Text(age).foregroundStyle(.primary)
                                        timestamp(receivedAt)
                                    }
                                    VStack(alignment: .leading, spacing: 2) {
                                        Text(age).foregroundStyle(.primary)
                                        timestamp(receivedAt)
                                    }
                                }
                                .font(.caption).monospacedDigit()
                            }
                        }
                        .accessibilityElement(children: .ignore)
                        .accessibilityLabel("\(row.sensor.name) latest data")
                        .accessibilityValue(accessibilityData(row))
                        .accessibilityIdentifier("telemetry-\(row.id)-data")
                    }
                    .padding(.vertical, 3)
                    .accessibilityElement(children: .contain)
                    .accessibilityIdentifier("telemetry-\(row.id)")
                } header: {
                    Text(row.sensor.name).font(.headline).textCase(nil).foregroundStyle(.primary)
                }
            }
            Text("Device shows the detection, connection or response we can verify. Times are the last GPS report or sensor receipt, shown in your local time.")
                .font(.footnote).foregroundStyle(.secondary)
                .listRowBackground(Color.clear)
        }
        .listStyle(.insetGrouped)
        .scrollContentBackground(.hidden)
        .background(ArgosStyle.background)
        .navigationTitle("Telemetry")
        .navigationBarTitleDisplayMode(.inline)
    }

    private func field(_ title: String, value: String, tone: TelemetryTone) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text(title).foregroundStyle(.secondary)
            Spacer(minLength: 0)
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Image(systemName: symbol(tone)).foregroundStyle(color(tone)).accessibilityHidden(true)
                Text(value).foregroundStyle(color(tone)).multilineTextAlignment(.trailing)
            }
            .fixedSize(horizontal: false, vertical: true)
        }
        .font(.subheadline)
    }

    private func timestamp(_ date: Date) -> some View {
        Text(date.formatted(.dateTime.year().month(.twoDigits).day(.twoDigits).hour().minute().second()))
            .foregroundStyle(.secondary)
    }

    private func accessibilityData(_ row: TelemetryRow) -> String {
        var text = "\(row.dataState). \(row.value)"
        if let date = row.receivedAt, let age = row.ageText {
            text += ". Last received \(age), \(date.formatted(date: .complete, time: .standard))"
        }
        return text
    }

    private func color(_ tone: TelemetryTone) -> Color {
        switch tone { case .ok: .green; case .waiting: .orange; case .disconnected: .red; case .unknown: .secondary }
    }

    private func symbol(_ tone: TelemetryTone) -> String {
        switch tone {
        case .ok: "checkmark.circle.fill"
        case .waiting: "clock.fill"
        case .disconnected: "xmark.circle.fill"
        case .unknown: "questionmark.circle"
        }
    }
}
