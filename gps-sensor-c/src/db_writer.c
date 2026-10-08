// timegm을 쓰려면 이 줄이 다른 #include보다 먼저 와야 한다.
// timegm은 C 표준이 아니라 리눅스가 더해준 함수라서, 쓰겠다고 미리 알려줘야 한다.
#define _GNU_SOURCE

#include "db_writer.h"
#include <sqlite3.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <math.h>

struct argos_sqdb
{
    sqlite3 *handle;
    sqlite3_stmt *insert;
    char session_id[37]; // UUID text: 36 characters plus the terminating '\0'.
    sqlite3_int64 last_fallback_ms;
};

static const char sessions_sql[] =
    "CREATE TABLE IF NOT EXISTS sessions ("
    "session_id TEXT PRIMARY KEY NOT NULL,"
    "user_id INTEGER NOT NULL,"
    "started_at INTEGER not null,"
    "ended_at integer"
    ");";

static const char gps_points_sql[] =
    "CREATE TABLE IF NOT EXISTS gps_points ("
    "session_id TEXT NOT NULL,"
    "point_time INTEGER NOT NULL,"
    "is_raw INTEGER NOT NULL CHECK (is_raw IN (0, 1)),"
    "lat REAL CHECK (lat BETWEEN -90 AND 90),"
    "lon REAL CHECK (lon BETWEEN -180 AND 180),"
    "altitude_m REAL,"
    "ground_speed_kmh REAL CHECK (ground_speed_kmh >= 0),"
    "course_deg REAL CHECK (course_deg >= 0 AND course_deg < 360),"
    "fix_quality INTEGER CHECK (fix_quality >= 0),"
    "satellites_used INTEGER CHECK (satellites_used >= 0),"
    "hdop REAL CHECK (hdop >= 0),"
    "PRIMARY KEY (session_id, point_time, is_raw),"
    "FOREIGN KEY (session_id) REFERENCES sessions(session_id)"
    ");";

static const char gps_insert_sql[] =
    "INSERT INTO gps_points ("
    "session_id, point_time, is_raw, lat, lon,"
    "altitude_m, ground_speed_kmh, course_deg,"
    "fix_quality, satellites_used, hdop"
    ") VALUES ("
    "?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11"
    ") ON CONFLICT (session_id, point_time, is_raw) DO NOTHING;";

static int execute_sql(argos_sqdb *db, const char *sql)
{
    if (sqlite3_exec(db->handle, sql, NULL, NULL, NULL) != SQLITE_OK)
    {
        fprintf(stderr, "Database operation failed: %s\n", sqlite3_errmsg(db->handle));
        return -1;
    }
    return 0;
}

static int now_ms(sqlite3_int64 *out)
{
    struct timespec now;
    if (clock_gettime(CLOCK_REALTIME, &now) == -1)
    {
        perror("Cannot read system clock");
        return -1;
    }
    *out = (sqlite3_int64)now.tv_sec * 1000 + now.tv_nsec / 1000000;
    return 0;
}

static void make_session_id(char out[37])
{
    unsigned char bytes[16];
    sqlite3_randomness(sizeof bytes, bytes);
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    static const char hex[] = "0123456789abcdef";
    size_t pos = 0;
    for (size_t i = 0; i < sizeof bytes; ++i)
    {
        if (i == 4 || i == 6 || i == 8 || i == 10)
            out[pos++] = '-';
        out[pos++] = hex[bytes[i] >> 4];
        out[pos++] = hex[bytes[i] & 0x0f];
    }
    out[pos] = '\0';
}

// timegm normalizes invalid dates, so compare its result with the input.
static int point_time_ms(const gps_data_point *point, sqlite3_int64 *out)
{
    if (point->year < 1970 || point->year > 9999 ||
        point->month < 1 || point->month > 12 ||
        point->day < 1 || point->day > 31 ||
        point->hour < 0 || point->hour > 23 ||
        point->minute < 0 || point->minute > 59 ||
        !isfinite(point->second) || point->second < 0 || point->second >= 60)
        return -1;

    struct tm utc = {
        .tm_year = point->year - 1900, .tm_mon = point->month - 1, .tm_mday = point->day, .tm_hour = point->hour, .tm_min = point->minute, .tm_sec = (int)point->second};
    time_t seconds = timegm(&utc);
    if (seconds == (time_t)-1 || utc.tm_year != point->year - 1900 ||
        utc.tm_mon != point->month - 1 || utc.tm_mday != point->day)
        return -1;

    *out = (sqlite3_int64)seconds * 1000 +
           (int)((point->second - (int)point->second) * 1000 + 0.5);
    return 0;
}

static int bind_number(sqlite3_stmt *stmt, int column, bool valid, double value)
{
    if (!valid)
        return sqlite3_bind_null(stmt, column);
    // SQLite converts NaN to NULL; reject it rather than hiding invalid input.
    if (!isfinite(value))
    {
        fprintf(stderr, "GPS value for database column %d must be finite.\n", column);
        return SQLITE_MISMATCH;
    }
    return sqlite3_bind_double(stmt, column, value);
}

argos_sqdb *open_argos_sqdb(const char *path, int user_id)
{
    if (path == NULL || path[0] == '\0' || user_id < 0)
    {
        fprintf(stderr, "Database path and a nonnegative user ID are required.\n");
        return NULL;
    }

    argos_sqdb *db = calloc(1, sizeof(*db));
    if (db == NULL)
    {
        fprintf(stderr, "Cannot allocate database state.\n");
        return NULL;
    }

    int rc = sqlite3_open(path, &(db->handle));
    if (rc != SQLITE_OK)
    {
        fprintf(stderr, "Cannot open database: %s\n", sqlite3_errmsg(db->handle));
        sqlite3_close(db->handle);
        free(db);
        return NULL;
    }

    sqlite3_stmt *session = NULL;
    sqlite3_int64 started_at;
    if (sqlite3_busy_timeout(db->handle, 5000) != SQLITE_OK ||
        execute_sql(db, "PRAGMA foreign_keys = ON;") == -1 ||
        execute_sql(db, "PRAGMA synchronous = FULL;") == -1 ||
        now_ms(&started_at) == -1 || execute_sql(db, "BEGIN IMMEDIATE;") == -1)
        goto fail;

    if (execute_sql(db, sessions_sql) == -1 || execute_sql(db, gps_points_sql) == -1)
        goto fail;
    make_session_id(db->session_id);
    if (sqlite3_prepare_v2(db->handle,
                           "INSERT INTO sessions (session_id, user_id, started_at) VALUES (?1, ?2, ?3);",
                           -1, &session, NULL) != SQLITE_OK ||
        sqlite3_bind_text(session, 1, db->session_id, -1, SQLITE_STATIC) != SQLITE_OK ||
        sqlite3_bind_int(session, 2, user_id) != SQLITE_OK ||
        sqlite3_bind_int64(session, 3, started_at) != SQLITE_OK ||
        sqlite3_step(session) != SQLITE_DONE)
        goto fail;
    sqlite3_finalize(session);
    session = NULL;

    if (sqlite3_prepare_v2(db->handle, gps_insert_sql, -1, &db->insert, NULL) != SQLITE_OK ||
        execute_sql(db, "COMMIT;") == -1)
        goto fail;
    return db;

fail:
    fprintf(stderr, "Cannot initialize database: %s\n", sqlite3_errmsg(db->handle));
    sqlite3_finalize(session);
    sqlite3_finalize(db->insert);
    if (!sqlite3_get_autocommit(db->handle))
        execute_sql(db, "ROLLBACK;");
    sqlite3_close(db->handle);
    free(db);
    return NULL;
}

const char *argos_sqdb_session_id(const argos_sqdb *db)
{
    return db == NULL ? NULL : db->session_id;
}

int write_argos_sqdb(argos_sqdb *db, const gps_data_point *points, size_t count)
{
    if (db == NULL || (count > 0 && points == NULL))
        return -1;
    if (count == 0)
        return 0;
    if (execute_sql(db, "BEGIN IMMEDIATE;") == -1)
        return -1;

    sqlite3_int64 fallback_ms = db->last_fallback_ms;
    for (size_t i = 0; i < count; ++i)
    {
        const gps_data_point *p = &points[i];
        sqlite3_int64 timestamp;
        if (p->datetime_valid)
        {
            if (point_time_ms(p, &timestamp) == -1)
            {
                fprintf(stderr, "Invalid GPS date/time in batch at index %zu.\n", i);
                goto fail;
            }
        }
        else
        {
            if (now_ms(&timestamp) == -1)
                goto fail;
            // Keep untimed points distinct when a batch is written in one millisecond.
            if (timestamp <= fallback_ms)
                timestamp = fallback_ms + 1;
            fallback_ms = timestamp;
        }

        sqlite3_stmt *stmt = db->insert;
        if (sqlite3_bind_text(stmt, 1, db->session_id, -1, SQLITE_STATIC) != SQLITE_OK ||
            sqlite3_bind_int64(stmt, 2, timestamp) != SQLITE_OK ||
            sqlite3_bind_int(stmt, 3, 1) != SQLITE_OK ||
            bind_number(stmt, 4, p->position_valid, p->latitude_deg) != SQLITE_OK ||
            bind_number(stmt, 5, p->position_valid, p->longitude_deg) != SQLITE_OK ||
            bind_number(stmt, 6, p->altitude_valid, p->altitude_m) != SQLITE_OK ||
            bind_number(stmt, 7, p->speed_valid, p->speed_kmh) != SQLITE_OK ||
            bind_number(stmt, 8, p->course_valid, p->course_deg) != SQLITE_OK ||
            sqlite3_bind_int(stmt, 9, p->fix_quality) != SQLITE_OK ||
            sqlite3_bind_int(stmt, 10, p->satellites_used) != SQLITE_OK ||
            bind_number(stmt, 11, p->hdop != 0, p->hdop) != SQLITE_OK ||
            sqlite3_step(stmt) != SQLITE_DONE)
        {
            fprintf(stderr, "Cannot store GPS point %zu: %s\n", i, sqlite3_errmsg(db->handle));
            goto fail;
        }
        // A fallback time may also collide with a previously stored GPS time.
        // Only actual GPS-time duplicates should be discarded.
        while (!p->datetime_valid && sqlite3_changes(db->handle) == 0)
        {
            sqlite3_reset(stmt);
            timestamp = ++fallback_ms;
            if (sqlite3_bind_int64(stmt, 2, timestamp) != SQLITE_OK ||
                sqlite3_step(stmt) != SQLITE_DONE)
            {
                fprintf(stderr, "Cannot store untimed GPS point: %s\n",
                        sqlite3_errmsg(db->handle));
                goto fail;
            }
        }
        sqlite3_reset(stmt);
        sqlite3_clear_bindings(stmt);
    }
    if (execute_sql(db, "COMMIT;") == -1)
        goto fail;
    db->last_fallback_ms = fallback_ms;
    return 0;

fail:
    sqlite3_reset(db->insert);
    sqlite3_clear_bindings(db->insert);
    if (!sqlite3_get_autocommit(db->handle))
        execute_sql(db, "ROLLBACK;");
    return -1;
}

int close_argos_sqdb(argos_sqdb *db)
{
    if (db == NULL)
        return 0;
    int result = 0;
    sqlite3_stmt *session = NULL;
    sqlite3_int64 ended_at;
    if (now_ms(&ended_at) == -1 ||
        sqlite3_prepare_v2(db->handle,
                           "UPDATE sessions SET ended_at = ?1 WHERE session_id = ?2;",
                           -1, &session, NULL) != SQLITE_OK ||
        sqlite3_bind_int64(session, 1, ended_at) != SQLITE_OK ||
        sqlite3_bind_text(session, 2, db->session_id, -1, SQLITE_STATIC) != SQLITE_OK ||
        sqlite3_step(session) != SQLITE_DONE)
    {
        fprintf(stderr, "Cannot finish database session: %s\n", sqlite3_errmsg(db->handle));
        result = -1;
    }
    if (sqlite3_finalize(session) != SQLITE_OK)
        result = -1;
    if (sqlite3_finalize(db->insert) != SQLITE_OK)
        result = -1;
    if (sqlite3_close(db->handle) != SQLITE_OK)
        result = -1;
    free(db);
    return result;
}
