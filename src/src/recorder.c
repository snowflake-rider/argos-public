/**
 * @file recorder.c
 * @brief GPS를 즉시 SQLite에 기록하고 최근 묶음을 JSON으로 남긴다.
 *
 * 기본값은 약 1초마다 1200번 읽고, 각 점을 즉시 COMMIT하는 것이다.
 * JetStream 전송기와 OSRM 매처는 다음 읽기를 기다리지 않고 그 행을 볼 수 있다.
 * JSON은 기존처럼 60개 단위의 최근 묶음과 종료 시 남은 점들을 기록한다.
 *
 * @note 강제 종료나 전원 차단 때는 정리 코드가 실행되지 않을 수 있다.
 * 아직 COMMIT되지 않은 현재 점은 사라질 수 있다.
 */
#define _POSIX_C_SOURCE 200809L
#include "gps_data.h"
#include "json_writer.h"
#include "recorder_db.h"
#include "find_module.h"
#include "uwb_recorder.h"
#include "gpsd_reader.h"
#include "sim.h"
#include <errno.h>
#include <limits.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

// 한 세션에서 몇 번 읽을지. 입력이 약 1초에 한 번 반환하므로 초 단위와 거의 같다.
// 20분 = 20 * 60 = 1200번
#define READ_COUNT (20 * 60)

// JSON 스냅샷에 담을 개수. SQLite는 이 묶음을 기다리지 않고 매 점 저장한다.
#define BATCH_SIZE 60

// 저장할 데이터베이스 파일 (프로그램을 실행한 곳에 만들어진다)
#define DB_PATH "gps.db"

// 최근 묶음을 JSON으로도 남긴다. 다음 매크로 정의를 제거하면 조건부 컴파일에서 빠진다.
// 전체 기록은 데이터베이스에 있고, 이 파일에는 가장 최근 묶음만 들어간다.
#define WRITE_JSON_SNAPSHOT
#define JSON_PATH "gps.json"

// 신호 처리 함수와 반복문이 공유하는 종료 요청 표시.
static volatile sig_atomic_t stopping;

/**
 * @brief 종료 요청을 표시하고 저장 작업은 정상 실행 흐름에 맡긴다.
 */
static void stop_recording(int sig) { (void)sig; stopping = 1; }
// 이미 SQLite에 저장된 최근 점들만 JSON 스냅샷용으로 모아 둔다.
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

/**
 * @brief 입력 옵션을 해석하고 읽기·즉시 저장·JSON 스냅샷·자원 정리를 수행한다.
 * @note DB 저장이 성공한 뒤 JSON 쓰기가 실패할 수도 있다.
 * 이 경우 DB에 저장된 행은 남아 있으며 프로그램은 실패 상태로 종료한다.
 */
int main(int argc, char **argv)
{
    bool simulate = false, no_uwb = false;
    const char *sim_path = NULL;
    int read_count = READ_COUNT;
    const char *db_path = DB_PATH, *json_path = JSON_PATH;
    const char *gpsd_port = "2947";
    const char *gpsd_device = NULL;
    module_inventory modules;
    for (int i = 1; i < argc; ++i) {
        if (strcmp(argv[i], "--help") == 0) {
            puts("gps-recorder [--sim] [--gpsd-port PORT] [--gpsd-device PATH]\n"
                 "             [--sim-file PATH] [--count N] [--db PATH] [--json PATH]\n"
                 "             [--no-uwb] (otherwise record the registered UWB peer when present)\n"
                 "Defaults: localhost GPSD, 1200 samples, per-point SQLite commits, 60-point JSON snapshots.");
            return EXIT_SUCCESS;
        }
        if (strcmp(argv[i], "--sim") == 0) { simulate = true; continue; }
        if (strcmp(argv[i], "--no-uwb") == 0) { no_uwb = true; continue; }
        if (i + 1 >= argc) { fprintf(stderr, "Missing argument: %s\n", argv[i]); return EXIT_FAILURE; }
        const char *option = argv[i], *value = argv[++i];
        if (strcmp(option, "--sim-file") == 0) { sim_path = value; simulate = true; }
        else if (strcmp(option, "--db") == 0) db_path = value;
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
    if (simulate) {
        if (prepare_sim(sim_path) != 0) { perror("Cannot initialize simulator"); return EXIT_FAILURE; }
    } else {
        find_module_options options = {.gpsd_port = gpsd_port, .gps_device = gpsd_device};
        if (find_modules(&options, &modules) < 0) { perror("find_modules"); return EXIT_FAILURE; }
        find_module_print(stderr, &modules);
        if (!find_module_has_port(&modules.gps)) {
            fprintf(stderr, "No unique GPS source; check GPSD or supply --gpsd-device PATH.\n");
            return EXIT_FAILURE;
        }
        if (prepare_gpsd_reader(gpsd_port, modules.gps.path) != 0) return EXIT_FAILURE;
    }

    char session[64];
    make_session_id(session, sizeof session);

    // 데이터베이스를 먼저 연다. 20분을 측정한 뒤에 열다가 실패하면 그 20분을 잃는다.
    gps_db *db = open_gps_db(db_path, session);
    if (db == NULL)
    {
        if (simulate) close_sim();
        else close_gpsd_reader();
        return EXIT_FAILURE;
    }
    printf("세션 %s을 %s에 기록한다. (backend=%s)\n", session, db_path,
           simulate ? "sim" : "gpsd");

    uwb_recorder *uwb = NULL;
    if (!simulate && !no_uwb && find_module_has_port(&modules.uwb)) {
        uint16_t peer = !strcmp(modules.profile, "pi0805") ? 0xAA02 : 0xAA01;
        uwb = uwb_recorder_start(modules.uwb.path, db_path, session, peer);
        if (!uwb) fprintf(stderr, "UWB recorder unavailable: %s; GPS continues\n", strerror(errno));
    } else if (!simulate && !no_uwb) {
        fprintf(stderr, "UWB missing or ambiguous; GPS recording continues\n");
    }

    size_t batch_count = 0; // 지금 배열에 모아둔 개수
    size_t saved = 0;       // 데이터베이스에 저장을 마친 개수
    bool failed = false;
    bool read_failed = false;

    for (int i = 0; i < read_count && !stopping; ++i)
    {
        int read_result = simulate ? read_sim(&gdp[batch_count]) : read_gpsd(&gdp[batch_count]);
        if (read_result == 1) break;
        if (read_result == -1)
        {
            read_failed = !stopping;
            break;
        }
        if (stopping) break;
        printf("위치 유효: %d, 위도: %.6f, 경도: %.6f, 위성: %d, 시간 유효: %d\n",
               gdp[batch_count].position_valid, gdp[batch_count].latitude_deg,
               gdp[batch_count].longitude_deg, gdp[batch_count].satellites_used,
               gdp[batch_count].datetime_valid);
        // 먼저 COMMIT한다. 전송기와 매처가 1분치 JSON 묶음을 기다리면 안 된다.
        if (write_gps_db(db, &gdp[batch_count], 1) == -1)
        {
            failed = true;
            break;
        }
        ++saved;
        ++batch_count;

        // JSON 파일의 기존 60개 스냅샷 형식은 유지한다.
        if (batch_count == BATCH_SIZE)
        {
#ifdef WRITE_JSON_SNAPSHOT
            if (write_gps_json(json_path, gdp, batch_count) == -1) { failed = true; break; }
#endif
            batch_count = 0;
            printf("  ...%zu개 저장함\n", saved);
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
    if (simulate) close_sim();
    else close_gpsd_reader();

    uwb_recorder_stop(uwb);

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
