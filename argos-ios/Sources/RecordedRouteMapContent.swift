import SwiftUI
import MapKit

/// The ride already ridden: a cyan trail with start and end flags.
struct RecordedRouteMapContent: MapContent {
    let metrics: RideMetrics
    let showsEnd: Bool

    var body: some MapContent {
        ForEach(Array(metrics.segments.enumerated()), id: \.offset) { _, segment in
            if segment.count > 1 {
                MapPolyline(coordinates: segment)
                    .stroke(.black.opacity(0.8), style: StrokeStyle(lineWidth: 10, lineCap: .round, lineJoin: .round))
                MapPolyline(coordinates: segment)
                    .stroke(.cyan, style: StrokeStyle(lineWidth: 6, lineCap: .round, lineJoin: .round))
            }
        }
        if let start = metrics.segments.first?.first {
            Annotation("Ride start", coordinate: start, anchor: .bottomTrailing) {
                Image(systemName: "flag.fill")
                    .font(.caption.bold()).foregroundStyle(.white)
                    .padding(8).background(.green, in: Circle())
                    .overlay(Circle().stroke(.white, lineWidth: 2))
                    .shadow(radius: 3)
                    .accessibilityLabel("Recorded route start")
                    .accessibilityIdentifier("recordedRouteStart")
            }
            .annotationTitles(.hidden)
        }
        if showsEnd, let end = metrics.segments.last?.last {
            Annotation("Ride end", coordinate: end, anchor: .bottomLeading) {
                Image(systemName: "flag.checkered")
                    .font(.caption.bold()).foregroundStyle(.white)
                    .padding(8).background(.black, in: Circle())
                    .overlay(Circle().stroke(.white, lineWidth: 2))
                    .shadow(radius: 3)
                    .accessibilityLabel("Recorded route end")
                    .accessibilityIdentifier("recordedRouteEnd")
            }
            .annotationTitles(.hidden)
        }
    }
}
