#define _POSIX_C_SOURCE 200809L
#include "uwb_recorder.h"
#include "uwb_sensor.h"
#include <errno.h>
#include <pthread.h>
#include <sqlite3.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define CAPACITY 32
#define FLUSH_MS 5000

typedef struct {
    uwb_reading range;
    int64_t received_ms, monotonic_ms;
    char raw[4096];
} sample;

struct uwb_recorder {
    pthread_t thread;
    atomic_bool stop;
    char *port, *db_path, *session;
    uint16_t peer;
};

static const char *schema =
    "PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;"
    "CREATE TABLE IF NOT EXISTS uwb_range ("
    "session TEXT NOT NULL, port TEXT NOT NULL, received_at_ms INTEGER NOT NULL,"
    "monotonic_ms INTEGER NOT NULL, peer_address TEXT NOT NULL, wire_address TEXT NOT NULL,"
    "distance_m REAL NOT NULL CHECK(distance_m>=0), snr_db REAL, slot INTEGER,"
    "sleep_mode INTEGER NOT NULL, raw TEXT NOT NULL);"
    "CREATE INDEX IF NOT EXISTS idx_uwb_session_time ON uwb_range(session,received_at_ms);";

static int flush(sqlite3 *db, sqlite3_stmt *stmt, const uwb_recorder *r,
                 sample *samples, size_t count)
{
    if (!count) return 0;
    if (sqlite3_exec(db, "BEGIN IMMEDIATE", NULL, NULL, NULL) != SQLITE_OK) return -1;
    for (size_t i = 0; i < count; ++i) {
        const sample *s = &samples[i];
        char peer[5], wire[5];
        snprintf(peer, sizeof peer, "%04X", s->range.peer_address);
        snprintf(wire, sizeof wire, "%04X", s->range.wire_address);
        sqlite3_reset(stmt);
        sqlite3_clear_bindings(stmt);
        int rc = sqlite3_bind_text(stmt, 1, r->session, -1, SQLITE_STATIC);
        rc |= sqlite3_bind_text(stmt, 2, r->port, -1, SQLITE_STATIC);
        rc |= sqlite3_bind_int64(stmt, 3, s->received_ms);
        rc |= sqlite3_bind_int64(stmt, 4, s->monotonic_ms);
        rc |= sqlite3_bind_text(stmt, 5, peer, -1, SQLITE_TRANSIENT);
        rc |= sqlite3_bind_text(stmt, 6, wire, -1, SQLITE_TRANSIENT);
        rc |= sqlite3_bind_double(stmt, 7, s->range.distance_cm / 100.0);
        if (s->range.has_snr) rc |= sqlite3_bind_double(stmt, 8, s->range.snr_db);
        if (s->range.slot >= 0) rc |= sqlite3_bind_int(stmt, 9, s->range.slot);
        rc |= sqlite3_bind_int(stmt, 10, s->range.sleep_mode);
        rc |= sqlite3_bind_text(stmt, 11, s->raw, -1, SQLITE_STATIC);
        if (rc != SQLITE_OK || sqlite3_step(stmt) != SQLITE_DONE) goto fail;
    }
    sqlite3_reset(stmt);
    if (sqlite3_exec(db, "COMMIT", NULL, NULL, NULL) == SQLITE_OK) return 0;
fail:
    sqlite3_reset(stmt);
    sqlite3_exec(db, "ROLLBACK", NULL, NULL, NULL);
    return -1;
}

static void *record(void *arg)
{
    uwb_recorder *r = arg;
    sqlite3 *db = NULL;
    sqlite3_stmt *insert = NULL;
    uwb_sensor sensor = {.fd = -1};
    sample samples[CAPACITY];
    size_t count = 0, saved = 0;
    bool failed = false, stale = false;
    int64_t next_open = 0, last_range = uwb_monotonic_ms(), last_flush = last_range;
    if (sqlite3_open_v2(r->db_path, &db, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE, NULL) != SQLITE_OK)
        goto db_error;
    sqlite3_busy_timeout(db, 1000);
    if (sqlite3_exec(db, schema, NULL, NULL, NULL) != SQLITE_OK ||
        sqlite3_prepare_v2(db, "INSERT INTO uwb_range (session,port,received_at_ms,monotonic_ms,"
                              "peer_address,wire_address,distance_m,snr_db,slot,sleep_mode,raw)"
                              " VALUES(?,?,?,?,?,?,?,?,?,?,?)", -1,
                           &insert, NULL) != SQLITE_OK) goto db_error;
    fprintf(stderr, "UWB recording: peer=%04X port=%s table=uwb_range\n", r->peer, r->port);
    while (!atomic_load(&r->stop)) {
        int64_t now = uwb_monotonic_ms();
        if (sensor.fd < 0 && now >= next_open) {
            if (uwb_open(&sensor, r->port) < 0) {
                fprintf(stderr, "UWB unavailable: %s; retry in 5s; GPS continues\n", strerror(errno));
                next_open = now + 5000;
            } else {
                fprintf(stderr, "UWB serial connected: %s\n", r->port);
                last_range = now;
                stale = false;
            }
        }
        if (sensor.fd >= 0) {
            sample s = {0};
            int rc = uwb_read_line(&sensor, s.raw, sizeof s.raw, 200);
            if (rc < 0 && errno != EINTR) {
                fprintf(stderr, "UWB disconnected: %s; GPS continues\n", strerror(errno));
                uwb_close(&sensor);
                next_open = uwb_monotonic_ms() + 5000;
            } else if (rc == 1 && uwb_parse(s.raw, &s.range) && s.range.peer_address == r->peer) {
                struct timespec clock;
                clock_gettime(CLOCK_REALTIME, &clock);
                s.received_ms = (int64_t)clock.tv_sec * 1000 + clock.tv_nsec / 1000000;
                s.monotonic_ms = uwb_monotonic_ms();
                s.raw[strcspn(s.raw, "\r\n")] = '\0';
                samples[count++] = s;
                last_range = s.monotonic_ms;
                if (stale) fprintf(stderr, "UWB ranges resumed: peer=%04X\n", r->peer);
                stale = false;
            }
            if (!stale && uwb_monotonic_ms() - last_range >= 5000) {
                fprintf(stderr, "UWB has no fresh range for peer=%04X; GPS continues\n", r->peer);
                stale = true;
            }
        } else {
            struct timespec pause = {.tv_nsec = 100000000};
            nanosleep(&pause, NULL);
        }
        if (count == CAPACITY || uwb_monotonic_ms() - last_flush >= FLUSH_MS) {
            if (flush(db, insert, r, samples, count) == 0) {
                saved += count;
                count = 0;
            } else if (sqlite3_errcode(db) != SQLITE_BUSY && sqlite3_errcode(db) != SQLITE_LOCKED) {
                failed = true; break;
            } else if (count == CAPACITY) {
                /* The GPS writer can hold the database longer than the busy
                 * timeout on a slow card. Keep recording and retry later. */
                fprintf(stderr, "UWB storage busy; dropped %zu ranges; recording continues\n", count);
                count = 0;
            } else {
                fprintf(stderr, "UWB storage busy; %zu ranges kept for retry\n", count);
            }
            last_flush = uwb_monotonic_ms();
        }
    }
    if (!failed && flush(db, insert, r, samples, count) < 0) failed = true;
    else if (!failed) saved += count;
    if (failed) goto db_error;
    goto done;
db_error:
    fprintf(stderr, "UWB storage failed: %s; UWB recording stopped; GPS continues\n",
            db ? sqlite3_errmsg(db) : "cannot allocate database connection");
done:
    uwb_close(&sensor);
    sqlite3_finalize(insert);
    if (db) sqlite3_close(db);
    fprintf(stderr, "UWB saved %zu ranges for session %s\n", saved, r->session);
    return NULL;
}

uwb_recorder *uwb_recorder_start(const char *port, const char *db_path,
                                const char *session, uint16_t peer)
{
    if (!port || !*port || !db_path || !*db_path || !session || !*session) {
        errno = EINVAL; return NULL;
    }
    uwb_recorder *r = calloc(1, sizeof *r);
    if (!r) return NULL;
    atomic_init(&r->stop, false);
    r->port = strdup(port); r->db_path = strdup(db_path); r->session = strdup(session);
    r->peer = peer;
    int rc = ENOMEM;
    if (r->port && r->db_path && r->session) rc = pthread_create(&r->thread, NULL, record, r);
    if (!rc) return r;
    free(r->port); free(r->db_path); free(r->session); free(r);
    errno = rc;
    return NULL;
}

void uwb_recorder_stop(uwb_recorder *r)
{
    if (!r) return;
    atomic_store(&r->stop, true);
    pthread_join(r->thread, NULL);
    free(r->port); free(r->db_path); free(r->session); free(r);
}
