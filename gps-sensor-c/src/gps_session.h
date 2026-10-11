/**
 * @file gps_session.h
 * @brief 데이터베이스 없이 사용할 GPS 세션 식별자를 만든다.
 *
 * 세션은 한 번의 실행에서 이어지는 측정 묶음이다. UUID v4는 무작위 값을
 * 이용한 식별자라서 서로 다른 실행의 데이터를 구분하는 데 사용한다.
 */
#pragma once

/**
 * @brief 난수로 새 UUID v4를 만들어 호출자의 배열에 쓴다.
 * @param[out] out 최소 37바이트의 쓰기 가능한 배열. C의 배열 인자는 크기를 자동 검사하지 않는다.
 * @retval 0 NUL로 끝나는 36글자 식별자를 만들었다.
 * @retval -1 out이 NULL이거나 운영체제에서 난수를 얻지 못했다.
 */
int create_gps_session_id(char out[37]);
