/**
 * @file gps_stream.h
 * @brief GPS 측정값을 인코딩해서 전송 담당 함수에 넘기는 인터페이스다.
 *
 * 여기서 스트림은 세션 ID, 사용자 ID, 전송 함수와 그 함수에 줄 문맥을 묶은 것이다.
 * 소켓 연결이나 저장소를 직접 갖고 있지는 않다.
 *
 * @par 용어: 콜백(callback)
 * 호출자가 미리 건네준 함수다. send_gps_stream은 바이트를 준비한 뒤
 * 그 함수를 호출한다. 따라서 같은 인코더에 다른 전송 방식을 연결할 수 있다.
 */
#pragma once
#include "gps_protobuf.h"

/**
 * @brief 인코딩된 GpsBatch 한 개를 받아 처리할 함수의 타입이다.
 * @param[in,out] context 호출자가 보관하는 상태의 주소. init 때 받은 값을 그대로 넘긴다.
 * @param[in] data 길이 접두사 없이 인코딩된 메시지 바이트.
 * @param[in] length 메시지의 바이트 수.
 * @retval 0 전체 메시지를 받아들였다.
 * @retval -1 처리에 실패했다.
 * @note data는 콜백이 실행되는 동안만 유효하다. 나중에 보내려면 반환 전에 복사한다.
 * 메시지 경계 구분, 인증, 수신 확인, 재연결 정책은 전송 함수가 담당한다.
 */
typedef int (*gps_stream_sender)(void *context, const uint8_t *data, size_t length);

/**
 * @brief 한 스트리밍 세션의 식별자와 전송 방법을 묶는다.
 * @note context가 가리키는 메모리는 호출자가 관리한다. send를 부를 때까지 유효해야 한다.
 */
typedef struct
{
    char session_id[37]; // UUID 36글자와 문자열 끝 NUL.
    int user_id;
    gps_stream_sender send; // 전송 방법을 가리키는 함수 포인터.
    void *context; // 자료형을 고정하지 않은 문맥 포인터. 콜백이 원래 타입으로 해석한다.
} gps_stream;

/**
 * @brief 메모리 안에서 새 세션을 만든다. 파일이나 소켓은 열지 않는다.
 * @param[out] stream 초기화할 구조체. 실패하면 기존 내용은 유지한다.
 * @param[in] user_id 사용자 ID. 0 이상이어야 한다.
 * @param[in] sender 반드시 지정해야 하는 전송 콜백.
 * @param[in] context 콜백에 전달할 값. 콜백이 필요로 하지 않으면 NULL도 가능하다.
 * @retval 0 초기화했다.
 * @retval -1 인자가 잘못되었거나 세션 ID를 만들지 못했다.
 */
int init_gps_stream(gps_stream *stream, int user_id,
                    gps_stream_sender sender, void *context);

/**
 * @brief 1개부터 GPS_PROTOBUF_MAX_POINTS개까지의 점을 즉시 인코딩해 전달한다.
 * @param[in] stream 초기화한 세션.
 * @param[in] points 이번에 보낼 측정값 배열.
 * @param[in] count 배열의 점 개수. 빈 묶음은 허용하지 않는다.
 * @retval 0 전송 콜백이 메시지를 받아들였다.
 * @retval -1 검증, 인코딩 또는 콜백 처리에 실패했다.
 * @note 저장, 재시도, 다음 묶음까지의 대기는 하지 않는다.
 */
int send_gps_stream(const gps_stream *stream, const gps_data_point *points, size_t count);
