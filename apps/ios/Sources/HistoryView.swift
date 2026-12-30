import MapKit
import SwiftUI

struct HistoryView: View {
    @StateObject private var model: RideHistoryModel

    init(userID: String?) { self.init(service: RideHistoryClient(userID: userID)) }
    init(service: any RideHistoryService) {
        _model = StateObject(wrappedValue: RideHistoryModel(service: service))
    }

    var body: some View {
        NavigationStack {
            List {
                if model.sessions.isEmpty && !model.loading && model.error == nil {
                    ContentUnavailableView("No rides yet", systemImage: "bicycle",
                        description: Text("Finish a ride to see its route and timeline here."))
                        .listRowBackground(Color.clear)
                }
                ForEach(model.sessions) { session in
                    NavigationLink(value: session) {
                        VStack(alignment: .leading, spacing: 8) {
                            Text(session.start, format: .dateTime.month(.abbreviated).day().year())
                                .font(.headline)
                            Text(timeRange(session)).font(.subheadline).monospacedDigit()
                            HStack(spacing: 6) {
                                Image(systemName: "bicycle")
                                Text(session.synthetic ? "Includes simulated data" : "Completed ride")
                                if let end = session.end {
                                    Text("· " + Self.duration(end.timeIntervalSince(session.start)))
                                }
                            }
                            .font(.caption).foregroundStyle(ArgosStyle.secondary)
                        }
                        .padding(.vertical, 8)
                    }
                    .accessibilityIdentifier("historyRide-" + session.id)
                    .listRowBackground(Color.white.opacity(0.05))
                }
                if let error = model.error {
                    VStack(alignment: .leading, spacing: 8) {
                        Text(error).font(.subheadline).foregroundStyle(ArgosStyle.secondary)
                        Button("Try again") { Task { await model.load() } }
                            .tint(.cyan)
                    }.listRowBackground(Color.clear)
                }
                if model.more {
                    Button("Load more rides") { Task { await model.load(refresh: false) } }
                        .disabled(model.loading).tint(.cyan)
                        .listRowBackground(Color.clear)
                }
                if model.loading {
                    HStack { Spacer(); ProgressView("Loading rides…"); Spacer() }
                        .listRowBackground(Color.clear)
                }
            }
            .scrollContentBackground(.hidden)
            .background(ArgosStyle.background)
            .navigationTitle("History")
            .accessibilityIdentifier("historyScreen")
            .refreshable { await model.load() }
            .task { await model.load() }
            .navigationDestination(for: HistorySession.self) { session in
                HistoryRideView(session: session, service: model.service)
            }
        }
    }

    private func timeRange(_ session: HistorySession) -> String {
        Self.clock(session.start) + " – " + (session.end.map(Self.clock) ?? "—")
    }
    static func clock(_ date: Date) -> String {
        clockFormatter.string(from: date)
    }
    private static let clockFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = .autoupdatingCurrent
        formatter.dateFormat = "HH:mm:ss"
        return formatter
    }()
    static func duration(_ seconds: Double) -> String {
        let value = Int(max(0, seconds))
        return value >= 3600 ? String(format: "%d:%02d:%02d", value / 3600, value / 60 % 60, value % 60)
            : String(format: "%02d:%02d", value / 60, value % 60)
    }
}

struct HistoryRideView: View {
    let session: HistorySession
    @StateObject private var model: HistoryDetailModel
    @State private var elapsed = 0.0
    @State private var camera: MapCameraPosition = .automatic

    init(session: HistorySession, service: any RideHistoryService) {
        self.session = session
        _model = StateObject(wrappedValue: HistoryDetailModel(service: service, sessionID: session.id))
    }

    var body: some View {
        Group {
            if let track = model.track {
                GeometryReader { size in
                    if size.size.width > size.size.height {
                        HStack(spacing: 0) {
                            routeMap(track)
                            ScrollView { playback(track) }.frame(width: 260)
                        }
                    } else {
                        VStack(spacing: 0) {
                            routeMap(track)
                            playback(track)
                        }
                    }
                }
            } else if let error = model.error {
                ContentUnavailableView {
                    Label("Ride unavailable", systemImage: "map")
                } description: { Text(error) } actions: {
                    Button("Try again") { Task { await model.load() } }.tint(.cyan)
                }
            } else { ProgressView("Loading route…").frame(maxWidth: .infinity, maxHeight: .infinity) }
        }
        .background(ArgosStyle.background)
        .navigationTitle(session.start.formatted(.dateTime.month(.abbreviated).day()))
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if let track = model.track {
                Button { fit(track) } label: { Image(systemName: "arrow.up.left.and.arrow.down.right") }
                    .accessibilityLabel("Show entire ride").accessibilityIdentifier("historyFitRoute")
            }
        }
        .task { await model.load(); if let track = model.track { fit(track) } }
    }

    private func fit(_ track: HistoryTrack) {
        if let rect = RideRouteGeometry.bounds(for: track.segments.map(\.coordinates)) { camera = .rect(rect) }
    }

    private func routeMap(_ track: HistoryTrack) -> some View {
        Map(position: $camera) {
            ForEach(track.segments) { segment in
                if segment.points.count > 1 {
                    MapPolyline(coordinates: segment.coordinates)
                        .stroke(.black.opacity(0.8), style: StrokeStyle(lineWidth: 9, lineCap: .round, lineJoin: .round))
                    MapPolyline(coordinates: segment.coordinates)
                        .stroke(.cyan.opacity(0.85), style: StrokeStyle(lineWidth: 5, lineCap: .round, lineJoin: .round))
                }
            }
            if let start = track.points.first?.coordinate {
                Annotation("Start", coordinate: start, anchor: .bottomTrailing) {
                    flag("flag.fill", color: .green)
                }.annotationTitles(.hidden)
            }
            if let end = track.points.last?.coordinate {
                Annotation("End", coordinate: end, anchor: .bottomLeading) {
                    flag("flag.checkered", color: .black)
                }.annotationTitles(.hidden)
            }
            if let position = track.position(at: elapsed) {
                Annotation("Playback position", coordinate: position.coordinate) {
                    Circle().fill(.cyan.opacity(0.22)).frame(width: 42, height: 42)
                        .overlay(Circle().fill(.cyan).frame(width: 18, height: 18)
                            .overlay(Circle().stroke(.white, lineWidth: 3)))
                        .shadow(color: .black.opacity(0.45), radius: 5)
                        .accessibilityLabel("Playback position")
                        .accessibilityValue(String(format: "%.6f, %.6f", position.coordinate.latitude, position.coordinate.longitude))
                        .accessibilityIdentifier("historyPlaybackPosition")
                }.annotationTitles(.hidden)
            }
        }
        .mapStyle(.standard(elevation: .flat))
        .mapControls { MapCompass(); MapScaleView() }
        .accessibilityIdentifier("historyRouteMap")
        .overlay(alignment: .topLeading) {
            VStack(alignment: .leading, spacing: 4) {
                if track.synthetic {
                    Label("Includes simulated data", systemImage: "testtube.2")
                        .accessibilityIdentifier("historySimulation")
                }
                HStack(spacing: 8) {
                    Text(track.source == "iphone" ? "iPhone GPS" : "Pi GPS")
                    Text(String(format: "· %.2f km", track.distanceMeters / 1000))
                }
            }
            .font(.caption.weight(.semibold)).padding(10)
            .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 16)).padding(12)
        }
        .overlay {
            if track.points.isEmpty {
                ContentUnavailableView("No GPS points", systemImage: "location.slash",
                    description: Text("This session has no recorded route yet."))
                    .background(.ultraThinMaterial)
            }
        }
    }

    private func flag(_ symbol: String, color: Color) -> some View {
        Image(systemName: symbol).font(.caption.bold()).foregroundStyle(.white)
            .padding(7).background(color, in: Circle())
            .overlay(Circle().stroke(.white, lineWidth: 2)).shadow(radius: 2)
    }

    private func playback(_ track: HistoryTrack) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                Text(HistoryView.clock(track.session.start.addingTimeInterval(elapsed)))
                    .font(.title2.weight(.semibold)).monospacedDigit()
                    .accessibilityIdentifier("historySelectedTime")
                Spacer()
                if track.isPaused(at: elapsed) {
                    Text("Paused").foregroundStyle(.orange).font(.caption)
                } else if let point = track.position(at: elapsed) {
                    if let speed = point.speedKmh {
                        Text(String(format: "%.1f km/h", speed)).font(.caption).monospacedDigit()
                    }
                } else { Text("No GPS at this time").font(.caption).foregroundStyle(ArgosStyle.secondary) }
            }
            Slider(value: $elapsed, in: 0...(track.duration > 0 ? track.duration : 1))
                .tint(.cyan).disabled(track.duration <= 0 || track.points.isEmpty)
                .accessibilityLabel("Ride time")
                .accessibilityValue(HistoryView.clock(track.session.start.addingTimeInterval(elapsed)))
                .accessibilityIdentifier("historyTimeline")
            HStack {
                Button { elapsed = 0 } label: {
                    VStack(alignment: .leading, spacing: 3) {
                        Text("START").font(.caption2).foregroundStyle(ArgosStyle.secondary)
                        Text(HistoryView.clock(track.session.start)).font(.caption).monospacedDigit()
                    }.frame(minHeight: 44, alignment: .leading)
                }
                .buttonStyle(.plain).accessibilityLabel("Jump to ride start")
                .accessibilityValue(HistoryView.clock(track.session.start))
                .accessibilityIdentifier("historyJumpToStart")
                Spacer()
                Button { elapsed = track.duration } label: {
                    VStack(alignment: .trailing, spacing: 3) {
                        Text("END").font(.caption2).foregroundStyle(ArgosStyle.secondary)
                        Text(HistoryView.clock(track.end)).font(.caption).monospacedDigit()
                    }.frame(minHeight: 44, alignment: .trailing)
                }
                .buttonStyle(.plain).accessibilityLabel("Jump to ride end")
                .accessibilityValue(HistoryView.clock(track.end))
                .accessibilityIdentifier("historyJumpToEnd")
            }
            Text("Drag the timeline to explore your ride")
                .font(.caption).foregroundStyle(ArgosStyle.secondary)
        }
        .padding(18)
        .background(ArgosStyle.background)
    }
}
