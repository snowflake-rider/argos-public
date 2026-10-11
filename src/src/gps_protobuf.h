/**
 * @file gps_protobuf.h
 * @brief 공통 측정값과 protobuf 바이트 사이의 변환 함수를 제공한다.
 *
 * protobuf는 각 값에 번호를 붙여 바이트로 저장하는 형식이다.
 * nanopb는 이를 작은 C 구조체와 고정 크기 배열로 처리하는 라이브러리다.
 * 이 인터페이스는 파일이나 네트워크 없이 호출자가 준 메모리만 사용한다.
 *
 * @par 값이 없는 경우
 * JSON의 null 대신 has_* 표시를 사용한다. 표시가 false인 선택 항목은
 * 메시지에서 생략한다. 인코딩된 바이트 앞에 길이 표시는 붙이지 않는다.
 */
#pragma once
#include "gps_data.h"
#include "generated/gps.pb.h"
#include <stddef.h>
#include <stdint.h>

// 스키마는 송신자와 수신자가 공유하는 필드 구성 약속이다. 버전으로 호환 여부를 검사한다.
#define GPS_PROTOBUF_SCHEMA_VERSION 1
// sizeof 안의 포인터 식은 실행되지 않는다. 생성된 배열 크기로 최대 점 수를 계산한다.
#define GPS_PROTOBUF_MAX_POINTS \
    (sizeof(((argos_GpsBatch *)0)->points) / sizeof(argos_GpsPoint))
#define GPS_PROTOBUF_MAX_SIZE argos_GpsBatch_size

/**
 * @brief 한 묶음을 호출자가 준비한 바이트 배열에 인코딩한다. 힙 메모리는 할당하지 않는다.
 * @param[in] session_id 영문자·숫자·하이픈으로 된 1~36글자 세션 이름.
 * @param[in] user_id 0 이상의 사용자 ID.
 * @param[in] points 측정값 배열. count가 0일 때만 NULL이 가능하다.
 * @param[in] count 0부터 GPS_PROTOBUF_MAX_POINTS까지의 개수.
 * @param[out] buffer 결과를 쓸 배열.
 * @param[in] capacity buffer에 쓸 수 있는 바이트 수.
 * @param[out] written 실제 쓴 바이트 수. NULL이면 안 되며 실패 시 0이 된다.
 * @retval 0 인코딩했다.
 * @retval -1 인자가 잘못되었거나 결과 배열이 작다.
 * @note 유효 표시가 false인 항목은 생략하지만, true인데 값이 잘못되면 거부한다.
 * GPS 시각이 없다고 시스템 시각을 대신 넣지는 않는다. 실패 시 buffer 내용은 버린다.
 */
int encode_gps_protobuf(const char *session_id, int user_id,
                        const gps_data_point *points, size_t count,
                        uint8_t *buffer, size_t capacity, size_t *written);

/**
 * @brief 바이트를 한 묶음으로 복원하고 버전과 값의 범위를 검사한다.
 * @param[in] buffer 인코딩된 메시지.
 * @param[in] length 메시지의 바이트 수. 0이면 안 된다.
 * @param[out] batch 복원할 구조체. 실패하면 기존 내용은 바뀌지 않는다.
 * @retval 0 복원과 검증에 성공했다.
 * @retval -1 메시지 형식, 스키마 버전 또는 값이 올바르지 않다.
 * @note 모르는 필드 번호는 허용하지만 지원하지 않는 schema_version은 거부한다.
 */
int decode_gps_protobuf(const uint8_t *buffer, size_t length, argos_GpsBatch *batch);
