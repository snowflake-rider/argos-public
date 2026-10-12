#include "policy.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

/* Builds an argosctl status envelope for a pi0805-like device. */
/* The stream owns GPS, UWB, LoRa and radar; "gps" and "publisher" name the same unit. */
static cJSON *status(const char *gps_service, const char *gps, const char *uwb,
                     const char *radar_state, const char *lora) {
    char json[2048];
    snprintf(json, sizeof json,
             "{\"data\":{\"services\":{"
             "\"gpsd\":{\"unit\":\"argos-gpsd.service\",\"required\":true,\"active_state\":"
             "\"active\",\"unit_file_state\":\"disabled\"},"
             "\"gps\":{\"unit\":\"argos-jetstream.service\",\"required\":true,\"active_state\":\"%"
             "s\",\"unit_file_state\":\"enabled\"},"
             "\"publisher\":{\"unit\":\"argos-jetstream.service\",\"required\":true,\"active_"
             "state\":\"%s\",\"unit_file_state\":\"enabled\"}},"
             "\"sensors\":{\"gps\":{\"state\":\"no_fix\",\"freshness\":\"%s\"},\"uwb\":{\"state\":"
             "\"available\",\"freshness\":\"%s\"},"
             "\"radar\":{\"state\":\"%s\",\"freshness\":\"fresh\"},\"lora\":{\"state\":"
             "\"available\",\"freshness\":\"%s\"}}}}",
             gps_service, gps_service, gps, uwb, radar_state, lora);
    cJSON *parsed = cJSON_Parse(json);
    assert(parsed);
    return parsed;
}

static int decide(cJSON *state, int64_t now, bool usb, wd_action *out, const char *gps_service,
                  const char *lora_service, const char *gps, const char *uwb, const char *radar,
                  const char *lora) {
    (void)lora_service;
    cJSON *snapshot = status(gps_service, gps, uwb, radar, lora);
    int count = wd_decide(snapshot, state, now, usb, out, WD_MAX_ACTIONS);
    cJSON_Delete(snapshot);
    return count;
}

int main(void) {
    wd_action a[WD_MAX_ACTIONS];
    const int64_t minute = 60000;
    cJSON *state = cJSON_CreateObject();

    /* Healthy, including indoor no-fix GPS. */
    for (int i = 0; i < 3; i++)
        assert(decide(state, i * minute, true, a, "active", "inactive", "fresh", "fresh", "ok",
                      "fresh") == 0);
    assert(cJSON_GetArraySize(state) == 0);

    /* Stale UWB: USB power cycle then reader restart on the second consecutive
     * check, then 5, 15 and 60 minute waits. */
    assert(decide(state, 0, true, a, "active", "active", "fresh", "stale", "ok", "fresh") == 0);
    assert(decide(state, minute, true, a, "active", "active", "fresh", "stale", "ok", "fresh") ==
           2);
    assert(a[0].kind == WD_USB_POWER && strstr(a[0].reason, "attempt 1"));
    assert(a[1].kind == WD_RESTART && !strcmp(a[1].unit, "argos-jetstream.service"));
    assert(decide(state, 5 * minute, true, a, "active", "active", "fresh", "stale", "ok",
                  "fresh") == 0);
    assert(decide(state, 6 * minute, true, a, "active", "active", "fresh", "stale", "ok",
                  "fresh") == 2);
    assert(decide(state, 20 * minute, true, a, "active", "active", "fresh", "stale", "ok",
                  "fresh") == 0);
    assert(decide(state, 21 * minute, true, a, "active", "active", "fresh", "stale", "ok",
                  "fresh") == 2);
    assert(decide(state, 80 * minute, true, a, "active", "active", "fresh", "stale", "ok",
                  "fresh") == 0);
    assert(decide(state, 81 * minute, true, a, "active", "active", "fresh", "stale", "ok",
                  "fresh") == 2);
    /* A reboot resets the monotonic clock and must not block recovery. */
    assert(decide(state, minute, true, a, "active", "active", "fresh", "stale", "ok", "fresh") ==
           2);
    /* Recovery clears the history. */
    assert(decide(state, 2 * minute, true, a, "active", "active", "fresh", "fresh", "ok",
                  "fresh") == 0);
    assert(cJSON_GetArraySize(state) == 0);

    /* No USB power control, or a peer that is off: UWB is left alone, and a
     * stale LoRa peer alone is not a fault of this Pi. */
    for (int i = 0; i < 3; i++)
        assert(decide(state, i * minute, false, a, "active", "active", "fresh", "stale", "ok",
                      "fresh") == 0);
    for (int i = 0; i < 3; i++)
        assert(decide(state, i * minute, true, a, "active", "active", "fresh", "stale", "ok",
                      "stale") == 0);
    cJSON_Delete(state);
    state = cJSON_CreateObject();

    /* Stale GPS restarts the sensor stream first, then GPSD. */
    assert(decide(state, 0, true, a, "active", "inactive", "stale", "fresh", "ok", "fresh") == 0);
    assert(decide(state, minute, true, a, "active", "inactive", "stale", "fresh", "ok", "fresh") ==
           1);
    assert(!strcmp(a[0].unit, "argos-jetstream.service"));
    assert(decide(state, 7 * minute, true, a, "active", "inactive", "stale", "fresh", "ok",
                  "fresh") == 1);
    assert(!strcmp(a[0].unit, "argos-gpsd.service"));
    cJSON_Delete(state);
    state = cJSON_CreateObject();

    /* A stopped stream is restarted once, though two entries name it; its
     * sensors are not judged, and a brief auto-restart gap (one check) is ignored. */
    assert(decide(state, 0, true, a, "inactive", "inactive", "stale", "stale", "ok", "fresh") == 0);
    assert(decide(state, minute, true, a, "active", "inactive", "fresh", "fresh", "ok", "fresh") ==
           0);
    assert(decide(state, 2 * minute, true, a, "failed", "inactive", "stale", "stale", "ok",
                  "fresh") == 0);
    assert(decide(state, 3 * minute, true, a, "failed", "inactive", "stale", "stale", "ok",
                  "fresh") == 1);
    assert(a[0].kind == WD_RESTART && !strcmp(a[0].unit, "argos-jetstream.service"));
    cJSON_Delete(state);
    state = cJSON_CreateObject();

    /* The optional radar reconnects inside the stream; it never restarts it. */
    const char *radar_states[] = {"disconnected", "radar_missing", "disabled", "unavailable"};
    for (int i = 0; i < 4; i++)
        assert(decide(state, (10 + i) * minute, true, a, "active", "inactive", "fresh", "fresh",
                      radar_states[i], "fresh") == 0);

    /* Malformed snapshots and unsafe unit names never produce actions. */
    cJSON *broken = cJSON_Parse("{\"data\":{}}");
    assert(wd_decide(broken, state, 0, true, a, WD_MAX_ACTIONS) == -1);
    cJSON_Delete(broken);
    broken = cJSON_Parse(
        "{\"data\":{\"services\":{\"gps\":{\"unit\":\"x; reboot.service\",\"required\":true,"
        "\"active_state\":\"failed\"}},\"sensors\":{}}}");
    assert(wd_decide(broken, state, 0, true, a, WD_MAX_ACTIONS) == 0);
    assert(wd_decide(broken, state, minute, true, a, WD_MAX_ACTIONS) == 0);
    cJSON_Delete(broken);
    cJSON_Delete(state);
    puts("argos-watchdog: service, stale-sensor, backoff, reboot, peer-gating, optional-radar and "
         "unsafe-input policy passed.");
    return 0;
}
