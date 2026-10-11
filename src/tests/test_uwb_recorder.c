#define _XOPEN_SOURCE 700
#include "uwb_recorder.h"
#include "uwb_sensor.h"
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <assert.h>
#include <fcntl.h>
#include <sqlite3.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <time.h>
#include <unistd.h>

static void wait_ms(long ms) {
    struct timespec t = {ms / 1000, ms % 1000 * 1000000};
    nanosleep(&t, NULL);
}
static int value(sqlite3 *db, const char *sql) {
    sqlite3_stmt *s;
    assert(sqlite3_prepare_v2(db, sql, -1, &s, NULL) == SQLITE_OK);
    assert(sqlite3_step(s) == SQLITE_ROW);
    int n = sqlite3_column_int(s, 0);
    sqlite3_finalize(s);
    return n;
}
static void await_open(const char *path) {
    int fd = open(path, O_RDWR | O_NOCTTY | O_NONBLOCK);
    assert(fd >= 0);
    bool locked = false;
    for (int i = 0; i < 400; ++i) {
        if (flock(fd, LOCK_EX | LOCK_NB) < 0) { locked = true; break; }
        flock(fd, LOCK_UN); wait_ms(20);
    }
    close(fd); assert(locked); wait_ms(30);
}
static void send_frame(int fd, const char *frame) {
    assert(write(fd, frame, strlen(frame)) == (ssize_t)strlen(frame));
}
int main(void) {
    char directory[] = "/tmp/argos-uwb-recorder-XXXXXX";
    assert(mkdtemp(directory));
    char db_path[512]; snprintf(db_path, sizeof db_path, "%s/gps.db", directory);
    sqlite3 *db;
    assert(sqlite3_open(db_path, &db) == SQLITE_OK);
    sqlite3_busy_timeout(db, 2000);
    assert(sqlite3_exec(db, "PRAGMA journal_mode=WAL; CREATE TABLE fix(value); INSERT INTO fix VALUES(42);", NULL, NULL, NULL) == SQLITE_OK);
    int master = posix_openpt(O_RDWR | O_NOCTTY);
    assert(master >= 0 && grantpt(master) == 0 && unlockpt(master) == 0);
    char port[512]; snprintf(port, sizeof port, "%s/uwb", directory);
    assert(symlink(ptsname(master), port) == 0);
    uwb_recorder *r = uwb_recorder_start(port, db_path, "test-session", 0xAA02);
    assert(r); await_open(port);
    send_frame(master, "P0,02"); wait_ms(30);
    send_frame(master, "AA,125cm,16dB\r\nP,01AA,999cm\n+OK\nP0,02AA,nancm\n");
    send_frame(master, "P,02AA,0cm\n");
    for (int i = 0; i < 100 && value(db, "SELECT count(*) FROM uwb_range") < 2; ++i) wait_ms(100);
    assert(value(db, "SELECT count(*) FROM uwb_range") == 2); /* Periodic commit before stop. */
    assert(sqlite3_exec(db, "INSERT INTO fix VALUES(43)", NULL, NULL, NULL) == SQLITE_OK);
    send_frame(master, "LP4,02AA,250cm,-2.5dB\n"); wait_ms(200);
    uwb_recorder_stop(r); /* Flush partial final batch. */
    assert(value(db, "SELECT count(*) FROM uwb_range") == 3);
    assert(value(db, "SELECT count(*) FROM uwb_range WHERE session='test-session' AND peer_address='AA02' AND wire_address='02AA' AND received_at_ms>0 AND monotonic_ms>0") == 3);
    assert(value(db, "SELECT count(*) FROM uwb_range WHERE distance_m=1.25 AND snr_db=16 AND slot=0") == 1);
    assert(value(db, "SELECT count(*) FROM uwb_range WHERE distance_m=0 AND snr_db IS NULL AND slot IS NULL") == 1);
    assert(value(db, "SELECT count(*) FROM uwb_range WHERE distance_m=2.5 AND snr_db=-2.5 AND sleep_mode=1 AND slot=4") == 1);
    assert(value(db, "SELECT sum(value) FROM fix") == 85);
    r = uwb_recorder_start(port, db_path, "disconnect", 0xAA02);
    assert(r); await_open(port);
    send_frame(master, "P,02AA,30cm\n"); wait_ms(200); close(master); wait_ms(200);
    master = posix_openpt(O_RDWR | O_NOCTTY);
    assert(master >= 0 && grantpt(master) == 0 && unlockpt(master) == 0);
    assert(unlink(port) == 0 && symlink(ptsname(master), port) == 0);
    await_open(port);
    send_frame(master, "P,02AA,40cm\n"); wait_ms(200);
    uwb_recorder_stop(r); close(master);
    assert(value(db, "SELECT count(*) FROM uwb_range WHERE session='disconnect'") == 2);
    /* A database held by another writer past the busy timeout must not end
     * UWB recording: the batch is retried once the lock is released. */
    master = posix_openpt(O_RDWR | O_NOCTTY);
    assert(master >= 0 && grantpt(master) == 0 && unlockpt(master) == 0);
    assert(unlink(port) == 0 && symlink(ptsname(master), port) == 0);
    r = uwb_recorder_start(port, db_path, "locked", 0xAA02);
    assert(r); await_open(port);
    assert(sqlite3_exec(db, "BEGIN IMMEDIATE", NULL, NULL, NULL) == SQLITE_OK);
    send_frame(master, "P,02AA,50cm\n"); wait_ms(6800);
    assert(sqlite3_exec(db, "COMMIT", NULL, NULL, NULL) == SQLITE_OK);
    send_frame(master, "P,02AA,60cm\n");
    for (int i = 0; i < 80 && value(db, "SELECT count(*) FROM uwb_range WHERE session='locked'") < 2; ++i) wait_ms(100);
    assert(value(db, "SELECT count(*) FROM uwb_range WHERE session='locked'") == 2);
    uwb_recorder_stop(r); close(master);
    r = uwb_recorder_start("/nonexistent-argos-uwb", db_path, "missing", 0xAA02);
    assert(r); wait_ms(200);
    int64_t before = uwb_monotonic_ms(); uwb_recorder_stop(r);
    assert(uwb_monotonic_ms() - before < 1500);
    assert(value(db, "SELECT count(*) FROM uwb_range WHERE session='missing'") == 0);
    assert(value(db, "SELECT count(*) FROM fix") == 2);
    sqlite3_close(db);
    unlink(db_path); unlink(port); assert(rmdir(directory) == 0);
    puts("PASS: threaded UWB recording, fragmented frames, peer filtering, units/nulls, periodic/final flush, concurrent GPS writes, locked-database retry, disconnect/reconnect and missing-device shutdown");
}
