/**
 * @file main.c
 * @brief GPS를 읽어 protobuf 인코딩을 확인하는 스트리밍 실행 파일의 시작점이다.
 *
 * 명령행 해석 → 종료 신호 등록 → 세션 생성 → 입력 준비 → 반복 읽기 순서로 실행한다.
 * 현재 서버 전송은 연결되어 있지 않아 --dry-run을 반드시 지정해야 한다.
 * 측정값을 인코딩하고 로그를 남기지만, 파일에 저장하거나 서버로 보내지는 않는다.
 *
 * @par 입력 선택
 * 기본 입력은 GPSD다. --sim은 가상의 원형 경로를 만들고,
 * --sim-file PATH는 JSON에 들어 있는 측정값을 차례로 재생한다.
 * 로컬 파일에 실제로 기록하는 실행 파일의 시작점은 recorder.c다.
 */
#define _POSIX_C_SOURCE 200809L
#include "gps_data.h"
#include "gps_stream.h"
#include "gpsd_reader.h"
#include "find_module.h"
#include "sim.h"
#include <errno.h>
#include <limits.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static volatile sig_atomic_t stopped;

/**
 * @brief 종료 신호가 왔다는 표시만 남긴다.
 * @note 신호 처리 중에는 복잡한 작업을 하지 않는다. 실제 정리는 main 반복문을 빠져나온 뒤 한다.
 */
static void stop_stream(int signal_number)
{
    (void)signal_number;
    stopped = 1;
}

/**
 * @brief 인코딩 개수와 바이트 수를 출력하는 시험용 전송 콜백이다.
 * @param[in,out] context 인코딩한 점 수를 저장하는 size_t 변수의 주소.
 * @note 현재 main은 한 번에 한 점을 넘긴다. data를 전송하거나 저장하지 않는다.
 */
static int dry_run_sender(void *context, const uint8_t *data, size_t length)
{
    (void)data;
    size_t *count = context;
    ++*count;
    return fprintf(stderr, "Dry run: point %zu encoded (%zu bytes); not transmitted.\n",
                   *count, length) < 0
               ? -1
               : 0;
}

/**
 * @brief 실행 옵션을 검사한 뒤 선택한 입력에서 읽은 점을 하나씩 처리한다.
 * @return 정상 종료는 EXIT_SUCCESS, 인자·초기화·읽기·인코딩 오류는 EXIT_FAILURE.
 * @note --dry-run을 확인한 뒤에만 입력을 준비한다. GPS_TELEMETRY 환경 변수가
 * 있으면 상태를 JSON 줄로 표준 출력에 추가한다.
 */
int main(int argc, char *argv[])
{
    int user_id = 0;
    bool dry_run = false, have_user = false, simulate = false;
    const char *sim_path = NULL;
    const char *gpsd_port = "2947";
    const char *gpsd_device = NULL;
    module_inventory modules;
    // argv[0]은 실행 파일 이름이다. 그 뒤부터 옵션과 사용자 ID를 검사한다.
    for (int i = 1; i < argc; ++i)
    {
        const char *arg = argv[i];
        if (strcmp(arg, "--sim") == 0)
        {
            simulate = true;
            continue;
        }
        if (strcmp(arg, "--dry-run") == 0 && !dry_run)
        {
            dry_run = true;
            continue;
        }
        if (strcmp(arg, "--gpsd-port") == 0 ||
            strcmp(arg, "--gpsd-device") == 0 || strcmp(arg, "--sim-file") == 0)
        {
            if (++i == argc)
            {
                fprintf(stderr, "Missing argument: %s\n", arg);
                return EXIT_FAILURE;
            }
            const char *value = argv[i];
            if (strcmp(arg, "--sim-file") == 0)
            {
                sim_path = value;
                simulate = true;
            }
            else if (strcmp(arg, "--gpsd-device") == 0)
                gpsd_device = value;
            else
            {
                char *end;
                errno = 0;
                long port = strtol(value, &end, 10);
                if (errno || end == value || *end || port < 1 || port > 65535)
                {
                    fprintf(stderr, "Invalid GPSD port.\n");
                    return EXIT_FAILURE;
                }
                gpsd_port = value;
            }
            continue;
        }
        char *end;
        errno = 0;
        long value = strtol(arg, &end, 10);
        if (have_user || errno || end == arg || *end || value < 0 || value > INT_MAX)
        {
            fprintf(stderr, "Invalid argument or user_id: %s\n", arg);
            return EXIT_FAILURE;
        }
        user_id = (int)value;
        have_user = true;
    }
    if (!dry_run)
    {
        fprintf(stderr, "Server transport is not configured yet.\n"
                        "Usage: %s --dry-run [user_id] [--sim]\n"
                        "       [--sim-file PATH] [--gpsd-port PORT] [--gpsd-device PATH]\n",
                argv[0]);
        return EXIT_FAILURE;
    }

    // Ctrl+C(SIGINT)와 서비스 종료(SIGTERM)를 정리 가능한 종료 요청으로 받는다.
    struct sigaction action = {0};
    action.sa_handler = stop_stream;
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGINT, &action, NULL) == -1 || sigaction(SIGTERM, &action, NULL) == -1)
    {
        perror("Cannot install shutdown handlers");
        return EXIT_FAILURE;
    }

    // 출력 파이프가 닫혀도 즉시 죽지 않고 쓰기 오류로 처리할 수 있게 한다.
    signal(SIGPIPE, SIG_IGN);
    size_t encoded = 0;
    gps_stream stream;
    if (init_gps_stream(&stream, user_id, dry_run_sender, &encoded) == -1)
        return EXIT_FAILURE;
    if (simulate)
    {
        if (prepare_sim(sim_path) != 0)
        {
            perror("Cannot initialize simulator");
            return EXIT_FAILURE;
        }
        fprintf(stderr, "Simulation: synthetic GPS fixes at 1 Hz.\n");
    }
    else
    {
        find_module_options options = {.gpsd_port = gpsd_port, .gps_device = gpsd_device};
        if (find_modules(&options, &modules) < 0) { perror("find_modules"); return EXIT_FAILURE; }
        find_module_print(stderr, &modules);
        if (!find_module_has_port(&modules.gps)) {
            fprintf(stderr, "No unique GPS source; check GPSD or supply --gpsd-device PATH.\n");
            return EXIT_FAILURE;
        }
        if (prepare_gpsd_reader(gpsd_port, modules.gps.path) != 0) return EXIT_FAILURE;
    }

    fprintf(stderr, "Dry-run session %s, user %d. No data will be sent or saved.\n",
            stream.session_id, user_id);
    bool telemetry = getenv("GPS_TELEMETRY") != NULL;
    if (telemetry)
    {
        printf("{\"event\":\"ready\",\"pid\":%ld}\n", (long)getpid());
        fflush(stdout);
    }
    int result = EXIT_SUCCESS;
    // 한 점을 읽을 때마다 바로 넘긴다. 이 반복문은 여러 점을 모아 두지 않는다.
    while (!stopped)
    {
        gps_data_point point;
        int read_result = simulate ? read_sim(&point) : read_gpsd(&point);
        if (read_result == 1)
            break;
        if (read_result == -1)
        {
            if (!stopped)
            {
                fprintf(stderr, "GPS read failed or timed out.\n");
                result = EXIT_FAILURE;
            }
            break;
        }
        if (stopped)
            break;
        if (send_gps_stream(&stream, &point, 1) == -1)
        {
            fprintf(stderr, "GPS encoding or stream callback failed.\n");
            result = EXIT_FAILURE;
            break;
        }
        // 요청한 경우에만 JSON 상태를 표준 출력에 쓴다. 파일을 직접 열지는 않는다.
        if (telemetry)
        {
            printf("{\"event\":\"point\",\"count\":%zu,\"lat\":%.8f,\"lon\":%.8f,"
                   "\"speed_kmh\":%.3f,\"valid\":%s,\"queue_points\":0,"
                   "\"protobuf_capacity_bytes\":%d}\n",
                   encoded,
                   point.latitude_deg, point.longitude_deg, point.speed_kmh,
                   point.position_valid ? "true" : "false", GPS_PROTOBUF_MAX_SIZE);
            fflush(stdout);
        }
    }
    if (simulate)
        close_sim();
    else
        close_gpsd_reader();
    fprintf(stderr, "Dry run finished: %zu points encoded, 0 transmitted.\n", encoded);
    return result;
}
