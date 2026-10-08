#define _DEFAULT_SOURCE
#include "db_writer.h"
#include <math.h>
#include <sqlite3.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define CHECK(expr) do { if (!(expr)) { \
    fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #expr); \
    exit(EXIT_FAILURE); \
} } while (0)

static void sql(sqlite3 *db, const char *query)
{
    char *error = NULL;
    int rc = sqlite3_exec(db, query, NULL, NULL, &error);
    if (rc != SQLITE_OK)
        fprintf(stderr, "SQL failed: %s\n", error);
    sqlite3_free(error);
    CHECK(rc == SQLITE_OK);
}

static sqlite3_int64 scalar(sqlite3 *db, const char *query)
{
    sqlite3_stmt *stmt = NULL;
    CHECK(sqlite3_prepare_v2(db, query, -1, &stmt, NULL) == SQLITE_OK);
    CHECK(sqlite3_step(stmt) == SQLITE_ROW);
    sqlite3_int64 result = sqlite3_column_int64(stmt, 0);
    CHECK(sqlite3_finalize(stmt) == SQLITE_OK);
    return result;
}

static gps_data_point sample(void)
{
    return (gps_data_point){
        .latitude_deg = 37.5, .longitude_deg = 127.0,
        .altitude_m = 15.5, .speed_kmh = 12.25, .course_deg = 90,
        .year = 1970, .month = 1, .day = 2, .second = 0.125,
        .satellites_used = 8, .fix_quality = 1, .hdop = 0.9,
        .position_valid = true, .altitude_valid = true,
        .speed_valid = true, .course_valid = true, .datetime_valid = true
    };
}

int main(void)
{
    // All writes use temporary databases, never the project's gps.db.
    char path[] = "/tmp/argos-sqdb-test-XXXXXX";
    int fd = mkstemp(path);
    CHECK(fd >= 0);
    CHECK(close(fd) == 0);
    sqlite3 *inspect = NULL;
    CHECK(sqlite3_open(path, &inspect) == SQLITE_OK);
    sql(inspect, "CREATE TABLE fix (value TEXT); INSERT INTO fix VALUES ('keep');");

    CHECK(open_argos_sqdb(NULL, 0) == NULL);
    CHECK(open_argos_sqdb("", 0) == NULL);
    CHECK(open_argos_sqdb(path, -1) == NULL);
    CHECK(open_argos_sqdb("/dev/null/gps.db", 0) == NULL);
    CHECK(close_argos_sqdb(NULL) == 0);
    CHECK(write_argos_sqdb(NULL, NULL, 0) == -1);

    argos_sqdb *db = open_argos_sqdb(path, 7);
    CHECK(db != NULL);
    CHECK(scalar(inspect, "SELECT count(*) FROM fix WHERE value='keep'") == 1);
    CHECK(scalar(inspect, "SELECT count(*) FROM sessions WHERE user_id=7 "
                         "AND started_at > 0 AND ended_at IS NULL "
                         "AND length(session_id)=36 AND substr(session_id,15,1)='4' "
                         "AND substr(session_id,20,1) IN ('8','9','a','b')") == 1);
    CHECK(write_argos_sqdb(db, NULL, 0) == 0);
    CHECK(write_argos_sqdb(db, NULL, 1) == -1);

    gps_data_point point = sample();
    CHECK(write_argos_sqdb(db, &point, 1) == 0);
    CHECK(scalar(inspect, "SELECT count(*) FROM gps_points WHERE point_time=86400125 "
                         "AND is_raw=1 AND lat=37.5 AND lon=127 AND altitude_m=15.5 "
                         "AND ground_speed_kmh=12.25 AND course_deg=90 "
                         "AND fix_quality=1 AND satellites_used=8 AND hdop=0.9") == 1);
    CHECK(write_argos_sqdb(db, &point, 1) == 0);
    CHECK(scalar(inspect, "SELECT count(*) FROM gps_points") == 1);

    // A failed second insert must also undo the first, and the handle remains usable.
    gps_data_point batch[] = {sample(), sample()};
    batch[0].second = 1;
    batch[1].second = 2;
    batch[1].latitude_deg = 91;
    CHECK(write_argos_sqdb(db, batch, 2) == -1);
    CHECK(scalar(inspect, "SELECT count(*) FROM gps_points") == 1);
    batch[1].latitude_deg = 38;
    CHECK(write_argos_sqdb(db, batch, 2) == 0);
    CHECK(scalar(inspect, "SELECT count(*) FROM gps_points") == 3);

    point.second = 3;
    point.month = 2;
    point.day = 30;
    CHECK(write_argos_sqdb(db, &point, 1) == -1);
    point = sample();
    point.second = NAN;
    CHECK(write_argos_sqdb(db, &point, 1) == -1);
    point.second = 3;
    point.latitude_deg = NAN;
    CHECK(write_argos_sqdb(db, &point, 1) == -1);
    point = sample();
    point.second = 3;
    point.speed_kmh = -1;
    CHECK(write_argos_sqdb(db, &point, 1) == -1);
    CHECK(scalar(inspect, "SELECT count(*) FROM gps_points") == 3);

    // Invalid flags override values, including NaN; unknown values become SQL NULL.
    point = (gps_data_point){.year=1970, .month=1, .day=2, .second=4,
                             .datetime_valid=true, .latitude_deg=NAN};
    CHECK(write_argos_sqdb(db, &point, 1) == 0);
    CHECK(scalar(inspect, "SELECT count(*) FROM gps_points WHERE point_time=86404000 "
                         "AND lat IS NULL AND lon IS NULL AND altitude_m IS NULL "
                         "AND ground_speed_kmh IS NULL AND course_deg IS NULL "
                         "AND hdop IS NULL AND satellites_used=0 AND fix_quality=0") == 1);

    gps_data_point untimed[60] = {0};
    CHECK(write_argos_sqdb(db, untimed, 60) == 0);
    CHECK(write_argos_sqdb(db, untimed, 60) == 0);
    CHECK(scalar(inspect, "SELECT count(*) FROM gps_points") == 124);
    CHECK(scalar(inspect, "SELECT count(*) FROM gps_points WHERE point_time>1000000000000") == 120);

    // A reader holds a rollback-journal lock: COMMIT must fail and undo the batch.
    sql(inspect, "BEGIN; SELECT * FROM gps_points;");
    point = sample();
    point.second = 5;
    CHECK(write_argos_sqdb(db, &point, 1) == -1);
    sql(inspect, "ROLLBACK;");
    CHECK(scalar(inspect, "SELECT count(*) FROM gps_points") == 124);
    // A successful retry proves the failed COMMIT left no transaction behind.
    CHECK(write_argos_sqdb(db, &point, 1) == 0);
    CHECK(scalar(inspect, "SELECT count(*) FROM gps_points") == 125);
    CHECK(close_argos_sqdb(db) == 0);
    CHECK(scalar(inspect, "SELECT count(*) FROM sessions WHERE ended_at>=started_at") == 1);

    db = open_argos_sqdb(path, 8);
    CHECK(db != NULL);
    point = sample();
    CHECK(write_argos_sqdb(db, &point, 1) == 0);
    CHECK(close_argos_sqdb(db) == 0);
    CHECK(scalar(inspect, "SELECT count(DISTINCT session_id) FROM sessions") == 2);
    CHECK(scalar(inspect, "SELECT count(*) FROM gps_points") == 126);
    CHECK(scalar(inspect, "SELECT count(*) FROM pragma_foreign_key_check") == 0);
    CHECK(scalar(inspect, "SELECT integrity_check='ok' FROM pragma_integrity_check") == 1);

    // An incompatible existing schema fails without leaving a new session behind.
    sql(inspect, "ALTER TABLE gps_points RENAME COLUMN lat TO incompatible_lat;");
    CHECK(open_argos_sqdb(path, 9) == NULL);
    CHECK(scalar(inspect, "SELECT count(*) FROM sessions") == 2);
    CHECK(scalar(inspect, "SELECT count(*) FROM gps_points") == 126);
    CHECK(sqlite3_close(inspect) == SQLITE_OK);
    CHECK(unlink(path) == 0);

    db = open_argos_sqdb(":memory:", 0);
    CHECK(db != NULL);
    CHECK(write_argos_sqdb(db, &point, 1) == 0);
    CHECK(close_argos_sqdb(db) == 0);
    puts("Database tests passed.");
    return EXIT_SUCCESS;
}
