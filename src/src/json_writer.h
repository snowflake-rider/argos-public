#pragma once
#include <stdbool.h>
#include <stddef.h>
#include "gps_data.h"

/**
 * @file json_writer.h
 * @brief GPS 측정값(gps_data_point)을 JSON 파일로 저장한다.
 *
 * JSON은 사람도 읽고 프로그램도 읽을 수 있는 글자 모양의 데이터다.
 * 숫자, 글자("..."), 참/거짓(true/false), 없음(null), 목록([...]), 한 덩어리({...})를 쓴다.
 *
 * @note 값을 모를 때는 0이 아니라 null로 쓴다.
 *       위도를 0으로 쓰면 "모른다"가 아니라 "적도 위에 있다"는 뜻이 되어버린다.
 */

/**
 * @brief 측정값 여러 개를 JSON 파일 하나로 저장한다.
 *
 * @param[in] path   저장할 파일 경로 (예: "gps.json"). 파일이 이미 있으면 덮어쓴다.
 * @param[in] points 측정값 배열
 * @param[in] count  배열에 담긴 측정값의 개수. 0이면 빈 목록을 쓰지만 points는 NULL이면 안 된다.
 *
 * @retval  0 저장했다.
 * @retval -1 path나 points가 NULL이거나, 파일을 열고 쓰는 데 실패했다.
 *
 * @note 임시 파일 교체나 fsync를 사용하지 않는다. 쓰기 실패나 전원 차단 때는
 *       불완전한 JSON이 남을 수 있으므로 누적 기록은 SQLite에서 확인한다.
 *
 * @par 예제: 읽은 측정값을 파일로 저장
 * @code
 * gps_data_point points[10];
 * for (int i = 0; i < 10; ++i)
 * {
 *     read_gpsd(&points[i]);
 * }
 * write_gps_json("gps.json", points, 10); // 반환 0
 * @endcode
 */
int write_gps_json(const char *path, const gps_data_point *points, size_t count);
