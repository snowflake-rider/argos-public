/**
 * @file gpsd_reader.h
 * @brief 로컬 GPSD에서 측정값을 읽는 함수들의 사용 방법을 정의한다.
 *
 * GPSD는 USB GPS 장치를 대신 읽어 주는 별도 프로그램이고,
 * libgps는 우리 C 프로그램이 GPSD와 통신할 때 사용하는 라이브러리다.
 * 여기서는 USB 장치를 직접 열지 않고 127.0.0.1의 GPSD에 연결한다.
 *
 * @note 내부 연결과 최근 측정값을 하나만 보관하므로 한 스레드에서 사용한다.
 */
#pragma once
#include "gps_data.h"

/**
 * @brief 이전 연결을 닫고 다음 읽기에 사용할 포트와 장치 경로를 복사한다.
 * @param[in] port GPSD 포트 문자열. 보통 "2947".
 * @param[in] device GPSD가 보고하는 정확한 장치 경로.
 * @retval 0 설정을 보관했다. 실제 접속은 read_gpsd에서 시작한다.
 * @retval -1 인자가 없거나 비어 있거나 내부 배열보다 길다.
 * @note 포트의 숫자 범위는 호출자가 검사한다. 문자열은 함수 안에서 복사한다.
 */
int prepare_gpsd_reader(const char *port, const char *device);
/**
 * @brief 약 1초 동안 보고서를 읽고 최근 측정값 한 점을 돌려준다.
 * @param[out] point 결과를 쓸 곳. NULL이면 안 된다.
 * @retval 0 점을 돌려줬다. 연결이 없거나 위치가 오래되면 유효 표시는 false다.
 * @retval -1 point가 NULL이거나 대기 중 복구하지 못한 오류가 생겼다.
 * @note 0이 위치 측정 성공을 뜻하지는 않는다. point->position_valid도 확인한다.
 */
int read_gpsd(gps_data_point *point);
/**
 * @brief GPSD 구독과 연결을 닫고 최근 측정값을 비운다.
 * @note 이미 닫혀 있어도 호출할 수 있다.
 */
void close_gpsd_reader(void);

struct gps_data_t;
/**
 * @brief libgps의 TPV 보고서 한 개를 공통 측정값으로 변환한다.
 * @param[in] report 읽은 보고서. NULL이면 안 된다.
 * @param[out] point 초기화한 뒤 결과를 쓸 곳. NULL이면 안 된다.
 * @note 비트 마스크는 이번 보고서에 어떤 값이 들어왔는지 나타낸다.
 * 위치가 유효하지 않으면 다른 항목도 채우지 않고 반환한다. SKY 정보는 별도로 합친다.
 */
void gpsd_point_from_report(const struct gps_data_t *report, gps_data_point *point);
