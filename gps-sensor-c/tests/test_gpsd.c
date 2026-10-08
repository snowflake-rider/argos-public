#include "gpsd_reader.h"
#ifdef ARGOS_WITH_GPSD
#include <gps.h>
#endif
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

static struct gps_data_t decode(const char *json)
{
    struct gps_data_t report;
    memset(&report, 0, sizeof report);
    gps_clear_fix(&report.fix);
    assert(gps_unpack(json, &report) == 0);
    return report;
}

int main(void)
{
    gps_data_point point;
    struct gps_data_t report = decode("{\"class\":\"TPV\",\"device\":\"/dev/test\",\"mode\":3,"
        "\"status\":3,\"time\":\"2026-10-08T12:35:19.250Z\",\"lat\":48.1173,\"lon\":11.51666667,"
        "\"altMSL\":545.4,\"altHAE\":592.3,\"speed\":2.5,\"track\":84.4}");
    gpsd_point_from_report(&report, &point);
    assert(point.position_valid && point.altitude_valid && point.datetime_valid);
    assert(point.fix_quality == 4 && point.speed_kmh == 9.0);
    assert(point.altitude_m == 545.4 && point.latitude_deg == 48.1173);
    assert(point.year == 2026 && point.month == 10 && point.day == 8);
    assert(point.hour == 12 && point.minute == 35 && point.second == 19.25);

    const int status[] = {STATUS_GPS, STATUS_DGPS, STATUS_PPS_FIX, STATUS_RTK_FIX,
                         STATUS_RTK_FLT, STATUS_DR, STATUS_SIM, STATUS_UNK};
    const int quality[] = {1, 2, 3, 4, 5, 6, 8, 0};
    for (size_t i = 0; i < sizeof status / sizeof *status; ++i) {
        report.fix.status = status[i];
        gpsd_point_from_report(&report, &point);
        assert(point.fix_quality == quality[i]);
    }

    report.fix.mode = MODE_2D;
    report.fix.latitude = 0;
    report.fix.longitude = 0;
    report.fix.speed = 0;
    gpsd_point_from_report(&report, &point);
    assert(point.position_valid && !point.altitude_valid && point.speed_valid && point.speed_kmh == 0);
    report.fix.mode = MODE_NO_FIX;
    gpsd_point_from_report(&report, &point);
    assert(!point.position_valid && !point.speed_valid && !point.datetime_valid);

    report.fix.mode = MODE_3D;
    const double bad[] = {NAN, INFINITY, -INFINITY, 91};
    for (size_t i = 0; i < sizeof bad / sizeof *bad; ++i) {
        report.fix.latitude = bad[i];
        gpsd_point_from_report(&report, &point);
        assert(!point.position_valid);
    }
    report = decode("{\"class\":\"TPV\",\"mode\":3,\"lat\":1,\"lon\":2,\"altHAE\":123}");
    gpsd_point_from_report(&report, &point);
    assert(point.position_valid && !point.altitude_valid && !point.speed_valid && !point.datetime_valid);
    report = decode("{\"class\":\"TPV\",\"mode\":3}");
    gpsd_point_from_report(&report, &point);
    assert(!point.position_valid); /* omitted coordinates never inherited */

    const char *body = "GNGGA,123519,4807.038,N,01131.000,E,4,08,0.9,545.4,M,46.9,M,,";
    unsigned char checksum = 0;
    for (const char *p = body; *p; ++p) checksum ^= (unsigned char)*p;
    char sentence[128];
    snprintf(sentence, sizeof sentence, "$%s*%02X", body, checksum);
    assert(parse_gga_sentence(sentence, &point) == 0);
    assert(point.fix_quality == 4 && point.satellites_used == 8 && point.hdop == 0.9);
    assert(point.hour == 12 && point.minute == 35 && point.second == 19);
    sentence[strlen(sentence) - 1] = 'Z';
    assert(parse_gga_sentence(sentence, &point) == -1);
    puts("PASS: C libgps decode, units, altitude datum, UTC fractions, 8 quality mappings,"
         " 2D/3D/no-fix, zero/nonfinite/missing values, GGA diagnostics and checksum");
    return 0;
}
