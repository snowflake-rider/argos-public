#pragma once
#include <stdbool.h>
#include <stddef.h>
#include "gps_data.h"

/**
 * @file db_writer.h
 * @brief GPS 측정값(gps_data_point)을 SQLite 데이터베이스에 저장한다.
 *
 * SQLite는 별도 서버 없이 우리 프로그램 안에서 실행되는 데이터베이스다.
 * 주 데이터는 파일에 담고, 저장 도중에는 저널 같은 보조 파일도 사용할 수 있다.
 * 서버를 따로 시작하거나 접속 주소를 지정할 필요는 없다.
 *
 * @par JSON 파일과 다른 점
 * - 이 프로젝트의 JSON 저장 함수는 파일을 덮어쓴다. 여기서는 기존 행을 두고 새 행을 추가한다.
 * - "2026-10-07T05:40:22Z" 같은 글자 대신 1970년부터 센 밀리초(point_time)로 저장한다.
 *   정수라서 시간 순서대로 비교하기 쉽다. C에서는 64비트 값으로 다루며,
 *   SQLite 파일에서 정수가 차지하는 크기는 값에 따라 달라진다.
 * - 값을 모를 때는 JSON의 null처럼 SQL의 NULL로 저장한다.
 *
 * @par 용어: 트랜잭션(transaction)
 * 여러 번의 저장을 한 덩어리로 묶는 것. 60개를 한 번에 COMMIT하면
 * 각 측정값을 따로 COMMIT할 때보다 동기화 비용이 줄어든다.
 * SQLite 저널과 synchronous=FULL을 사용한다. 전원 장애 시 내구성은
 * 운영체제와 저장 장치가 동기화 요청을 올바르게 처리하는지에도 달려 있다.
 */

/**
 * @brief 열어둔 데이터베이스를 가리키는 손잡이.
 *
 * 안에 무엇이 들었는지는 db_writer.c만 알면 된다. 그래서 여기서는 이름만 알려준다.
 * (이런 걸 불완전 타입이라고 한다. 포인터로만 들고 다닐 수 있다.)
 */
typedef struct argos_sqdb argos_sqdb;

/**
 * @brief 데이터베이스 파일을 열고, 표(table)가 없으면 만든다.
 *
 * @param[in] path    데이터베이스 파일 경로 (예: "gps.db"). 없으면 새로 만든다.
 * @param[in] user_id 이 세션을 소유한 사용자 ID (0 이상).
 *
 * @retval !=NULL 열었다. 다 쓰면 close_argos_sqdb로 닫아야 한다.
 * @retval  NULL  인자가 잘못되었거나 데이터베이스 초기화에 실패했다.
 *
 * @note 이미 있는 파일을 열면 안에 있던 측정값은 그대로 남는다. JSON처럼 지우지 않는다.
 *       sessions와 gps_points를 만들고 UUID v4로 새 세션을 시작한다.
 *       기존 fix/nmea 표는 보존하지만 새 표로 자동 변환하지 않는다.
 *       started_at과 ended_at도 UTC Unix 밀리초다. 종료하지 못한 세션의 ended_at은 NULL이다.
 */
argos_sqdb *open_argos_sqdb(const char *path, int user_id);

/**
 * @brief DB가 보관 중인 세션 UUID 문자열을 빌려준다.
 *
 * @return db가 NULL이면 NULL, 그 외에는 내부 문자열의 주소.
 * @note 복사본이 아니므로 free하면 안 된다. close_argos_sqdb 이후에는 사용할 수 없다.
 */
const char *argos_sqdb_session_id(const argos_sqdb *db);

/**
 * @brief 측정값 여러 개를 한 트랜잭션으로 저장한다.
 *
 * @param[in,out] db     open_argos_sqdb가 돌려준 손잡이
 * @param[in]     points 측정값 배열
 * @param[in]     count  배열에 담긴 측정값의 개수. 0이면 아무것도 하지 않고 0을 돌려준다.
 *
 * @retval  0 저장했다.
 * @retval -1 db가 NULL이거나, count > 0인데 points가 NULL이거나, 저장에 실패했다.
 *            실패하면 이번 묶음은 하나도 저장되지 않는다. (전부 저장 아니면 전부 취소)
 *
 * @note is_raw=1로 기록한다. 유효하지 않은 위치/고도/속도/방향과 hdop=0은 NULL이다.
 *       datetime_valid가 false면 GPS 측정 시각 대신 저장 시점의 시스템 UTC 시각을 쓴다.
 *       시간이 없는 점끼리 겹치면 1ms씩 증가시킨다. 이 시각은 실제 측정 간격을 뜻하지 않는다.
 *       유효하다고 표시된 날짜나 수치가 잘못되면 묶음 전체를 취소한다.
 *       같은 세션/point_time/is_raw의 중복은 기존 값을 유지하고 건너뛴다.
 *       하나의 손잡이는 한 스레드에서 사용한다.
 *
 * @par 예제: 20분 동안 1초에 한 번 읽고, 1분마다 저장
 * @code
 * argos_sqdb *db = open_argos_sqdb("gps.db", 7);
 * gps_data_point batch[60];
 * size_t n = 0;
 * for (int i = 0; i < 20 * 60; ++i)
 * {
 *     read_gpsd(&batch[n]);
 *     ++n;
 *     if (n == 60)                       // 1분치가 모이면 한 번에 저장한다
 *     {
 *         write_argos_sqdb(db, batch, n);
 *         n = 0;
 *     }
 * }
 * write_argos_sqdb(db, batch, n);            // 남은 것도 저장한다
 * close_argos_sqdb(db);
 * @endcode
 */
int write_argos_sqdb(argos_sqdb *db, const gps_data_point *points, size_t count);

/**
 * @brief 데이터베이스를 닫고 손잡이를 버린다.
 *
 * @param[in,out] db 닫을 손잡이. NULL이면 아무것도 하지 않는다.
 *
 * @retval  0 닫았다.
 * @retval -1 닫는 데 실패했다. (이때도 손잡이는 못 쓰게 되므로 다시 쓰면 안 된다.)
 */
int close_argos_sqdb(argos_sqdb *db);
