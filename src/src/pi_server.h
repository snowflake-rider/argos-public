/**
 * @file pi_server.h
 * @brief 아직 연결되지 않은 Pi 서버 초안의 메시지와 클라이언트 자료형이다.
 *
 * 현재 스트리밍 실행 파일은 gps_stream_sender 콜백을 사용한다.
 * 이 헤더와 pi_server.c는 현재 xmake 빌드 대상에 포함되어 있지 않다.
 *
 * @note 아래 err 선언의 tailscale 타입은 tailscale.h에서 정의한다.
 * 이 헤더를 사용할 때는 tailscale.h를 먼저 포함해야 한다.
 */
#pragma once

#define BUF_SIZE 100
#define MAX_CLNT 1
#define ID_SIZE 10
#define ARR_CNT 5

/**
 * @brief 메시지 문자열의 주소들을 모아 놓은 초안 자료형이다.
 * @note 각 포인터의 할당·해제 주체는 아직 정해져 있지 않다. 실제 전송 규약으로 사용하지 않는다.
 */
typedef struct
{
    char *fd;
    char *from;
    char *to;
    char *msg;
    int len;
} MSG;

/**
 * @brief 연결 번호, 소켓 번호와 짧은 인증 문자열을 보관할 클라이언트 초안이다.
 * @note 고정 배열에 문자열을 넣을 때는 마지막 NUL까지 크기 안에 들어가야 한다.
 */
typedef struct
{
    int index;
    int fd;
    char ip[20];
    char id[ID_SIZE];
    char pw[ID_SIZE];

} CLIENT;

/**
 * @brief Tailscale 오류 설명을 내부 버퍼에 가져오는 보조 함수다.
 * @return 현재 구현은 항상 1을 반환하며, 메시지 출력은 하지 않는다.
 */
int err(tailscale ts);