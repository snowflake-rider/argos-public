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

static int decide(cJSON *state, int64_t now, wd_action *out, const char *gps_service,
                  const char *lora_service, const char *gps, const char *uwb, const char *radar,
                  const char *lora) {
    (void)lora_service;
    cJSON *snapshot = status(gps_service, gps, uwb, radar, lora);
    int count = wd_decide(snapshot, state, now, out, WD_MAX_ACTIONS);
    cJSON_Delete(snapshot);
    return count;
}

int main(void) {
    wd_action a[WD_MAX_ACTIONS];
    const int64_t minute = 60000;
    cJSON *state = cJSON_CreateObject();

    /* Healthy, including indoor no-fix GPS. */
    for (int i = 0; i < 3; i++)
        assert(decide(state, i * minute, a, "active", "inactive", "fresh", "fresh", "ok",
                      "fresh") == 0);
    assert(cJSON_GetArraySize(state) == 0);

    /* UWB is optional: stale ranges never cause an action, whether or not the
     * LoRa peer is alive, and a stale LoRa peer alone is not a fault of this Pi. */
    for (int i = 0; i < 3; i++)
        assert(decide(state, i * minute, a, "active", "active", "fresh", "stale", "ok",
                      "fresh") == 0);
    for (int i = 0; i < 3; i++)
        assert(decide(state, i * minute, a, "active", "active", "fresh", "stale", "ok",
                      "stale") == 0);
    assert(cJSON_GetArraySize(state) == 0);

    /* Stale GPS restarts the sensor stream on the second consecutive check,
     * then GPSD after the 5 minute wait; later attempts wait 15 and 60 minutes. */
    assert(decide(state, 0, a, "active", "inactive", "stale", "fresh", "ok", "fresh") == 0);
    assert(decide(state, minute, a, "active", "inactive", "stale", "fresh", "ok", "fresh") ==
           1);
    assert(!strcmp(a[0].unit, "argos-jetstream.service") && strstr(a[0].reason, "attempt 1"));
    assert(decide(state, 5 * minute, a, "active", "inactive", "stale", "fresh", "ok",
                  "fresh") == 0);
    assert(decide(state, 6 * minute, a, "active", "inactive", "stale", "fresh", "ok",
                  "fresh") == 1);
    assert(!strcmp(a[0].unit, "argos-gpsd.service"));
    assert(decide(state, 20 * minute, a, "active", "inactive", "stale", "fresh", "ok",
                  "fresh") == 0);
    assert(decide(state, 21 * minute, a, "active", "inactive", "stale", "fresh", "ok",
                  "fresh") == 1);
    assert(decide(state, 80 * minute, a, "active", "inactive", "stale", "fresh", "ok",
                  "fresh") == 0);
    assert(decide(state, 81 * minute, a, "active", "inactive", "stale", "fresh", "ok",
                  "fresh") == 1);
    /* A reboot resets the monotonic clock and must not block recovery. */
    assert(decide(state, minute, a, "active", "inactive", "stale", "fresh", "ok", "fresh") ==
           1);
    /* Recovery clears the history. */
    assert(decide(state, 2 * minute, a, "active", "inactive", "fresh", "fresh", "ok",
                  "fresh") == 0);
    assert(cJSON_GetArraySize(state) == 0);
    cJSON_Delete(state);
    state = cJSON_CreateObject();

    /* A stopped stream is restarted once, though two entries name it; its
     * sensors are not judged, and a brief auto-restart gap (one check) is ignored. */
    assert(decide(state, 0, a, "inactive", "inactive", "stale", "stale", "ok", "fresh") == 0);
    assert(decide(state, minute, a, "active", "inactive", "fresh", "fresh", "ok", "fresh") ==
           0);
    assert(decide(state, 2 * minute, a, "failed", "inactive", "stale", "stale", "ok",
                  "fresh") == 0);
    assert(decide(state, 3 * minute, a, "failed", "inactive", "stale", "stale", "ok",
                  "fresh") == 1);
    assert(!strcmp(a[0].unit, "argos-jetstream.service"));
    cJSON_Delete(state);
    state = cJSON_CreateObject();

    /* The optional radar reconnects inside the stream; it never restarts it. */
    const char *radar_states[] = {"disconnected", "radar_missing", "disabled", "unavailable"};
    for (int i = 0; i < 4; i++)
        assert(decide(state, (10 + i) * minute, a, "active", "inactive", "fresh", "fresh",
                      radar_states[i], "fresh") == 0);

    /* Malformed snapshots and unsafe unit names never produce actions. */
    cJSON *broken = cJSON_Parse("{\"data\":{}}");
    assert(wd_decide(broken, state, 0, a, WD_MAX_ACTIONS) == -1);
    cJSON_Delete(broken);
    broken = cJSON_Parse(
        "{\"data\":{\"services\":{\"gps\":{\"unit\":\"x; reboot.service\",\"required\":true,"
        "\"active_state\":\"failed\"}},\"sensors\":{}}}");
    assert(wd_decide(broken, state, 0, a, WD_MAX_ACTIONS) == 0);
    assert(wd_decide(broken, state, minute, a, WD_MAX_ACTIONS) == 0);
    cJSON_Delete(broken);
    cJSON_Delete(state);
    puts("argos-watchdog: service, stale-GPS, backoff, reboot, optional-UWB, optional-radar and "
         "unsafe-input policy passed.");
    return 0;
}
