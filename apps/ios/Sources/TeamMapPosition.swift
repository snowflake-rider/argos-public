import CoreLocation

struct TeamMapRider: Identifiable {
    let id: String
    let name: String
    let coordinate: CLLocationCoordinate2D?
    let range: Double?
    /// Distance from this rider: the UWB range, or the GPS separation without one.
    let distance: Double?
    let usesUWBPosition: Bool

    init(member: TeamMember, localPi: CLLocationCoordinate2D?, localPhone: CLLocationCoordinate2D? = nil,
         receivedAt: Date, now: Date) {
        id = member.id
        name = member.name
        range = member.uwb?.distance(receivedAt: receivedAt, now: now)
        let gps = member.coordinate(receivedAt: receivedAt, now: now)
        if let gps, let localPi, CLLocationCoordinate2DIsValid(localPi), let range,
           let estimate = TeamMapGeometry.position(from: localPi, toward: gps, distance: range) {
            coordinate = estimate
            usesUWBPosition = true
        } else {
            coordinate = gps
            usesUWBPosition = false
        }
        let local = [localPi, localPhone].compactMap { $0 }.first(where: CLLocationCoordinate2DIsValid)
        if let range {
            distance = range
        } else if let gps, let local {
            distance = CLLocation(latitude: local.latitude, longitude: local.longitude)
                .distance(from: CLLocation(latitude: gps.latitude, longitude: gps.longitude))
        } else {
            distance = nil
        }
    }

    var distanceText: String? {
        if let range { return String(format: "%.1f m", range) }
        guard let distance else { return nil }
        return distance < 1000 ? String(format: "%.0f m", distance) : String(format: "%.1f km", distance / 1000)
    }

    var accessibilityStatus: String {
        let position = coordinate == nil ? "Position unavailable" : usesUWBPosition ? "Approximate GPS and UWB position" : "GPS position"
        if let range { return position + String(format: ", UWB distance %.1f meters", range) }
        guard let distance else { return position }
        return position + String(format: ", GPS distance %.0f meters", distance)
    }
}

enum TeamMapGeometry {
    private static let earthRadius = 6_371_008.8

    static func bearing(from origin: CLLocationCoordinate2D, to target: CLLocationCoordinate2D) -> Double? {
        guard CLLocationCoordinate2DIsValid(origin), CLLocationCoordinate2DIsValid(target) else { return nil }
        let lat1 = origin.latitude * .pi / 180
        let lat2 = target.latitude * .pi / 180
        let longitude = (target.longitude - origin.longitude) * .pi / 180
        let x = cos(lat1) * sin(lat2) - sin(lat1) * cos(lat2) * cos(longitude)
        let y = sin(longitude) * cos(lat2)
        guard hypot(x, y) > 1e-12 else { return nil }
        return atan2(y, x) * 180 / .pi
    }

    static func position(from origin: CLLocationCoordinate2D, toward gps: CLLocationCoordinate2D,
                         distance: Double) -> CLLocationCoordinate2D? {
        guard CLLocationCoordinate2DIsValid(origin), CLLocationCoordinate2DIsValid(gps),
              distance.isFinite, distance >= 0 else { return nil }
        if distance == 0 { return origin }
        let separation = CLLocation(latitude: origin.latitude, longitude: origin.longitude)
            .distance(from: CLLocation(latitude: gps.latitude, longitude: gps.longitude))
        // Nearby GPS fixes cannot provide a stable bearing for a range estimate.
        guard separation >= 5, let bearing = bearing(from: origin, to: gps) else { return nil }
        let direction = bearing * .pi / 180
        let latitude = origin.latitude * .pi / 180
        let arc = distance / earthRadius
        let sine = sin(latitude) * cos(arc) + cos(latitude) * sin(arc) * cos(direction)
        let targetLatitude = asin(min(1, max(-1, sine)))
        let targetLongitude = origin.longitude * .pi / 180 + atan2(
            sin(direction) * sin(arc) * cos(latitude), cos(arc) - sin(latitude) * sin(targetLatitude))
        let degrees = targetLongitude * 180 / .pi
        let wrappedLongitude = ((degrees + 180).truncatingRemainder(dividingBy: 360) + 360)
            .truncatingRemainder(dividingBy: 360) - 180
        let result = CLLocationCoordinate2D(latitude: targetLatitude * 180 / .pi, longitude: wrappedLongitude)
        return CLLocationCoordinate2DIsValid(result) ? result : nil
    }
}
