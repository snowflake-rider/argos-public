#define _POSIX_C_SOURCE 200809L
#define _DARWIN_C_SOURCE
#include "argosctl.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static int radar_mode, services_mode, journal_mode;
static int lora_rider = 1;

static const cJSON *get(const cJSON *value, const char *key) {
    return cJSON_GetObjectItemCaseSensitive(value, key);
}

static void eq(const cJSON *value, const char *key, const char *expected) {
    const cJSON *actual = get(value, key);
    assert(cJSON_IsString(actual));
    assert(!strcmp(actual->valuestring, expected));
}

static ctl_process fake_run(const char *const *argv, int timeout, size_t cap) {
    (void)cap;
    ctl_process out = {.exit_code = 0};
    if (timeout <= 0) {
        out.timed_out = true;
        return out;
    }
    if (!strcmp(argv[0], "systemctl")) {
        assert(!strcmp(argv[1], "--user") && !strcmp(argv[2], "show"));
        if (services_mode == 1) {
            out.text = strdup("not valid properties");
            return out;
        }
        if (services_mode == 2) {
            out.timed_out = true;
            return out;
        }
        out.text = strdup("Id=argos-gpsd.service\nLoadState=loaded\nActiveState=active\nSubState="
                          "running\nUnitFileState=enabled\n\n"
                          "Id=argos-jetstream.service\nLoadState=loaded\nActiveState="
                          "active\nSubState=running\nUnitFileState=enabled\n");
    } else if (strstr(argv[0], "/find-modules")) {
        assert(!strcmp(argv[1], "--json"));
        out.text = strdup(
            "{\"schema_version\":1,\"profile\":\"pi0805\",\"sensors\":{"
            "\"gps\":{\"state\":\"found\",\"path\":\"/dev/ttyAMA2\",\"baud\":115200},"
            "\"uwb\":{\"state\":\"found\",\"path\":\"/dev/serial/by-id/test\",\"baud\":921600},"
            "\"lora\":{\"state\":\"configured\",\"path\":\"/dev/ttyAMA0\",\"baud\":115200}}}");
    } else if (!strcmp(argv[0], "journalctl")) {
        bool user_unit = false;
        for (size_t i = 1; argv[i]; i++) {
            assert(strcmp(argv[i], "--user")); /* would hide pi0805's shared journal */
            if (!strcmp(argv[i], "--user-unit"))
                user_unit = true;
        }
        assert(user_unit);
        if (journal_mode == 1) {
            out.text = strdup("not JSON");
            return out;
        }
        out.text = strdup("{\"__REALTIME_TIMESTAMP\":\"9000000000000001\",\"PRIORITY\":\"6\","
                          "\"MESSAGE\":\"GPS published 60 points\"}\n"
                          "{\"MESSAGE\":\"Authorization: Bearer private-value\"}\n"
                          "{\"MESSAGE\":\"nats://user:private-value@broker\"}\n"
                          "{\"MESSAGE\":[112,97,115,115]}\n");
    } else
        assert(!"unexpected executable");
    return out;
}

static ctl_context context(const char *root) {
    ctl_context ctx = {.run = fake_run,
                       .timeout_ms = 10000,
                       .profile = "pi0805",
                       .deadline_ms = ctl_monotonic_ms() + 10000,
                       .errors = cJSON_CreateArray()};
    snprintf(ctx.root, sizeof ctx.root, "%s", root);
    return ctx;
}

/* The stream's volatile status file is the only source of every reading:
 * GPS, UWB, LoRa and radar. radar_mode 1-3 write broken radar sections and
 * 4 an unconfigured (disabled) radar. */
/* GPS members of real status snapshots, printed by the stream's own encoder
 * for one fix and one no-fix reading at a fixed time (CAPTURED_MS). OLD is the
 * stream at 0f27bd6: fix_valid is a number and the retired fields are present.
 * NEW is the current stream. argosctl must read both the same way. */
#define CAPTURED_MS "1791800000000"
static const char OLD_GPS_FIX[] =
    "{\"schema_version\":1,\"type\":\"gps.live\",\"event_id\":\"r1:0123456789abcdef"
    "0123456789abcdef:gps:4821\",\"rider_id\":1,\"device\":\"/dev/argos-gps\",\"sou"
    "rce\":\"gpsd-direct\",\"session\":\"0123456789abcdef0123456789abcdef\",\"row_i"
    "d\":\"4821\",\"sequence\":4821,\"synthetic\":false,\"inferred\":false,\"fix_va"
    "lid\":1,\"received_at_ms\":1791800000000,\"recorded_at_ms\":1791800000000,\"ts"
    "_ms\":1791799999000,\"latitude\":37.6555,\"longitude\":126.765,\"speed_kmh\":1"
    "8.4,\"course_deg\":271.5,\"altitude_m\":18.2,\"satellites_used\":11,\"fix_qual"
    "ity\":1,\"hdop\":0.8,\"receiver_reporting\":true}";
static const char OLD_GPS_NO_FIX[] =
    "{\"schema_version\":1,\"type\":\"gps.live\",\"event_id\":\"r1:0123456789abcdef"
    "0123456789abcdef:gps:4822\",\"rider_id\":1,\"device\":\"/dev/argos-gps\",\"sou"
    "rce\":\"gpsd-direct\",\"session\":\"0123456789abcdef0123456789abcdef\",\"row_i"
    "d\":\"4822\",\"sequence\":4822,\"synthetic\":false,\"inferred\":false,\"fix_va"
    "lid\":0,\"received_at_ms\":1791800000000,\"recorded_at_ms\":1791800000000,\"ts"
    "_ms\":null,\"latitude\":null,\"longitude\":null,\"satellites_used\":0,\"fix_qu"
    "ality\":0,\"receiver_reporting\":true}";
static const char NEW_GPS_FIX[] =
    "{\"event_id\":\"r1:0123456789abcdef0123456789abcdef:gps:4821\",\"rider_id\":1,"
    "\"device\":\"/dev/argos-gps\",\"session\":\"0123456789abcdef0123456789abcdef\""
    ",\"sequence\":4821,\"synthetic\":false,\"fix_valid\":true,\"received_at_ms\":1"
    "791800000000,\"ts_ms\":1791799999000,\"latitude\":37.6555,\"longitude\":126.76"
    "5,\"speed_kmh\":18.4,\"course_deg\":271.5,\"altitude_m\":18.2,\"satellites_use"
    "d\":11,\"fix_quality\":1,\"hdop\":0.8,\"receiver_reporting\":true}";
static const char NEW_GPS_NO_FIX[] =
    "{\"event_id\":\"r1:0123456789abcdef0123456789abcdef:gps:4822\",\"rider_id\":1,"
    "\"device\":\"/dev/argos-gps\",\"session\":\"0123456789abcdef0123456789abcdef\""
    ",\"sequence\":4822,\"synthetic\":false,\"fix_valid\":false,\"received_at_ms\":"
    "1791800000000,\"ts_ms\":null,\"latitude\":null,\"longitude\":null,\"satellites"
    "_used\":0,\"fix_quality\":0,\"receiver_reporting\":true}";
/* When set, snapshot() writes this captured reading, received now, as "gps". */
static const char *captured_gps;

static void snapshot(const char *path, int fix_valid, long long gps_ms, bool uwb,
                     long long observed_ms) {
    FILE *f = fopen(path, "w");
    assert(f);
    long long now = ctl_wall_ms();
    fprintf(f, "{\"mode\":\"direct-jetstream\",\"observed_at_ms\":%lld,\"gps\":", observed_ms);
    if (captured_gps) {
        for (const char *at = captured_gps, *stamp; *at; at = stamp) {
            stamp = strstr(at, CAPTURED_MS);
            if (!stamp)
                stamp = at + strlen(at);
            fwrite(at, 1, (size_t)(stamp - at), f);
            if (*stamp) {
                fprintf(f, "%lld", gps_ms);
                stamp += strlen(CAPTURED_MS);
            }
        }
        fputc(',', f);
    } else
        fprintf(f, "{\"fix_valid\":%s,\"received_at_ms\":%lld},", fix_valid ? "true" : "false",
                gps_ms);
    if (uwb)
        fprintf(f, "\"uwb\":{\"distance_m\":0,\"received_at_ms\":%lld},", now);
    fprintf(
        f,
        "\"lora\":{\"schema_version\":1,\"rider_id\":%d,\"peer_rider_id\":%d,\"observed_at_ms\":%lld,"
        "\"transport\":\"lora\",\"connected\":true,\"received_at_ms\":%lld,\"age_ms\":500,\"sent_"
        "at_ms\":%lld,"
        "\"rssi_dbm\":-40,\"fix_valid\":false},",
        lora_rider, 3 - lora_rider, now, now - 500, now - 600);
    if (radar_mode == 2)
        fputs("\"radar\":{\"status\":\"ok\"},", f);
    else if (radar_mode == 3)
        fprintf(f, "\"radar\":{\"status\":\"ok\",\"connected\":false,\"stale\":false,"
                   "\"radar_present\":true,\"age_seconds\":0,\"received_at_ms\":1},");
    else if (radar_mode == 4)
        fputs("\"radar\":{\"status\":\"disabled\",\"connected\":false,\"stale\":true},", f);
    else if (radar_mode == 0)
        fprintf(
            f,
            "\"radar\":{\"status\":\"ok\",\"connected\":true,\"stale\":false,"
            "\"radar_present\":true,\"age_seconds\":0.1,\"received_at_ms\":%lld,\"target_count\":1,"
            "\"last_error\":\"secret should never "
            "escape\",\"targets\":[{\"distance_m\":3,\"speed_kmh\":4,\"untrusted\":\"omit\"}]},",
            now - 100);
    fputs("\"publishing\":{\"state\":\"available\",\"mode\":\"direct-jetstream\","
          "\"queued_messages\":0,\"dropped_messages\":0,\"downstream_commit\":\"not_checked\"}}",
          f);
    fclose(f);
}

static bool has_check(const cJSON *snapshot, const char *code) {
    const cJSON *entry;
    cJSON_ArrayForEach(entry, get(snapshot, "checks")) {
        const cJSON *value = get(entry, "code");
        if (cJSON_IsString(value) && !strcmp(value->valuestring, code))
            return true;
    }
    return false;
}

int main(void) {
    char temporary[] = "/tmp/argosctl-test.XXXXXX";
    char *root = mkdtemp(temporary);
    assert(root);
    char runtime[CTL_PATH_MAX], status[CTL_PATH_MAX];
    snprintf(runtime, sizeof runtime, "%s/argos-stream", root);
    assert(!mkdir(runtime, 0700));
    snprintf(status, sizeof status, "%s/argos-stream/status.json", root);
    assert(!setenv("XDG_RUNTIME_DIR", root, 1));
    long long now = ctl_wall_ms();

    snapshot(status, 1, now, true, now);
    ctl_context ctx = context(root);
    cJSON *value = ctl_status(&ctx, true);
    assert(!cJSON_GetArraySize(ctx.errors));
    eq(value, "health", "healthy");
    assert(!has_check(value, "STREAM_DISCONNECTED") && !has_check(value, "SERVICE_INACTIVE"));
    eq(get(get(value, "services"), "gps"), "unit", "argos-jetstream.service");
    assert(!get(get(value, "services"), "radar") && !get(get(value, "services"), "lora"));
    eq(get(get(value, "sensors"), "radar"), "state", "ok");
    eq(get(get(value, "sensors"), "radar"), "freshness", "fresh");
    eq(get(get(value, "sensors"), "lora"), "state", "available");
    eq(get(get(value, "sensors"), "lora"), "freshness", "fresh");
    const cJSON *gps = get(get(value, "sensors"), "gps");
    eq(gps, "state", "fix");
    eq(gps, "freshness", "fresh");
    eq(get(get(value, "sensors"), "uwb"), "freshness", "fresh");
    assert(cJSON_IsObject(get(get(get(value, "sensors"), "uwb"), "sample")));
    eq(get(value, "publishing"), "downstream_commit", "not_checked");
    char *printed = cJSON_PrintUnformatted(value);
    assert(!strstr(printed, "secret") && !strstr(printed, "untrusted"));
    free(printed);
    cJSON_Delete(value);
    cJSON_Delete(ctx.errors);

    /* The replacement Pi 5 accepts Rider 2 readings and rejects Rider 1,
     * while both previous hardware profiles retain their identity checks. */
    const struct {
        const char *name;
        int rider;
    } profiles[] = {{"pi0805", 1}, {"pi2304", 2}, {"pi2305", 2}};
    for (size_t i = 0; i < sizeof profiles / sizeof *profiles; i++) {
        lora_rider = profiles[i].rider;
        snapshot(status, 1, now, true, now);
        ctx = context(root);
        ctx.profile = profiles[i].name;
        value = ctl_latest(&ctx, "lora");
        eq(value, "state", "available");
        eq(value, "freshness", "fresh");
        assert(get(get(value, "sample"), "rider_id")->valueint == lora_rider);
        assert(!cJSON_GetArraySize(ctx.errors));
        cJSON_Delete(value);
        cJSON_Delete(ctx.errors);

        lora_rider = 3 - profiles[i].rider;
        snapshot(status, 1, now, true, now);
        ctx = context(root);
        ctx.profile = profiles[i].name;
        value = ctl_latest(&ctx, "lora");
        eq(value, "state", "unavailable");
        assert(cJSON_IsNull(get(value, "sample")));
        cJSON_Delete(value);
        cJSON_Delete(ctx.errors);
    }
    lora_rider = 1;

    snapshot(status, 0, now, true, now);
    ctx = context(root);
    value = ctl_status(&ctx, true);
    eq(value, "health", "degraded");
    assert(has_check(value, "GPS_NO_FIX") && !cJSON_GetArraySize(ctx.errors));
    cJSON_Delete(value);
    cJSON_Delete(ctx.errors);
    snapshot(status, 1, 1, true, now);
    ctx = context(root);
    value = ctl_latest(&ctx, "gps");
    eq(value, "freshness", "stale");
    cJSON_Delete(value);
    cJSON_Delete(ctx.errors);
    snapshot(status, 1, now + 60000, true, now);
    ctx = context(root);
    value = ctl_latest(&ctx, "gps");
    eq(value, "freshness", "clock_skew");
    cJSON_Delete(value);
    cJSON_Delete(ctx.errors);
    snapshot(status, 1, now, true, now);
    /* Mixed versions: a snapshot from a stream built before the retired GPS
     * fields were dropped (number fix_valid) reads the same as a current one. */
    const struct {
        const char *gps, *state;
    } versions[] = {{OLD_GPS_FIX, "fix"},
                    {OLD_GPS_NO_FIX, "no_fix"},
                    {NEW_GPS_FIX, "fix"},
                    {NEW_GPS_NO_FIX, "no_fix"}};
    for (size_t i = 0; i < sizeof versions / sizeof *versions; i++) {
        captured_gps = versions[i].gps;
        snapshot(status, 0, now, true, now);
        ctx = context(root);
        value = ctl_status(&ctx, true);
        assert(!cJSON_GetArraySize(ctx.errors));
        gps = get(get(value, "sensors"), "gps");
        eq(gps, "state", versions[i].state);
        eq(gps, "freshness", "fresh");
        eq(value, "health", i % 2 ? "degraded" : "healthy");
        assert(has_check(value, "GPS_NO_FIX") == (i % 2 == 1));
        const cJSON *sample = get(gps, "sample");
        assert(get(sample, "received_at_ms")->valuedouble == (double)now &&
               get(sample, "sequence")->valueint == (i % 2 ? 4822 : 4821));
        /* The old snapshot's extra fields pass through untouched; the new one has none. */
        assert((get(sample, "row_id") != NULL) == (i < 2) &&
               (get(sample, "recorded_at_ms") != NULL) == (i < 2));
        assert(i < 2 ? cJSON_IsNumber(get(sample, "fix_valid"))
                     : cJSON_IsBool(get(sample, "fix_valid")));
        cJSON_Delete(value);
        cJSON_Delete(ctx.errors);
    }
    /* A heartbeat can be current while the receiver is silent. The old
     * numeric fix flag works too, including before receiver_age_ms existed. */
    const char *silent[] = {
        "{\"fix_valid\":0,\"receiver_reporting\":false,\"received_at_ms\":" CAPTURED_MS "}",
        "{\"fix_valid\":false,\"receiver_reporting\":false,\"receiver_age_ms\":null,"
        "\"received_at_ms\":" CAPTURED_MS "}",
        "{\"fix_valid\":false,\"receiver_reporting\":false,\"receiver_age_ms\":70000,"
        "\"received_at_ms\":" CAPTURED_MS "}"};
    for (size_t i = 0; i < sizeof silent / sizeof *silent; i++) {
        captured_gps = silent[i];
        snapshot(status, 0, now, true, now);
        ctx = context(root);
        value = ctl_status(&ctx, true);
        gps = get(get(value, "sensors"), "gps");
        eq(gps, "state", "receiver_silent");
        eq(gps, "freshness", "fresh");
        eq(value, "health", "degraded");
        assert(has_check(value, "GPS_RECEIVER_SILENT") && !has_check(value, "GPS_NO_FIX"));
        if (i == 2)
            assert(cJSON_GetNumberValue(get(get(gps, "sample"), "receiver_age_ms")) == 70000);
        cJSON_Delete(value);
        cJSON_Delete(ctx.errors);
    }
    /* Missing or malformed flags must not manufacture a receiver failure. */
    const char *not_fixed[] = {"{\"fix_valid\":\"true\",\"received_at_ms\":" CAPTURED_MS "}",
                               "{\"fix_valid\":2,\"received_at_ms\":" CAPTURED_MS "}",
                               "{\"fix_valid\":false,\"received_at_ms\":" CAPTURED_MS "}",
                               "{\"fix_valid\":false,\"receiver_reporting\":\"false\","
                               "\"received_at_ms\":" CAPTURED_MS "}",
                               "{\"receiver_reporting\":false,\"received_at_ms\":" CAPTURED_MS "}",
                               "{\"received_at_ms\":" CAPTURED_MS "}"};
    for (size_t i = 0; i < sizeof not_fixed / sizeof *not_fixed; i++) {
        captured_gps = not_fixed[i];
        snapshot(status, 0, now, true, now);
        ctx = context(root);
        value = ctl_latest(&ctx, "gps");
        eq(value, "state", "no_fix");
        cJSON_Delete(value);
        cJSON_Delete(ctx.errors);
    }
    captured_gps = NULL;
    snapshot(status, 1, now, true, now);

    for (radar_mode = 1; radar_mode <= 3; radar_mode++) {
        snapshot(status, 1, now, true, now);
        ctx = context(root);
        value = ctl_status(&ctx, false);
        assert(cJSON_IsTrue(get(value, "partial")) && cJSON_GetArraySize(ctx.errors));
        assert(cJSON_IsObject(get(get(get(value, "sensors"), "gps"), "sample")));
        eq(get(get(value, "sensors"), "radar"), "state", "unavailable");
        cJSON_Delete(value);
        cJSON_Delete(ctx.errors);
    }
    /* An unconfigured radar is optional: informational, not degraded. */
    radar_mode = 4;
    snapshot(status, 1, ctl_wall_ms(), true, ctl_wall_ms());
    ctx = context(root);
    value = ctl_status(&ctx, true);
    eq(get(get(value, "sensors"), "radar"), "state", "disabled");
    eq(value, "health", "healthy");
    assert(has_check(value, "RADAR_DISABLED") && !has_check(value, "FRESHNESS_UNKNOWN") &&
           !cJSON_GetArraySize(ctx.errors));
    cJSON_Delete(value);
    cJSON_Delete(ctx.errors);
    radar_mode = 0;
    snapshot(status, 1, now, true, now);
    /* Radar and LoRa logs come from the stream journal. The Pi has no OSRM
     * component, so the former "osrm" alias is not a log component. */
    assert(!strcmp(ctl_unit("radar"), "argos-jetstream.service") &&
           !strcmp(ctl_unit("lora"), "argos-jetstream.service"));
    assert(!ctl_unit("osrm"));
    for (services_mode = 1; services_mode <= 2; services_mode++) {
        ctx = context(root);
        value = ctl_services(&ctx);
        eq(get(value, "gps"), "active_state", "unknown");
        assert(cJSON_GetArraySize(ctx.errors));
        cJSON_Delete(value);
        cJSON_Delete(ctx.errors);
    }
    services_mode = 0;

    ctx = context(root);
    value = ctl_logs(&ctx, "radar", 300, 50);
    assert(!cJSON_GetArraySize(ctx.errors));
    const cJSON *entries = get(value, "entries");
    assert(cJSON_GetArraySize(entries) == 4);
    eq(cJSON_GetArrayItem(entries, 0), "timestamp_us", "9000000000000001");
    for (int i = 1; i < 4; i++)
        assert(cJSON_IsTrue(get(cJSON_GetArrayItem(entries, i), "redacted")));
    printed = cJSON_PrintUnformatted(value);
    assert(!strstr(printed, "private-value"));
    free(printed);
    cJSON_Delete(value);
    cJSON_Delete(ctx.errors);
    ctx = context(root);
    value = ctl_logs(&ctx, "gps", 60, 1);
    eq(value, "unit", "argos-jetstream.service");
    assert(cJSON_GetArraySize(get(value, "entries")) == 1 && cJSON_IsTrue(get(value, "truncated")));
    cJSON_Delete(value);
    cJSON_Delete(ctx.errors);
    journal_mode = 1;
    ctx = context(root);
    value = ctl_logs(&ctx, "gps", 60, 1);
    assert(cJSON_GetArraySize(ctx.errors));
    cJSON_Delete(value);
    cJSON_Delete(ctx.errors);
    journal_mode = 0;

    /* A sensor absent from the snapshot has no measurement; that is not an error. */
    snapshot(status, 1, now, false, now);
    ctx = context(root);
    value = ctl_latest(&ctx, "uwb");
    eq(value, "state", "no_data");
    assert(!cJSON_GetArraySize(ctx.errors));
    cJSON_Delete(value);
    cJSON_Delete(ctx.errors);

    /* A snapshot that stopped updating marks publishing stale. */
    snapshot(status, 1, now, true, now - 60000);
    ctx = context(root);
    value = ctl_status(&ctx, true);
    eq(get(value, "publishing"), "state", "stale");
    assert(has_check(value, "STREAM_DISCONNECTED"));
    cJSON_Delete(value);
    cJSON_Delete(ctx.errors);

    /* A stopped stream is unavailable, never an older reading. */
    assert(!unlink(status));
    ctx = context(root);
    value = ctl_latest(&ctx, "gps");
    eq(value, "state", "unavailable");
    eq(cJSON_GetArrayItem(ctx.errors, 0), "code", "STREAM_UNAVAILABLE");
    cJSON_Delete(value);
    cJSON_Delete(ctx.errors);
    assert(!rmdir(runtime));
    unsetenv("XDG_RUNTIME_DIR");

    const char *const good[] = {"/bin/sh", "-c", "printf hello", NULL};
    ctl_process process = ctl_run(good, 1000, 100);
    assert(process.exit_code == 0 && !strcmp(process.text, "hello"));
    free(process.text);
    const char *const slow[] = {"/bin/sh", "-c", "sleep 5 & wait", NULL};
    int64_t start = ctl_monotonic_ms();
    process = ctl_run(slow, 100, 100);
    assert(process.timed_out && ctl_monotonic_ms() - start < 1000);
    free(process.text);
    process = ctl_run(good, 1000, 3);
    assert(process.overflow);
    free(process.text);
    const char *const absent[] = {"/nonexistent-argosctl-executable", NULL};
    process = ctl_run(absent, 1000, 100);
    assert(process.exit_code == 127);
    free(process.text);

    assert(rmdir(root) == 0);
    puts("argosctl: stream snapshots, health, partial failures, freshness, log redaction and "
         "bounded processes passed.");
    return 0;
}
