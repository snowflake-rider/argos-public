// timegm을 쓰려면 이 줄이 다른 #include보다 먼저 와야 한다.
// timegm은 C 표준이 아니라 리눅스가 더해준 함수라서, 쓰겠다고 미리 알려줘야 한다.
#define _GNU_SOURCE

#include "db_writer.h"
#include <sqlite3.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

/**
 * @brief 열어둔 데이터베이스와, 미리 준비해둔 INSERT 문장을 함께 들고 있는다.
 *
 * @note insert를 매번 새로 만들지 않고 한 번 만들어 재사용한다.
 *       SQL은 글자이므로 데이터베이스가 읽고 해석해야 하는데, 그 해석을 한 번만 하고
 *       숫자만 바꿔 끼우는 것이다. 1200번 저장하면 해석도 1200번 하던 것을 1번으로 줄인다.
 */
struct gps_db
{
    sqlite3 *handle;       // 데이터베이스 연결
    sqlite3_stmt *insert;  // 미리 해석해둔 INSERT 문장
    char session[64];      // 이번 묶음의 이름
};

/* ---------------------------------------------------------------------------
 * 1층: 표의 모양 (schema)
 *
 * 여기서는 "데이터를 어떤 칸에 담을지"만 정한다.
 * 어떻게 넣을지는 아래 층에서 정한다.
 * ------------------------------------------------------------------------- */

// 스키마 판 번호. 칸을 더하거나 빼거나 이름을 바꿀 때마다 1씩 올린다.
//
// 왜 필요한가: CREATE TABLE IF NOT EXISTS는 이사(migration)가 아니다.
// 옛 모양의 fix 표가 들어 있는 파일을 열면, 이 SQL은 "이미 있다"며 아무것도 하지 않고
// 옛 표가 그대로 쓰인다. 그러면 INSERT가 칸 수가 안 맞아 매번 실패한다.
// 번호를 확인해서, 모르는 판이면 조용히 망가지는 대신 열지 않고 알린다.
#define SCHEMA_VERSION 1

// 연결을 열 때마다 다시 정해주는 설정.
// PRAGMA는 표를 만드는 것이 아니라 SQLite의 동작 방식을 바꾸는 명령이다.
// 그래서 표를 만드는 SQL과 섞지 않고 따로 둔다.
static const char *CONNECTION_SQL =
    // WAL: 저장할 때 원본 파일을 바로 고치지 않고 옆의 기록장에 먼저 적는 방식.
    //      전원이 갑자기 꺼져도 파일이 깨지지 않고, 다음에 열 때 자동으로 복구된다.
    //      이 설정만은 파일에 남아서, 다음에 열 때도 WAL인 채로 열린다.
    "PRAGMA journal_mode=WAL;"
    // FULL: COMMIT할 때마다 저장 장치에 확실히 적었는지 확인하고 넘어간다.
    //       1분에 한 번만 COMMIT하므로 느려지지 않고, 전원이 꺼져도 잃는 게 없다.
    //       이 설정은 파일에 남지 않으므로 열 때마다 다시 정해야 한다.
    "PRAGMA synchronous=FULL;";

// 표를 만드는 SQL. IF NOT EXISTS를 붙여서, 이미 있으면 그냥 넘어가게 한다.
//
// 자료형
//   INTEGER: 정수        REAL: 소수점 있는 수        TEXT: 글자
//   NOT NULL: 이 칸은 반드시 값이 있어야 한다는 뜻
//
// id INTEGER PRIMARY KEY:
//   SQLite에서 이 이름은 숨은 번호(rowid)에 붙이는 별명이다. 칸이 하나 더 생기는 것이
//   아니라, 원래 있던 번호를 이름으로 부를 수 있게 되는 것이다.
//   별명을 붙여두면 VACUUM(파일 정리)을 해도 번호가 바뀌지 않는다.
//   별명이 없으면 VACUUM이 번호를 다시 매길 수 있어서, 그 번호로 이 줄을 가리키던
//   다른 기록이 엉뚱한 줄을 가리키게 된다.
//
// ts_ms만 NULL을 허용한다:
//   실내에서는 위성 시각을 못 받아서 "모른다"가 된다. 0으로 두면 1970년이라는
//   뜻이 되어버리므로 NULL로 둔다.
static const char *SCHEMA_SQL =
    "CREATE TABLE IF NOT EXISTS fix ("
    "  id              INTEGER PRIMARY KEY," // 줄 번호 (rowid의 별명)
    "  session         TEXT    NOT NULL,"    // 측정 묶음의 이름
    "  ts_ms           INTEGER,"             // GPS가 알려준 UTC 시각 (1970년부터 센 밀리초)
    "  recorded_at_ms  INTEGER NOT NULL,"    // 라즈베리파이 자신의 시계
    "  fix_valid       INTEGER NOT NULL,"    // 위치를 잡았는지 (1 또는 0)
    "  latitude        REAL,"
    "  longitude       REAL,"
    "  altitude_m      REAL,"
    "  speed_kmh       REAL,"
    "  course_deg      REAL,"
    "  satellites_used INTEGER NOT NULL,"
    "  hdop            REAL,"
    "  fix_quality     INTEGER NOT NULL"
    ");"
    // 색인(index): 책의 찾아보기와 같다. "이 시간대의 측정값"을 찾을 때
    // 전부 훑지 않고 바로 찾아가게 해준다.
    //
    // 두 개를 두는 이유:
    //   idx_fix_session은 "이번 세션을 시간 순으로"를 빠르게 한다.
    //   idx_fix_ts는 세션을 가리지 않고 "이 시간대 전체"를 빠르게 한다.
    //   앞의 것으로 뒤의 것을 대신할 수 없다. 찾아보기는 앞 칸부터 차례로 봐야
    //   쓸 수 있어서, session을 모르면 (session, ts_ms) 색인은 도움이 안 된다.
    "CREATE INDEX IF NOT EXISTS idx_fix_ts      ON fix(ts_ms);"
    "CREATE INDEX IF NOT EXISTS idx_fix_session ON fix(session, ts_ms);"
    // 보기(view): 저장된 숫자를 사람이 읽기 좋게 바꿔서 보여주는 가상의 표.
    // 실제로 데이터를 또 저장하는 것은 아니다.
    "CREATE VIEW IF NOT EXISTS fix_readable AS"
    "  SELECT id, session,"
    "         strftime('%Y-%m-%dT%H:%M:%fZ', ts_ms/1000.0, 'unixepoch') AS utc,"
    "         fix_valid, latitude, longitude, altitude_m, speed_kmh,"
    "         course_deg, satellites_used, hdop, fix_quality"
    "  FROM fix;";

// 측정값 하나를 넣는 SQL. 물음표 자리에 나중에 값을 끼워 넣는다.
//
// id는 적지 않는다. 안 적으면 SQLite가 다음 번호를 알아서 붙여준다.
//
// 왜 물음표를 쓰나: 값을 글자로 이어 붙여 SQL을 만들면, 값에 따옴표 같은 글자가
// 섞였을 때 SQL이 깨진다. 물음표 자리에 따로 끼워 넣으면 값은 항상 값으로만 다뤄진다.
static const char *INSERT_SQL =
    "INSERT INTO fix ("
    " session, ts_ms, recorded_at_ms, fix_valid,"
    " latitude, longitude, altitude_m, speed_kmh, course_deg,"
    " satellites_used, hdop, fix_quality"
    ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?)";

/**
 * @brief 값이 유효하면 숫자로 끼워 넣고, 모르는 값이면 NULL로 끼워 넣는다.
 *
 * @param[in,out] stmt  준비해둔 SQL 문장
 * @param[in]     index 몇 번째 물음표인지 (1부터 시작한다)
 * @param[in]     valid 값이 유효한지 (예: gdp->position_valid)
 * @param[in]     value 넣을 숫자
 *
 * @retval SQLITE_OK 넣었다.
 *
 * @note json_writer.c의 write_number_or_null과 같은 판단을 한다.
 *       모르는 값을 0으로 넣으면 "모른다"가 아니라 "0이다"라는 뜻이 되어버린다.
 */
static int bind_number_or_null(sqlite3_stmt *stmt, int index, bool valid, double value)
{
    if (valid)
    {
        return sqlite3_bind_double(stmt, index, value);
    }
    return sqlite3_bind_null(stmt, index);
}

/**
 * @brief GPS가 알려준 날짜와 시간을 1970년부터 센 밀리초로 바꾼다.
 *
 * @param[in]  gdp    측정값
 * @param[out] out_ms 바꾼 결과를 담을 곳
 *
 * @retval true  바꿨다.
 * @retval false 시간을 아직 모르거나(datetime_valid가 false), 날짜가 이상한 값이다.
 *
 * @note timegm은 받은 날짜를 UTC로 보고 계산한다. 비슷한 이름의 mktime은 이 컴퓨터의
 *       표준시(한국이면 +9시간)로 보기 때문에, 그걸 쓰면 9시간 어긋난 값이 저장된다.
 *       GPS는 항상 UTC로 알려주므로 timegm이 맞다.
 *
 * @par 예제
 * @code
 * // 2026-10-07T05:40:22.50Z
 * long long ms;
 * point_epoch_ms(gdp, &ms); // true, ms = 1791351622500
 * @endcode
 */
static bool point_epoch_ms(const gps_data_point *gdp, long long *out_ms)
{
    if (!(gdp->datetime_valid))
    {
        return false;
    }

    // struct tm: 날짜와 시간을 칸별로 담는 상자.
    // memset으로 0을 채워 비워두고 시작한다. 안 쓰는 칸에 쓰레기값이 남아 있으면 안 된다.
    struct tm parts;
    memset(&parts, 0, sizeof parts);
    parts.tm_year = gdp->year - 1900; // 1900년부터 센 해로 넣어야 한다
    parts.tm_mon = gdp->month - 1;    // 달은 0부터 센다 (1월이 0)
    parts.tm_mday = gdp->day;
    parts.tm_hour = gdp->hour;
    parts.tm_min = gdp->minute;
    // 초는 아래에서 밀리초로 따로 더한다. 여기에 넣으면 소수점 아래가 버려진다.
    parts.tm_sec = 0;

    time_t whole = timegm(&parts);
    if (whole == (time_t)-1)
    {
        return false;
    }

    // 1초 = 1000밀리초. 0.5를 더하고 자르는 것은 가장 가까운 정수로 반올림하려는 것이다.
    // (19.999초가 19999가 아니라 20000이 되게 한다.)
    *out_ms = (long long)whole * 1000 + (long long)(gdp->second * 1000.0 + 0.5);
    return true;
}

/**
 * @brief 지금 이 컴퓨터의 시계를 1970년부터 센 밀리초로 읽는다.
 *
 * @return 읽은 밀리초. 읽지 못하면 0.
 *
 * @note GPS 시각(ts_ms)과 따로 저장한다. 둘을 비교하면 파이의 시계가 얼마나
 *       틀어져 있는지 알 수 있고, 실내처럼 GPS 시각이 없을 때도 순서는 알 수 있다.
 */
static long long host_epoch_ms(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_REALTIME, &now) != 0)
    {
        return 0;
    }
    // tv_nsec은 나노초(10억분의 1초)다. 1000000으로 나누면 밀리초가 된다.
    return (long long)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

/**
 * @brief 측정값 하나를 준비해둔 INSERT 문장에 끼워 넣고 실행한다.
 *
 * @param[in,out] db  데이터베이스 손잡이
 * @param[in]     gdp 측정값
 *
 * @retval  0 넣었다.
 * @retval -1 넣는 데 실패했다.
 */
static int insert_one_point(gps_db *db, const gps_data_point *gdp)
{
    sqlite3_stmt *stmt = db->insert;

    // reset: 지난번에 실행한 상태를 지우고 처음부터 쓸 수 있게 되돌린다.
    // clear_bindings: 지난번에 끼워 넣은 값을 모두 비운다.
    // 비우지 않으면 이번에 안 채운 자리에 지난번 값이 남는다.
    sqlite3_reset(stmt);
    sqlite3_clear_bindings(stmt);

    // 물음표 번호는 INSERT_SQL에 적은 칸 순서와 같다. (1부터 시작)
    //  1 session          2 ts_ms       3 recorded_at_ms  4 fix_valid
    //  5 latitude         6 longitude   7 altitude_m      8 speed_kmh
    //  9 course_deg      10 satellites_used               11 hdop
    // 12 fix_quality
    //
    // SQLITE_STATIC: 이 글자는 문장을 실행하는 동안 그대로 있으니 복사하지 말라는 뜻.
    // db->session은 db가 살아 있는 동안 안 움직이므로 복사가 필요 없다.
    sqlite3_bind_text(stmt, 1, db->session, -1, SQLITE_STATIC);

    long long ts_ms = 0;
    if (point_epoch_ms(gdp, &ts_ms))
    {
        sqlite3_bind_int64(stmt, 2, ts_ms);
    }
    else
    {
        // 시간을 아직 모를 때는 NULL로 둔다. 0으로 두면 1970년이라는 뜻이 되어버린다.
        sqlite3_bind_null(stmt, 2);
    }

    sqlite3_bind_int64(stmt, 3, host_epoch_ms());

    // SQL에는 true/false가 없으므로 1과 0으로 넣는다.
    sqlite3_bind_int(stmt, 4, gdp->position_valid ? 1 : 0);

    bind_number_or_null(stmt, 5, gdp->position_valid, gdp->latitude_deg);
    bind_number_or_null(stmt, 6, gdp->position_valid, gdp->longitude_deg);
    bind_number_or_null(stmt, 7, gdp->altitude_valid, gdp->altitude_m);
    bind_number_or_null(stmt, 8, gdp->speed_valid, gdp->speed_kmh);
    bind_number_or_null(stmt, 9, gdp->course_valid, gdp->course_deg);

    // 위성 수와 상태 코드는 위치를 못 잡았을 때도 0이 진짜 값이다. (0개를 썼다는 뜻)
    sqlite3_bind_int(stmt, 10, gdp->satellites_used);

    // hdop은 0일 수가 없는 값이라서, 0이면 아직 모른다는 뜻으로 보고 NULL로 넣는다.
    bind_number_or_null(stmt, 11, gdp->hdop > 0, gdp->hdop);

    sqlite3_bind_int(stmt, 12, gdp->fix_quality);

    // step: 준비한 문장을 실제로 실행한다.
    // INSERT는 돌려줄 결과가 없으므로, 끝까지 잘 됐으면 SQLITE_DONE이 나온다.
    if (sqlite3_step(stmt) != SQLITE_DONE)
    {
        fprintf(stderr, "Failed to insert fix: %s\n", sqlite3_errmsg(db->handle));
        return -1;
    }

    return 0;
}

/**
 * @brief 숫자 하나를 돌려주는 SQL을 실행해서 그 숫자를 읽는다.
 *
 * @param[in,out] db  데이터베이스 손잡이
 * @param[in]     sql 숫자 한 칸, 한 줄을 돌려주는 SQL (예: "PRAGMA user_version")
 * @param[out]    out 읽은 숫자를 담을 곳
 *
 * @retval  0 읽었다.
 * @retval -1 SQL이 틀렸거나 돌려준 줄이 없다.
 *
 * @note sqlite3_exec는 결과를 버리기 때문에 값을 읽을 때는 쓸 수 없다.
 *       그래서 prepare - step - finalize를 직접 밟는다.
 */
static int query_int(gps_db *db, const char *sql, int *out)
{
    sqlite3_stmt *stmt = NULL;
    if (sqlite3_prepare_v2(db->handle, sql, -1, &stmt, NULL) != SQLITE_OK)
    {
        fprintf(stderr, "Failed to prepare '%s': %s\n", sql, sqlite3_errmsg(db->handle));
        return -1;
    }

    // step이 SQLITE_ROW를 돌려주면 읽을 줄이 하나 있다는 뜻이다.
    // (INSERT는 돌려줄 줄이 없어서 SQLITE_DONE이 바로 나왔다.)
    int rc = sqlite3_step(stmt);
    if (rc == SQLITE_ROW)
    {
        *out = sqlite3_column_int(stmt, 0); // 칸 번호는 0부터 센다
    }
    sqlite3_finalize(stmt);

    return (rc == SQLITE_ROW) ? 0 : -1;
}

/**
 * @brief 표가 있으면 판 번호를 확인하고, 없으면 표를 만들고 번호를 적는다.
 *
 * @param[in,out] db 데이터베이스 손잡이
 *
 * @retval  0 이 프로그램이 다룰 수 있는 파일이다.
 * @retval -1 모르는 판의 파일이거나, 표를 만들지 못했다.
 *
 * @par 세 가지 경우
 * - 새 파일: fix 표가 없다. 표를 만들고 번호를 SCHEMA_VERSION으로 적는다.
 * - 같은 판: 번호가 SCHEMA_VERSION이다. 그대로 쓴다.
 * - 다른 판: 번호가 다르다. 열지 않는다.
 *
 * @note 마지막 경우를 왜 막는가: 옛 모양의 표가 들어 있는 파일에 CREATE TABLE
 *       IF NOT EXISTS를 실행하면 아무 일도 일어나지 않고 옛 표가 그대로 쓰인다.
 *       그러면 열기는 성공하고 INSERT만 1200번 실패한다. 20분을 측정한 뒤에야
 *       알게 되는 것보다, 열 때 바로 알려주는 편이 낫다.
 *       (판 번호가 없던 시절에 만든 파일도 번호가 0이므로 여기서 걸러진다.)
 */
static int prepare_schema(gps_db *db)
{
    // sqlite_master: SQLite가 스스로 들고 있는 "무슨 표가 있는지" 목록.
    int fix_exists = 0;
    if (query_int(db,
                  "SELECT COUNT(*) FROM sqlite_master"
                  " WHERE type='table' AND name='fix'",
                  &fix_exists) != 0)
    {
        return -1;
    }

    if (fix_exists)
    {
        // user_version: SQLite가 쓰지 않고 프로그램이 마음대로 쓰라고 비워둔 숫자 한 칸.
        int version = 0;
        if (query_int(db, "PRAGMA user_version", &version) != 0)
        {
            return -1;
        }
        if (version != SCHEMA_VERSION)
        {
            fprintf(stderr,
                    "Database schema version %d, expected %d."
                    " Move the old file aside or migrate it.\n",
                    version, SCHEMA_VERSION);
            return -1;
        }
        return 0;
    }

    char *errmsg = NULL;
    if (sqlite3_exec(db->handle, SCHEMA_SQL, NULL, NULL, &errmsg) != SQLITE_OK)
    {
        fprintf(stderr, "Failed to create schema: %s\n", errmsg);
        sqlite3_free(errmsg);
        return -1;
    }

    // PRAGMA에는 물음표를 쓸 수 없어서 번호를 글자로 만들어 붙인다.
    // SCHEMA_VERSION은 우리가 적은 숫자이므로 바깥에서 들어온 값이 섞일 일은 없다.
    char sql[64];
    snprintf(sql, sizeof sql, "PRAGMA user_version=%d", SCHEMA_VERSION);
    if (sqlite3_exec(db->handle, sql, NULL, NULL, &errmsg) != SQLITE_OK)
    {
        fprintf(stderr, "Failed to set schema version: %s\n", errmsg);
        sqlite3_free(errmsg);
        return -1;
    }

    return 0;
}

gps_db *open_gps_db(const char *path, const char *session)
{
    if (path == NULL || session == NULL)
    {
        fprintf(stderr, "path or session is NULL\n");
        return NULL;
    }

    // calloc: 메모리를 얻고 0으로 채운다. handle과 insert가 NULL로 시작해야
    // 중간에 실패해서 close_gps_db로 넘어가도 안전하다.
    gps_db *db = calloc(1, sizeof *db);
    if (db == NULL)
    {
        perror("Failed to allocate gps_db");
        return NULL;
    }

    // sqlite3_open_v2: 데이터베이스 파일을 연다.
    // READWRITE는 읽고 쓰기 위해, CREATE는 파일이 없으면 만들기 위해 붙인다.
    int rc = sqlite3_open_v2(path, &db->handle,
                             SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE, NULL);
    if (rc != SQLITE_OK)
    {
        // 열기에 실패해도 errmsg를 읽을 수 있도록 handle은 만들어져 있다.
        fprintf(stderr, "Failed to open database '%s': %s\n", path, sqlite3_errmsg(db->handle));
        close_gps_db(db);
        return NULL;
    }

    // 다른 프로그램이 쓰는 중이면 바로 포기하지 말고 5초까지 기다린다.
    // (예: 같은 파일을 sqlite3 명령으로 열어보고 있을 때)
    sqlite3_busy_timeout(db->handle, 5000);

    // sqlite3_exec: 결과를 돌려받지 않는 SQL을 그냥 실행한다.
    // 실패하면 errmsg에 이유를 글자로 담아주는데, 그 메모리는 sqlite3_free로 돌려줘야 한다.
    char *errmsg = NULL;
    if (sqlite3_exec(db->handle, CONNECTION_SQL, NULL, NULL, &errmsg) != SQLITE_OK)
    {
        fprintf(stderr, "Failed to configure connection: %s\n", errmsg);
        sqlite3_free(errmsg);
        close_gps_db(db);
        return NULL;
    }

    if (prepare_schema(db) != 0)
    {
        close_gps_db(db);
        return NULL;
    }

    // prepare_v2: SQL 글자를 미리 해석해서 실행할 수 있는 모양으로 만들어 둔다.
    if (sqlite3_prepare_v2(db->handle, INSERT_SQL, -1, &db->insert, NULL) != SQLITE_OK)
    {
        fprintf(stderr, "Failed to prepare insert: %s\n", sqlite3_errmsg(db->handle));
        close_gps_db(db);
        return NULL;
    }

    // snprintf: 정해진 칸보다 길면 잘라서 넣는다. 넘쳐서 옆을 망가뜨리지 않는다.
    snprintf(db->session, sizeof db->session, "%s", session);

    return db;
}

int write_gps_db(gps_db *db, const gps_data_point *points, size_t count)
{
    if (db == NULL || points == NULL)
    {
        fprintf(stderr, "db or points is NULL\n");
        return -1;
    }
    if (count == 0)
    {
        return 0;
    }

    char *errmsg = NULL;

    // BEGIN IMMEDIATE: 여기서부터 한 덩어리로 묶는다고 알린다.
    // IMMEDIATE를 붙이면 쓸 권리를 지금 바로 잡는다. 나중에 잡으려다 실패하는 일을 막는다.
    if (sqlite3_exec(db->handle, "BEGIN IMMEDIATE", NULL, NULL, &errmsg) != SQLITE_OK)
    {
        fprintf(stderr, "Failed to begin transaction: %s\n", errmsg);
        sqlite3_free(errmsg);
        return -1;
    }

    for (size_t i = 0; i < count; ++i)
    {
        if (insert_one_point(db, &points[i]) == -1)
        {
            // ROLLBACK: 이번 덩어리를 없었던 일로 되돌린다.
            // 반쯤 저장된 상태로 남기지 않으려는 것이다.
            sqlite3_exec(db->handle, "ROLLBACK", NULL, NULL, NULL);
            return -1;
        }
    }

    // COMMIT: 묶음을 끝내고 저장 장치에 기록한다. 여기까지 와야 실제로 저장된다.
    if (sqlite3_exec(db->handle, "COMMIT", NULL, NULL, &errmsg) != SQLITE_OK)
    {
        fprintf(stderr, "Failed to commit transaction: %s\n", errmsg);
        sqlite3_free(errmsg);
        sqlite3_exec(db->handle, "ROLLBACK", NULL, NULL, NULL);
        return -1;
    }

    return 0;
}

int close_gps_db(gps_db *db)
{
    if (db == NULL)
    {
        return 0;
    }

    // finalize: 준비해둔 문장을 치운다. 이걸 안 하면 close가 실패한다.
    if (db->insert != NULL)
    {
        sqlite3_finalize(db->insert);
    }

    int rc = SQLITE_OK;
    if (db->handle != NULL)
    {
        rc = sqlite3_close(db->handle);
    }

    free(db);

    if (rc != SQLITE_OK)
    {
        fprintf(stderr, "Failed to close database\n");
        return -1;
    }

    return 0;
}
