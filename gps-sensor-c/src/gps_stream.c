/**
 * @file gps_stream.c
 * @brief 세션을 만들고 측정값 묶음을 protobuf 바이트로 바꿔 콜백에 전달한다.
 *
 * 전송 대기열을 두지 않는다. 호출할 때마다 스택에 임시 버퍼를 만들고,
 * 콜백이 끝나면 그 버퍼의 수명도 끝난다. 콜백의 성공은 그 함수가 데이터를
 * 받아들였다는 뜻이며, 원격 서버의 저장 완료를 이 코드가 확인하는 것은 아니다.
 */
#include "gps_stream.h"
#include "gps_session.h"

/**
 * @brief 임시 구조체에서 초기화를 마친 뒤 호출자의 stream에 한 번에 대입한다.
 * @note UUID 생성 실패 때 반쯤 초기화된 세션을 남기지 않기 위한 순서다.
 */
int init_gps_stream(gps_stream *stream, int user_id,
                    gps_stream_sender sender, void *context)
{
    if (stream == NULL || user_id < 0 || sender == NULL)
        return -1;
    gps_stream initialized = {0};
    if (create_gps_session_id(initialized.session_id) == -1)
        return -1;
    initialized.user_id = user_id;
    initialized.send = sender;
    initialized.context = context;
    *stream = initialized;
    return 0;
}

/**
 * @brief 고정 크기 임시 배열에 인코딩하고 콜백을 동기적으로 호출한다.
 * @note 동기 호출은 콜백이 반환할 때까지 여기서 기다린다는 뜻이다.
 * 콜백이 0 이외의 값을 반환하면 이 인터페이스의 실패 값인 -1로 통일한다.
 */
int send_gps_stream(const gps_stream *stream, const gps_data_point *points, size_t count)
{
    if (stream == NULL || stream->send == NULL || count == 0)
        return -1;
    uint8_t buffer[GPS_PROTOBUF_MAX_SIZE];
    size_t length;
    if (encode_gps_protobuf(stream->session_id, stream->user_id, points, count,
                           buffer, sizeof buffer, &length) == -1)
        return -1;
    return stream->send(stream->context, buffer, length) == 0 ? 0 : -1;
}
