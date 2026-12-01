#define _POSIX_C_SOURCE 200809L
/* Simulation only: read gps_sim without writes, encode with the Pi's nanopb,
 * publish binary JetStream messages. Does not open a GPS receiver. */
#include "gps_protobuf.h"
#include "nats.h"
#include <sqlite3.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static int publish(jsCtx *js, const char *subject, const uint8_t *data, size_t len)
{
    for (int attempt = 0; attempt < 3; ++attempt) {
        jsPubAck *ack = NULL;
        jsErrCode error = 0;
        natsStatus status = js_Publish(&ack, js, subject, data, (int)len, NULL, &error);
        if (status == NATS_OK) {
            jsPubAck_Destroy(ack);
            return 0;
        }
        fprintf(stderr, "publish attempt %d failed: %s (JetStream %d)\n",
                attempt + 1, natsStatus_GetText(status), error);
        jsPubAck_Destroy(ack);
        struct timespec delay = {1, 0};
        nanosleep(&delay, NULL);
    }
    return -1;
}

int main(int argc, char **argv)
{
    if (argc != 7) {
        fprintf(stderr, "Usage: %s SQLITE NATS_URL SUBJECT SESSION USER_ID HZ\n", argv[0]);
        return 2;
    }
    char *end = NULL;
    double hz = strtod(argv[6], &end);
    if (*end || !(hz >= 1 && hz <= 100)) return 2;
    long user_id = strtol(argv[5], &end, 10);
    if (*end || user_id < 1 || user_id > 2147483647L) return 2;
    if (strncmp(argv[4], "replay-", 7)) {
        fprintf(stderr, "Simulation session must start with replay-\n");
        return 2;
    }
    sqlite3 *db = NULL;
    sqlite3_stmt *rows = NULL;
    natsConnection *nc = NULL;
    jsCtx *js = NULL;
    int result = 1;
    if (sqlite3_open_v2(argv[1], &db, SQLITE_OPEN_READONLY, NULL) != SQLITE_OK) goto done;
    if (sqlite3_prepare_v2(db, "SELECT lat, lon FROM gps_sim ORDER BY rowid", -1, &rows, NULL) != SQLITE_OK) goto done;
    natsStatus status = natsConnection_ConnectTo(&nc, argv[2]);
    if (status != NATS_OK) {
        fprintf(stderr, "NATS connect failed: %s\n", natsStatus_GetText(status));
        goto done;
    }
    if (natsConnection_JetStream(&js, nc, NULL) != NATS_OK) goto done;
    int count = 0, duplicates = 0, step;
    printf("SIMULATION session=%s hz=%.1f input=SQLite-gps_sim\n", argv[4], hz);
    fflush(stdout);
    struct timespec delay = {(time_t)(1 / hz), (long)((1 / hz - (time_t)(1 / hz)) * 1e9)};
    while ((step = sqlite3_step(rows)) == SQLITE_ROW) {
        gps_data_point point = {0};
        point.position_valid = true;
        point.latitude_deg = sqlite3_column_double(rows, 0);
        point.longitude_deg = sqlite3_column_double(rows, 1);
        /* Explicitly synthetic time, 1 second per route sample. The transport
         * rate can be accelerated independently. This preserves repeated stops. */
        time_t synthetic = 1791417600 + count; /* 2026-10-08T00:00:00Z */
        struct tm utc;
        gmtime_r(&synthetic, &utc);
        point.datetime_valid = true;
        point.year = utc.tm_year + 1900;
        point.month = utc.tm_mon + 1;
        point.day = utc.tm_mday;
        point.hour = utc.tm_hour;
        point.minute = utc.tm_min;
        point.second = utc.tm_sec + 0.125;
        point.fix_quality = 1;
        point.satellites_used = 8; /* Synthetic quality metadata. */
        uint8_t bytes[GPS_PROTOBUF_MAX_SIZE];
        size_t length = 0;
        if (encode_gps_protobuf(argv[4], (int)user_id, &point, 1, bytes, sizeof(bytes), &length)) goto done;
        if (publish(js, argv[3], bytes, length)) goto done;
        ++count;
        if (count % 100 == 0) {
            if (publish(js, argv[3], bytes, length)) goto done;
            ++duplicates;
        }
        if (count % 60 == 0) {
            printf("points=%d deliberate_duplicates=%d\n", count, duplicates);
            fflush(stdout);
        }
        nanosleep(&delay, NULL);
    }
    if (step != SQLITE_DONE) goto done;
    printf("COMPLETE points=%d deliberate_duplicates=%d publishes=%d\n", count, duplicates, count + duplicates);
    result = 0;
done:
    if (result) fprintf(stderr, "Replay failed; acknowledged prefix remains stored. SQLite: %s\n", db ? sqlite3_errmsg(db) : "not opened");
    jsCtx_Destroy(js);
    natsConnection_Destroy(nc);
    nats_Close();
    sqlite3_finalize(rows);
    sqlite3_close(db);
    return result;
}
