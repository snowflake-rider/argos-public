#include "gps_reader.h"
#include "json_writer.h"
#include "recorder_db.h"
#include "device_enumerator.h"
#include "gpsd_reader.h"
#include <errno.h>
#include <limits.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

// 한 세션에서 몇 번 읽을지. read_gps가 1초에 한 번 돌아오므로 초 단위와 거의 같다.
// 20분 = 20 * 60 = 1200번
#define READ_COUNT (20 * 60)

// 몇 개를 모아서 한 번에 저장할지.
// 1초에 한 번씩 따로 저장하면 SD 카드가 빨리 닳는다. 60개(1분치)를 모아 한 번에 저장한다.
// 전원이 갑자기 꺼지면 아직 저장 안 한 1분치만 잃는다.
#define BATCH_SIZE 60

// 저장할 데이터베이스 파일 (프로그램을 실행한 곳에 만들어진다)
#define DB_PATH "gps.db"

// 마지막 묶음을 눈으로 확인하려고 JSON으로도 남긴다. 필요 없으면 이 줄을 지우면 된다.
// 전체 기록은 데이터베이스에 있고, 이 파일에는 가장 최근 묶음만 들어간다.
#define WRITE_JSON_SNAPSHOT
#define JSON_PATH "gps.json"

// Static data for reading GPS sensor
static int gps_sensor_fd = -1;
static volatile sig_atomic_t stopping;

static void stop_recording(int sig) { (void)sig; stopping = 1; }
// 측정값을 모아둘 배열. BATCH_SIZE만큼 차면 데이터베이스에 저장하고 다시 처음부터 채운다.
// READ_COUNT 전체를 담아두지 않는 이유: 1200개를 메모리에 들고 있다가 마지막에 저장하면,
// 중간에 전원이 꺼질 때 20분치를 전부 잃는다.
static gps_data_point gdp[BATCH_SIZE];

/**
 * @brief 이번 세션의 이름을 만든다. (예: "20261007T142233Z-003a1f")
 *
 * @param[out] out  이름을 담을 곳
 * @param[in]  size out의 크기
 *
 * @note 앞은 시작한 UTC 시각, 뒤는 프로세스 번호다. logger.py가 파일 이름에 쓰는
 *       모양과 같게 맞췄다. 같은 데이터베이스에 두 프로그램의 기록이 섞여 들어가도
 *       session으로 구분할 수 있다.
 */
static void make_session_id(char *out, size_t size)
{
    time_t now = time(NULL);
    struct tm utc;
    // gmtime_r: time_t를 UTC 기준 날짜/시간 칸으로 쪼갠다.
    // 이름이 비슷한 localtime_r은 이 컴퓨터의 표준시로 쪼개므로 여기서는 쓰지 않는다.
    gmtime_r(&now, &utc);

    char stamp[32];
    // strftime: 정해진 모양의 글자로 바꾼다. %Y는 연, %m은 월, %d는 일, %H%M%S는 시분초.
    strftime(stamp, sizeof stamp, "%Y%m%dT%H%M%SZ", &utc);

    // %06x: 16진수 여섯 자리. 프로세스 번호를 짧게 적으려고 쓴다.
    snprintf(out, size, "%s-%06x", stamp, (unsigned int)getpid() & 0xffffffu);
}

int main(int argc, char **argv)
{
    bool use_gpsd = false;
    int read_count = READ_COUNT;
    const char *db_path = DB_PATH, *json_path = JSON_PATH;
    const char *gpsd_port = "2947";
    const char *gpsd_device = "/dev/serial/by-id/usb-u-blox_AG_-_www.u-blox.com_u-blox_GNSS_receiver-if00";
    for (int i = 1; i < argc; ++i) {
        if (strcmp(argv[i], "--help") == 0) {
            puts("gps-recorder [--backend nmea|gpsd] [--gpsd-port PORT] [--gpsd-device PATH]\n"
                 "             [--count N] [--db PATH] [--json PATH]\n"
                 "Defaults: direct NMEA, 1200 samples, gps.db, gps.json. GPSD is localhost-only.");
            return EXIT_SUCCESS;
        }
        if (i + 1 >= argc) { fprintf(stderr, "Missing argument: %s\n", argv[i]); return EXIT_FAILURE; }
        const char *option = argv[i], *value = argv[++i];
        if (strcmp(option, "--backend") == 0) {
            if (strcmp(value, "gpsd") == 0) use_gpsd = true;
            else if (strcmp(value, "nmea") == 0) use_gpsd = false;
            else { fprintf(stderr, "Unknown backend: %s\n", value); return EXIT_FAILURE; }
        } else if (strcmp(option, "--db") == 0) db_path = value;
        else if (strcmp(option, "--json") == 0) json_path = value;
        else if (strcmp(option, "--gpsd-device") == 0) gpsd_device = value;
        else if (strcmp(option, "--count") == 0 || strcmp(option, "--gpsd-port") == 0) {
            char *end;
            errno = 0;
            long number = strtol(value, &end, 10);
            if (errno || *end || end == value || number <= 0 || number > INT_MAX
                || (strcmp(option, "--gpsd-port") == 0 && number > 65535)) {
                fprintf(stderr, "Invalid numeric argument: %s\n", value); return EXIT_FAILURE;
            }
            if (strcmp(option, "--count") == 0) read_count = (int)number;
            else gpsd_port = value;
        } else { fprintf(stderr, "Unknown option: %s\n", option); return EXIT_FAILURE; }
    }
    signal(SIGINT, stop_recording);
    signal(SIGTERM, stop_recording);
    signal(SIGPIPE, SIG_IGN);
#ifdef DEBUG
    if (list_devices("/dev/") != EXIT_SUCCESS)
    {
        return EXIT_FAILURE;
    }
#endif
    if (use_gpsd) {
        if (prepare_gpsd_reader(gpsd_port, gpsd_device) != 0) return EXIT_FAILURE;
    } else gps_sensor_fd = prepare_gps_sensor();
#ifdef CHECK
    if (gps_sensor_fd >= 0)
    {
        printf("GPS Sensor Ready!");
    }
#endif
    if (!use_gpsd && gps_sensor_fd == -1)
    {
        return EXIT_FAILURE;
    }

    char session[64];
    make_session_id(session, sizeof session);

    // 데이터베이스를 먼저 연다. 20분을 측정한 뒤에 열다가 실패하면 그 20분을 잃는다.
    gps_db *db = open_gps_db(db_path, session);
    if (db == NULL)
    {
        if (use_gpsd) close_gpsd_reader(); else close(gps_sensor_fd);
        return EXIT_FAILURE;
    }
    printf("세션 %s을 %s에 기록한다. (backend=%s)\n", session, db_path, use_gpsd ? "gpsd" : "nmea");

    size_t batch_count = 0; // 지금 배열에 모아둔 개수
    size_t saved = 0;       // 데이터베이스에 저장을 마친 개수
    bool failed = false;
    bool read_failed = false;

    for (int i = 0; i < read_count && !stopping; ++i)
    {
        if ((use_gpsd ? read_gpsd(&gdp[batch_count]) : read_gps(gps_sensor_fd, &gdp[batch_count])) == -1)
        {
            read_failed = true;
            break;
        }
        printf("위치 유효: %d, 위도: %.6f, 경도: %.6f, 위성: %d, 시간 유효: %d\n",
               gdp[batch_count].position_valid, gdp[batch_count].latitude_deg,
               gdp[batch_count].longitude_deg, gdp[batch_count].satellites_used,
               gdp[batch_count].datetime_valid);
        ++batch_count;

        // 1분치가 모였으면 한 덩어리로 저장하고 배열을 다시 비운다.
        if (batch_count == BATCH_SIZE)
        {
            if (write_gps_db(db, gdp, batch_count) == -1)
            {
                failed = true;
                break;
            }
            saved += batch_count;
#ifdef WRITE_JSON_SNAPSHOT
            if (write_gps_json(json_path, gdp, batch_count) == -1) { failed = true; break; }
#endif
            batch_count = 0;
            printf("  ...%zu개 저장함\n", saved);
        }
    }

    // 배열에 남아 있는 것도 저장한다. 안 하면 마지막 1분치가 사라진다.
    if (!failed && batch_count > 0)
    {
        if (write_gps_db(db, gdp, batch_count) == -1)
        {
            failed = true;
        }
        else
        {
            saved += batch_count;
        }
    }

#ifdef WRITE_JSON_SNAPSHOT
    // 가장 최근 묶음만 JSON으로 남긴다. 눈으로 확인하는 용도다.
    if (batch_count > 0)
    {
        if (write_gps_json(json_path, gdp, batch_count) == -1) failed = true;
    }
#endif

    // 읽기가 끝났으니 연결을 닫는다.
    if (use_gpsd) close_gpsd_reader(); else close(gps_sensor_fd);

    if (close_gps_db(db) == -1)
    {
        return EXIT_FAILURE;
    }

    if (failed || read_failed)
    {
        fprintf(stderr, "저장에 실패했다. %zu개까지는 저장되어 있다.\n", saved);
        return EXIT_FAILURE;
    }

    printf("%zu개의 측정값을 %s에 저장했다. (세션 %s)\n", saved, db_path, session);
    return EXIT_SUCCESS;
}
