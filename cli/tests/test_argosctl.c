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

static const cJSON *get(const cJSON *value, const char *key)
{
    return cJSON_GetObjectItemCaseSensitive(value, key);
}

static void eq(const cJSON *value, const char *key, const char *expected)
{
    const cJSON *actual = get(value, key);
    assert(cJSON_IsString(actual));
    assert(!strcmp(actual->valuestring, expected));
}

static ctl_process fake_run(const char *const *argv, int timeout, size_t cap)
{
    (void)cap;
    ctl_process out = {.exit_code = 0};
    if (timeout <= 0) { out.timed_out = true; return out; }
    if (!strcmp(argv[0], "systemctl")) {
        assert(!strcmp(argv[1], "--user") && !strcmp(argv[2], "show"));
        if (services_mode == 1) { out.text = strdup("not valid properties"); return out; }
        if (services_mode == 2) { out.timed_out = true; return out; }
        out.text = strdup(
            "Id=argos-gpsd.service\nLoadState=loaded\nActiveState=active\nSubState=running\nUnitFileState=enabled\n\n"
            "Id=argos-gps-jetstream.service\nLoadState=loaded\nActiveState=active\nSubState=running\nUnitFileState=enabled\n\n"
            "Id=argos-rear-radar.service\nLoadState=loaded\nActiveState=active\nSubState=running\nUnitFileState=enabled\n\n"
            "Id=argos-lora.service\nLoadState=loaded\nActiveState=inactive\nSubState=dead\nUnitFileState=disabled\n");
    } else if (strstr(argv[0], "/find-modules")) {
        assert(!strcmp(argv[1], "--json"));
        out.text = strdup("{\"schema_version\":1,\"profile\":\"pi0805\",\"sensors\":{"
            "\"gps\":{\"state\":\"found\",\"path\":\"/dev/ttyAMA2\",\"baud\":115200},"
            "\"uwb\":{\"state\":\"found\",\"path\":\"/dev/serial/by-id/test\",\"baud\":921600},"
            "\"lora\":{\"state\":\"configured\",\"path\":\"/dev/ttyAMA0\",\"baud\":115200}}}");
    } else if (!strcmp(argv[0], "curl")) {
        if (radar_mode == 1) { out.exit_code = 7; out.text = strdup(""); return out; }
        if (radar_mode == 2) { out.text = strdup("{\"status\":\"ok\"}"); return out; }
        if (radar_mode == 3) { out.text = strdup("{\"status\":\"ok\",\"connected\":false,\"stale\":false,\"radar_present\":true,\"age_seconds\":0,\"received_at_ms\":1}"); return out; }
        char text[1024];
        snprintf(text, sizeof text,
            "{\"status\":\"ok\",\"connected\":true,\"stale\":false,\"radar_present\":true,"
            "\"age_seconds\":0.1,\"received_at_ms\":%lld,\"target_count\":1,"
            "\"last_error\":\"secret should never escape\",\"targets\":[{\"distance_m\":3,\"speed_kmh\":4,\"untrusted\":\"omit\"}]}",
            (long long)ctl_wall_ms() - 100);
        out.text = strdup(text);
    } else if (!strcmp(argv[0], "journalctl")) {
        bool user_unit = false;
        for (size_t i = 1; argv[i]; i++) {
            assert(strcmp(argv[i], "--user")); /* would hide pi0805's shared journal */
            if (!strcmp(argv[i], "--user-unit")) user_unit = true;
        }
        assert(user_unit);
        if (journal_mode == 1) { out.text = strdup("not JSON"); return out; }
        out.text = strdup(
            "{\"__REALTIME_TIMESTAMP\":\"9000000000000001\",\"PRIORITY\":\"6\",\"MESSAGE\":\"GPS published 60 points\"}\n"
            "{\"MESSAGE\":\"Authorization: Bearer private-value\"}\n"
            "{\"MESSAGE\":\"nats://user:private-value@broker\"}\n"
            "{\"MESSAGE\":[112,97,115,115]}\n");
    } else assert(!"unexpected executable");
    return out;
}

static ctl_context context(const char *root)
{
    ctl_context ctx = {.run = fake_run, .timeout_ms = 10000, .profile = "pi0805",
        .deadline_ms = ctl_monotonic_ms() + 10000, .errors = cJSON_CreateArray()};
    snprintf(ctx.root, sizeof ctx.root, "%s", root);
    return ctx;
}

/* The stream's volatile status file is the only source of GPS/UWB readings. */
static void snapshot(const char *path, int fix_valid, long long gps_ms, bool uwb, long long observed_ms)
{
    FILE *f = fopen(path, "w"); assert(f);
    fprintf(f, "{\"mode\":\"direct-jetstream\",\"observed_at_ms\":%lld,"
        "\"gps\":{\"fix_valid\":%d,\"received_at_ms\":%lld},", observed_ms, fix_valid, gps_ms);
    if (uwb) fprintf(f, "\"uwb\":{\"distance_m\":0,\"received_at_ms\":%lld},", (long long)ctl_wall_ms());
    fputs("\"publishing\":{\"state\":\"available\",\"mode\":\"direct-jetstream\","
        "\"queued_messages\":0,\"dropped_messages\":0,\"downstream_commit\":\"not_checked\"}}", f);
    fclose(f);
}

static bool has_check(const cJSON *snapshot, const char *code)
{
    const cJSON *entry;
    cJSON_ArrayForEach(entry, get(snapshot, "checks")) {
        const cJSON *value = get(entry, "code");
        if (cJSON_IsString(value) && !strcmp(value->valuestring, code)) return true;
    }
    return false;
}

int main(void)
{
    char temporary[] = "/tmp/argosctl-test.XXXXXX";
    char *root = mkdtemp(temporary); assert(root);
    char runtime[CTL_PATH_MAX], status[CTL_PATH_MAX];
    snprintf(runtime, sizeof runtime, "%s/argos-stream", root); assert(!mkdir(runtime, 0700));
    snprintf(status, sizeof status, "%s/argos-stream/status.json", root);
    assert(!setenv("XDG_RUNTIME_DIR", root, 1));
    long long now = ctl_wall_ms();

    snapshot(status, 1, now, true, now);
    ctl_context ctx = context(root);
    cJSON *value = ctl_status(&ctx, true);
    assert(!cJSON_GetArraySize(ctx.errors));
    eq(value, "health", "healthy");
    assert(has_check(value, "LORA_OBSERVE_ONLY") && !has_check(value, "STREAM_DISCONNECTED"));
    eq(get(get(value, "services"), "gps"), "unit", "argos-gps-jetstream.service");
    const cJSON *gps = get(get(value, "sensors"), "gps");
    eq(gps, "state", "fix"); eq(gps, "freshness", "fresh");
    eq(get(get(value, "sensors"), "uwb"), "freshness", "fresh");
    assert(cJSON_IsObject(get(get(get(value, "sensors"), "uwb"), "sample")));
    eq(get(value, "publishing"), "downstream_commit", "not_checked");
    char *printed = cJSON_PrintUnformatted(value);
    assert(!strstr(printed, "secret") && !strstr(printed, "untrusted")); free(printed);
    cJSON_Delete(value); cJSON_Delete(ctx.errors);

    snapshot(status, 0, now, true, now);
    ctx = context(root); value = ctl_status(&ctx, true);
    eq(value, "health", "degraded");
    assert(has_check(value, "GPS_NO_FIX") && !cJSON_GetArraySize(ctx.errors));
    cJSON_Delete(value); cJSON_Delete(ctx.errors);
    snapshot(status, 1, 1, true, now);
    ctx = context(root); value = ctl_latest(&ctx, "gps"); eq(value, "freshness", "stale");
    cJSON_Delete(value); cJSON_Delete(ctx.errors);
    snapshot(status, 1, now + 60000, true, now);
    ctx = context(root); value = ctl_latest(&ctx, "gps"); eq(value, "freshness", "clock_skew");
    cJSON_Delete(value); cJSON_Delete(ctx.errors);
    snapshot(status, 1, now, true, now);

    for (radar_mode = 1; radar_mode <= 3; radar_mode++) {
        ctx = context(root); value = ctl_status(&ctx, false);
        assert(cJSON_IsTrue(get(value, "partial")) && cJSON_GetArraySize(ctx.errors));
        assert(cJSON_IsObject(get(get(get(value, "sensors"), "gps"), "sample")));
        eq(get(get(value, "sensors"), "radar"), "state", "unavailable");
        cJSON_Delete(value); cJSON_Delete(ctx.errors);
    }
    radar_mode = 0;
    for (services_mode = 1; services_mode <= 2; services_mode++) {
        ctx = context(root); value = ctl_services(&ctx);
        eq(get(value, "gps"), "active_state", "unknown"); assert(cJSON_GetArraySize(ctx.errors));
        cJSON_Delete(value); cJSON_Delete(ctx.errors);
    }
    services_mode = 0;

    ctx = context(root); value = ctl_logs(&ctx, "radar", 300, 50);
    assert(!cJSON_GetArraySize(ctx.errors));
    const cJSON *entries = get(value, "entries"); assert(cJSON_GetArraySize(entries) == 4);
    eq(cJSON_GetArrayItem(entries, 0), "timestamp_us", "9000000000000001");
    for (int i = 1; i < 4; i++) assert(cJSON_IsTrue(get(cJSON_GetArrayItem(entries, i), "redacted")));
    printed = cJSON_PrintUnformatted(value); assert(!strstr(printed, "private-value")); free(printed);
    cJSON_Delete(value); cJSON_Delete(ctx.errors);
    ctx = context(root); value = ctl_logs(&ctx, "gps", 60, 1);
    eq(value, "unit", "argos-gps-jetstream.service");
    assert(cJSON_GetArraySize(get(value, "entries")) == 1 && cJSON_IsTrue(get(value, "truncated")));
    cJSON_Delete(value); cJSON_Delete(ctx.errors);
    journal_mode = 1; ctx = context(root); value = ctl_logs(&ctx, "gps", 60, 1);
    assert(cJSON_GetArraySize(ctx.errors)); cJSON_Delete(value); cJSON_Delete(ctx.errors); journal_mode = 0;

    /* A sensor absent from the snapshot has no measurement; that is not an error. */
    snapshot(status, 1, now, false, now);
    ctx = context(root); value = ctl_latest(&ctx, "uwb");
    eq(value, "state", "no_data"); assert(!cJSON_GetArraySize(ctx.errors));
    cJSON_Delete(value); cJSON_Delete(ctx.errors);

    /* A snapshot that stopped updating marks publishing stale. */
    snapshot(status, 1, now, true, now - 60000);
    ctx = context(root); value = ctl_status(&ctx, true);
    eq(get(value, "publishing"), "state", "stale"); assert(has_check(value, "STREAM_DISCONNECTED"));
    cJSON_Delete(value); cJSON_Delete(ctx.errors);

    /* A stopped stream is unavailable, never an older reading. */
    assert(!unlink(status));
    ctx = context(root); value = ctl_latest(&ctx, "gps"); eq(value, "state", "unavailable");
    eq(cJSON_GetArrayItem(ctx.errors, 0), "code", "STREAM_UNAVAILABLE");
    cJSON_Delete(value); cJSON_Delete(ctx.errors);
    assert(!rmdir(runtime)); unsetenv("XDG_RUNTIME_DIR");

    const char *const good[] = {"/bin/sh", "-c", "printf hello", NULL};
    ctl_process process = ctl_run(good, 1000, 100);
    assert(process.exit_code == 0 && !strcmp(process.text, "hello")); free(process.text);
    const char *const slow[] = {"/bin/sh", "-c", "sleep 5 & wait", NULL};
    int64_t start = ctl_monotonic_ms(); process = ctl_run(slow, 100, 100);
    assert(process.timed_out && ctl_monotonic_ms() - start < 1000); free(process.text);
    process = ctl_run(good, 1000, 3); assert(process.overflow); free(process.text);
    const char *const absent[] = {"/nonexistent-argosctl-executable", NULL};
    process = ctl_run(absent, 1000, 100); assert(process.exit_code == 127); free(process.text);

    assert(rmdir(root) == 0);
    puts("argosctl: stream snapshots, health, partial failures, freshness, log redaction and bounded processes passed.");
    return 0;
}
