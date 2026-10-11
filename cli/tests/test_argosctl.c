#define _POSIX_C_SOURCE 200809L
#define _DARWIN_C_SOURCE
#include "argosctl.h"
#include <assert.h>
#include <sqlite3.h>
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
            "LoadState=loaded\nId=gps-sensor-gpsd.service\nActiveState=active\nSubState=running\nUnitFileState=enabled\n\n"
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
            "{\"__REALTIME_TIMESTAMP\":\"9000000000000001\",\"PRIORITY\":\"6\",\"MESSAGE\":\"GPS recorded 60 rows\"}\n"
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
    snprintf(ctx.outbox, sizeof ctx.outbox, "%s/outbox.sqlite3", root);
    return ctx;
}

static void sql(sqlite3 *db, const char *text)
{
    char *error = NULL;
    int rc = sqlite3_exec(db, text, NULL, NULL, &error);
    if (rc != SQLITE_OK) fprintf(stderr, "SQL: %s\n", error);
    assert(rc == SQLITE_OK);
    sqlite3_free(error);
}

static unsigned long fingerprint(const char *path)
{
    FILE *file = fopen(path, "rb"); assert(file);
    unsigned long hash = 5381;
    int c;
    while ((c = fgetc(file)) != EOF) hash = hash * 33 ^ (unsigned char)c;
    fclose(file); return hash;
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
    char directory[CTL_PATH_MAX], database[CTL_PATH_MAX], outbox[CTL_PATH_MAX], query[1024];
    snprintf(directory, sizeof directory, "%s/src", root); assert(mkdir(directory, 0700) == 0);
    snprintf(database, sizeof database, "%s/src/gps.db", root);
    snprintf(outbox, sizeof outbox, "%s/outbox.sqlite3", root);
    sqlite3 *db = NULL, *pending = NULL;
    assert(sqlite3_open(database, &db) == SQLITE_OK);
    sql(db, "CREATE TABLE fix(session TEXT,source TEXT,ts_ms INTEGER,recorded_at_ms INTEGER,fix_valid INTEGER,latitude REAL,longitude REAL,altitude_m REAL,speed_kmh REAL,course_deg REAL,satellites_used INTEGER,hdop REAL,fix_quality INTEGER);");
    sql(db, "CREATE TABLE uwb_range(session TEXT,port TEXT,received_at_ms INTEGER,peer_address TEXT,distance_m REAL,snr_db REAL);");
    snprintf(query, sizeof query, "INSERT INTO fix(rowid,session,source,recorded_at_ms,fix_valid,latitude,longitude,satellites_used,fix_quality) VALUES(9007199254740993,'ride','gps-recorder',%lld,1,37.5,127,8,1); INSERT INTO uwb_range VALUES('ride','/dev/usb',%lld,'AA02',3.5,10);", (long long)ctl_wall_ms() - 60000, (long long)ctl_wall_ms() - 5000);
    sql(db, query);
    assert(sqlite3_open(outbox, &pending) == SQLITE_OK);
    sql(pending, "CREATE TABLE checkpoint(id INTEGER,last_row INTEGER,pending_row INTEGER,payload BLOB); INSERT INTO checkpoint VALUES(1,9007199254740993,NULL,'secret-payload');");
    sqlite3_close(pending);
    unsigned long before = fingerprint(database), outbox_before = fingerprint(outbox);

    ctl_context ctx = context(root);
    cJSON *value = ctl_status(&ctx, true);
    assert(!cJSON_GetArraySize(ctx.errors));
    eq(value, "health", "healthy");
    assert(has_check(value, "LORA_OBSERVE_ONLY"));
    const cJSON *gps = get(get(value, "sensors"), "gps");
    eq(gps, "freshness", "fresh"); eq(get(gps, "sample"), "row_id", "9007199254740993");
    eq(get(value, "publishing"), "row_id_gap", "0");
    eq(get(value, "publishing"), "downstream_commit", "not_checked");
    char *printed = cJSON_PrintUnformatted(value);
    assert(!strstr(printed, "secret") && !strstr(printed, "untrusted")); free(printed);
    cJSON_Delete(value); cJSON_Delete(ctx.errors);
    assert(fingerprint(database) == before && fingerprint(outbox) == outbox_before);

    sql(db, "UPDATE fix SET fix_valid=0");
    ctx = context(root); value = ctl_status(&ctx, true);
    eq(value, "health", "degraded");
    assert(has_check(value, "GPS_NO_FIX") && !cJSON_GetArraySize(ctx.errors));
    cJSON_Delete(value); cJSON_Delete(ctx.errors);
    sql(db, "UPDATE fix SET recorded_at_ms=1");
    ctx = context(root); value = ctl_latest(&ctx, "gps"); eq(value, "freshness", "stale");
    cJSON_Delete(value); cJSON_Delete(ctx.errors);
    snprintf(query, sizeof query, "UPDATE fix SET recorded_at_ms=%lld", (long long)ctl_wall_ms() + 60000); sql(db, query);
    ctx = context(root); value = ctl_latest(&ctx, "gps"); eq(value, "freshness", "clock_skew");
    cJSON_Delete(value); cJSON_Delete(ctx.errors);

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
    assert(cJSON_GetArraySize(get(value, "entries")) == 1 && cJSON_IsTrue(get(value, "truncated")));
    cJSON_Delete(value); cJSON_Delete(ctx.errors);
    journal_mode = 1; ctx = context(root); value = ctl_logs(&ctx, "gps", 60, 1);
    assert(cJSON_GetArraySize(ctx.errors)); cJSON_Delete(value); cJSON_Delete(ctx.errors); journal_mode = 0;

    sql(db, "DROP TABLE uwb_range");
    ctx = context(root); value = ctl_latest(&ctx, "uwb");
    eq(value, "state", "no_data"); assert(!cJSON_GetArraySize(ctx.errors));
    cJSON_Delete(value); cJSON_Delete(ctx.errors);

    /* A live WAL read must include committed frames, exclude uncommitted rows,
     * and leave the writer's transaction and data intact. */
    sql(db, "PRAGMA journal_mode=WAL; UPDATE fix SET fix_valid=1; BEGIN IMMEDIATE; UPDATE fix SET fix_valid=0;");
    ctx = context(root); value = ctl_latest(&ctx, "gps");
    eq(value, "state", "fix"); assert(!cJSON_GetArraySize(ctx.errors));
    cJSON_Delete(value); cJSON_Delete(ctx.errors); sql(db, "ROLLBACK");
    ctx = context(root); ctx.deadline_ms = ctl_monotonic_ms() - 1;
    value = ctl_latest(&ctx, "gps"); eq(value, "state", "unavailable");
    eq(cJSON_GetArrayItem(ctx.errors, 0), "code", "TIMEOUT");
    cJSON_Delete(value); cJSON_Delete(ctx.errors);
    sqlite3_close(db);
    assert(unlink(database) == 0);
    ctx = context(root); value = ctl_latest(&ctx, "gps");
    eq(value, "state", "unavailable"); assert(access(database, F_OK) != 0);
    cJSON_Delete(value); cJSON_Delete(ctx.errors);

    /* Direct mode must never read retained SQLite files, even when its RAM
     * snapshot disappears. A stopped direct service is unavailable, not old GPS. */
    char config[CTL_PATH_MAX], marker[CTL_PATH_MAX], runtime[CTL_PATH_MAX], snapshot[CTL_PATH_MAX];
    snprintf(config,sizeof config,"%s/config",root); assert(!mkdir(config,0700));
    snprintf(marker,sizeof marker,"%s/config/direct-jetstream",root);
    FILE *f=fopen(marker,"w"); assert(f); fclose(f);
    snprintf(runtime,sizeof runtime,"%s/argos-stream",root); assert(!mkdir(runtime,0700));
    snprintf(snapshot,sizeof snapshot,"%s/argos-stream/status.json",root);
    assert(!setenv("XDG_RUNTIME_DIR",root,1));
    f=fopen(snapshot,"w"); assert(f);
    fprintf(f,"{\"mode\":\"direct-jetstream\",\"observed_at_ms\":%lld,"
        "\"gps\":{\"fix_valid\":0,\"received_at_ms\":%lld},"
        "\"uwb\":{\"distance_m\":0,\"received_at_ms\":%lld},"
        "\"publishing\":{\"state\":\"available\",\"mode\":\"direct-jetstream\",\"queued_messages\":0,\"dropped_messages\":0}}",
        (long long)ctl_wall_ms(),(long long)ctl_wall_ms(),(long long)ctl_wall_ms()); fclose(f);
    ctx=context(root); value=ctl_status(&ctx,true);
    assert(!cJSON_GetArraySize(ctx.errors));
    eq(get(get(value,"services"),"gps"),"unit","argos-gps-jetstream.service");
    eq(get(get(value,"sensors"),"gps"),"state","no_fix");
    eq(get(get(value,"sensors"),"uwb"),"freshness","fresh");
    assert(get(get(get(value,"sensors"),"uwb"),"sample") && !has_check(value,"STREAM_DISCONNECTED"));
    cJSON_Delete(value); cJSON_Delete(ctx.errors);
    assert(!unlink(snapshot));
    ctx=context(root); value=ctl_latest(&ctx,"gps"); eq(value,"state","unavailable");
    eq(cJSON_GetArrayItem(ctx.errors,0),"code","STREAM_UNAVAILABLE");
    cJSON_Delete(value); cJSON_Delete(ctx.errors);
    assert(!unlink(marker)); assert(!rmdir(config)); assert(!rmdir(runtime)); unsetenv("XDG_RUNTIME_DIR");

    const char *const good[] = {"/bin/sh", "-c", "printf hello", NULL};
    ctl_process process = ctl_run(good, 1000, 100);
    assert(process.exit_code == 0 && !strcmp(process.text, "hello")); free(process.text);
    const char *const slow[] = {"/bin/sh", "-c", "sleep 5 & wait", NULL};
    int64_t start = ctl_monotonic_ms(); process = ctl_run(slow, 100, 100);
    assert(process.timed_out && ctl_monotonic_ms() - start < 1000); free(process.text);
    process = ctl_run(good, 1000, 3); assert(process.overflow); free(process.text);
    const char *const absent[] = {"/nonexistent-argosctl-executable", NULL};
    process = ctl_run(absent, 1000, 100); assert(process.exit_code == 127); free(process.text);

    assert(unlink(outbox) == 0);
    char sidecar[CTL_PATH_MAX];
    snprintf(sidecar, sizeof sidecar, "%s/src/gps.db-wal", root); (void)unlink(sidecar);
    snprintf(sidecar, sizeof sidecar, "%s/src/gps.db-shm", root); (void)unlink(sidecar);
    assert(rmdir(directory) == 0); assert(rmdir(root) == 0);
    puts("argosctl: native snapshots, health, partial failures, freshness, exact row IDs, read-only/WAL reads, log redaction and bounded processes passed.");
    return 0;
}
