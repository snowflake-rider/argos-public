#pragma once
#include <stdbool.h>
#include <stddef.h>
#include "gps_reader.h"

/**
 * @file db_writer.h
 * @brief GPS 측정값(gps_data_point)을 SQLite 데이터베이스에 저장한다.
 *
 * SQLite는 서버가 따로 없는 데이터베이스다. 파일 하나가 데이터베이스 전체이고,
 * 우리 프로그램 안에서 직접 돌아간다. 그래서 켜고 끌 것도, 접속할 주소도 없다.
 *
 * @par JSON 파일과 다른 점
 * - JSON은 파일을 열 때마다 처음부터 다 쓴다. 여기서는 측정값을 뒤에 덧붙인다.
 * - "2026-10-07T05:40:22Z" 같은 글자 대신 1970년부터 센 밀리초(ts_ms)로 저장한다.
 *   숫자라서 크기를 비교할 수 있고, 24바이트가 아니라 8바이트만 쓴다.
 * - 값을 모를 때는 JSON의 null처럼 SQL의 NULL로 저장한다.
 *
 * @par 용어: 트랜잭션(transaction)
 * 여러 번의 저장을 한 덩어리로 묶는 것. 묶음이 끝날 때(COMMIT) 한 번만
 * 저장 장치에 기록한다. 1초에 한 번씩 60번 따로 기록하면 SD 카드가 빨리 닳지만,
 * 60개를 한 덩어리로 묶으면 기록은 1번이다.
 * 중간에 전원이 꺼지면 그 덩어리는 아예 없었던 일이 되므로 파일이 깨지지 않는다.
 */

/**
 * @brief 열어둔 데이터베이스를 가리키는 손잡이.
 *
 * 안에 무엇이 들었는지는 db_writer.c만 알면 된다. 그래서 여기서는 이름만 알려준다.
 * (이런 걸 불완전 타입이라고 한다. 포인터로만 들고 다닐 수 있다.)
 */
typedef struct gps_db gps_db;

/**
 * @brief 데이터베이스 파일을 열고, 표(table)가 없으면 만든다.
 *
 * @param[in] path    데이터베이스 파일 경로 (예: "gps.db"). 없으면 새로 만든다.
 * @param[in] session 이번에 측정하는 묶음의 이름. 나중에 "이번 세션만 보기"에 쓴다.
 *                    (예: "20261007T142233Z-a1b2c3")
 *
 * @retval !=NULL 열었다. 다 쓰면 close_gps_db로 닫아야 한다.
 * @retval  NULL  path나 session이 NULL이거나, 파일을 열지 못했다.
 *
 * @note 이미 있는 파일을 열면 안에 있던 측정값은 그대로 남는다. JSON처럼 지우지 않는다.
 */
gps_db *open_gps_db(const char *path, const char *session);

/**
 * @brief 측정값 여러 개를 한 트랜잭션으로 저장한다.
 *
 * @param[in,out] db     open_gps_db가 돌려준 손잡이
 * @param[in]     points 측정값 배열
 * @param[in]     count  배열에 담긴 측정값의 개수. 0이면 아무것도 하지 않고 0을 돌려준다.
 *
 * @retval  0 저장했다.
 * @retval -1 db나 points가 NULL이거나, 저장하는 데 실패했다.
 *            실패하면 이번 묶음은 하나도 저장되지 않는다. (전부 저장 아니면 전부 취소)
 *
 * @par 예제: 20분 동안 1초에 한 번 읽고, 1분마다 저장
 * @code
 * gps_db *db = open_gps_db("gps.db", "20261007T142233Z-a1b2c3");
 * gps_data_point batch[60];
 * size_t n = 0;
 * for (int i = 0; i < 20 * 60; ++i)
 * {
 *     read_gps(fd, &batch[n]);
 *     ++n;
 *     if (n == 60)                       // 1분치가 모이면 한 번에 저장한다
 *     {
 *         write_gps_db(db, batch, n);
 *         n = 0;
 *     }
 * }
 * write_gps_db(db, batch, n);            // 남은 것도 저장한다
 * close_gps_db(db);
 * @endcode
 */
int write_gps_db(gps_db *db, const gps_data_point *points, size_t count);

/**
 * @brief 데이터베이스를 닫고 손잡이를 버린다.
 *
 * @param[in,out] db 닫을 손잡이. NULL이면 아무것도 하지 않는다.
 *
 * @retval  0 닫았다.
 * @retval -1 닫는 데 실패했다. (이때도 손잡이는 못 쓰게 되므로 다시 쓰면 안 된다.)
 */
int close_gps_db(gps_db *db);
