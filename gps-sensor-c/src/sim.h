/**
 * @file sim.h
 * @brief GPS 장치 없이 읽기 흐름을 시험하는 시뮬레이터 인터페이스다.
 *
 * 직접 계산한 원형 경로와 JSON 파일 재생 중 하나를 선택한다.
 * 실제 GPS 입력과 같은 gps_data_point를 돌려주므로 나머지 코드를 그대로 시험할 수 있다.
 * prepare_sim → read_sim 반복 → close_sim 순서로 사용한다.
 */
#pragma once
#include "gps_data.h"

/**
 * @brief 이전 상태를 비우고 가상 주행을 시작할 준비를 한다.
 * @param[in] path NULL이면 원형 경로를 생성하고, 경로가 있으면 JSON 배열을 읽는다.
 * @retval 0 준비했다. 파일 입력은 모든 행을 미리 검증한다.
 * @retval -1 파일, 입력값, 메모리 또는 시계 초기화에 문제가 있다.
 * @note GPS 장치나 GPSD에는 접속하지 않는다.
 */
int prepare_sim(const char *path);

/**
 * @brief 다음 주기까지 기다렸다가 가상 측정값 한 개를 반환한다.
 * @param[out] point 결과를 쓸 곳. 먼저 prepare_sim을 호출해야 한다.
 * @retval 0 점 하나를 만들거나 파일에서 가져왔다.
 * @retval 1 파일의 마지막 행까지 모두 반환했다.
 * @retval -1 인자가 잘못되었거나 대기·시계 읽기에 실패했다. 신호로 대기가 중단된 경우도 포함한다.
 * @note 기본 경로는 잠실 부근 반지름 250m 원을 18km/h로 움직인다.
 * 파일 모드에서는 약 1초마다 한 행을 반환하며 원래 값과 시각을 유지한다.
 * 공유 상태를 사용하므로 여러 스레드가 동시에 호출하면 안 된다.
 */
int read_sim(gps_data_point *point);
/**
 * @brief 파일 재생용 배열을 해제하고 초기화 전 상태로 되돌린다.
 * @note 여러 번 호출해도 된다. 다시 읽으려면 prepare_sim부터 호출한다.
 */
void close_sim(void);
