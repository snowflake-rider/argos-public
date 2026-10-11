/**
 * @file pi_server.c
 * @brief Pi 서버를 구현하기 위한 미완성 초안이다.
 *
 * pi_server에는 아직 동작이 없고, err는 libtailscale 오류 글자를 가져오기만 한다.
 * 현재 실행 파일의 전송 경로로 사용되지 않으며 xmake 빌드 대상도 아니다.
 * 서버 연결·송수신·종료 처리는 이 파일에 구현되어 있지 않다.
 */
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <string.h>
#include <arpa/inet.h>
#include <sys/types.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <pthread.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <dirent.h>
#include <sys/time.h>
#include <time.h>
#include <errno.h>
#include <tailscale.h>
#include "pi_server.h"

#define ERRMSG_BUF 256
static char errmsg[ERRMSG_BUF];

/**
 * @brief 서버 진입점 자리만 둔 미구현 함수다.
 * @note int 반환형이지만 반환값도 아직 없다. 완성된 서버 함수로 호출하면 안 된다.
 */
int pi_server()
{
}

/**
 * @brief Tailscale 오류 설명을 내부 배열에 복사하고 1을 반환한다.
 * @note 오류 글자를 출력하지는 않는다. 공유 버퍼이므로 다음 호출이 내용을 덮어쓴다.
 */
int err(tailscale ts)
{
    tailscale_errmsg(ts, errmsg, sizeof(errmsg));
    return 1;
}