/**
 * @file gps_session.c
 * @brief 운영체제의 난수로 UUID v4 문자열을 만든다.
 *
 * 16바이트 난수를 32개의 16진수 글자로 바꾸고 중간에 하이픈 4개를 넣는다.
 * 결과는 36글자이며 C 문자열의 끝을 뜻하는 NUL까지 37바이트가 필요하다.
 * 데이터베이스용 db_writer.c의 생성 함수와 달리 SQLite에 의존하지 않는다.
 */
#include "gps_session.h"
#include <errno.h>
#include <stddef.h>
#include <stdio.h>
#include <sys/random.h>

/**
 * @brief 16바이트 난수를 끝까지 읽고 UUID의 버전 비트를 설정한다.
 *
 * getrandom은 요청한 양보다 적게 돌려줄 수 있어 filled만큼 전진하며 다시 읽는다.
 * EINTR은 신호 때문에 잠시 중단됐다는 뜻이므로 남은 부분을 계속 읽는다.
 */
int create_gps_session_id(char out[37])
{
    if (out == NULL)
        return -1;
    unsigned char bytes[16];
    size_t filled = 0;
    while (filled < sizeof bytes)
    {
        ssize_t count = getrandom(bytes + filled, sizeof bytes - filled, 0);
        if (count < 0 && errno == EINTR)
            continue;
        if (count <= 0)
        {
            perror("Cannot generate GPS session ID");
            return -1;
        }
        filled += (size_t)count;
    }
    // 난수 중 규격이 정한 비트만 바꾼다. 나머지 비트는 무작위 값으로 남긴다.
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    static const char hex[] = "0123456789abcdef";
    size_t pos = 0;
    for (size_t i = 0; i < sizeof bytes; ++i)
    {
        if (i == 4 || i == 6 || i == 8 || i == 10)
            out[pos++] = '-';
        out[pos++] = hex[bytes[i] >> 4];
        out[pos++] = hex[bytes[i] & 0x0f];
    }
    out[pos] = '\0';
    return 0;
}
