/**
 * @file gps_data.h
 * @brief 프로그램 전체가 함께 사용하는 GPS 측정값의 모양을 정의한다.
 *
 * GPSD에서 읽든 시뮬레이터에서 만들든 이 구조체 하나로 전달한다.
 * 입력 장치가 바뀌어도 저장과 전송 코드는 같은 이름의 칸을 읽을 수 있다.
 *
 * @par 값과 유효 여부를 나누는 이유
 * 속도가 0이면 멈춰 있다는 뜻이고, 속도를 모른다는 뜻은 아니다.
 * 따라서 숫자와 함께 *_valid를 확인한다. 구조체를 0으로 초기화하면
 * 모든 유효 표시가 false가 되어 아직 측정하지 않은 상태를 나타낸다.
 */
#pragma once
#include <stdbool.h>
#include <stdint.h>

/**
 * @brief 한 시점의 위치·움직임·UTC 시각과 유효 표시를 함께 담는다.
 * @note fix_quality는 GPSD 상태를 NMEA 호환 코드로 바꾼 값이며 0은 미상 또는 측위 실패다.
 * satellites_used와 hdop는 GPSD의 SKY 정보에서 얻는다.
 * hdop가 0이면 아직 모르는 값이라는 관례를 쓴다.
 */

typedef struct {

    // 위치: 소수점으로 표현한 도 단위
    double latitude_deg;  // 북위 +, 남위 -
    double longitude_deg; // 동경 +, 서경 -

    double altitude_m; // 평균 해수면 기준 높이
    double speed_kmh;  // 이동 속도
    double course_deg; // 이동 방향: 북 0, 동 90, 남 180, 서 270

    // GPS가 알려준 UTC 날짜와 시간
    int year, month, day;
    int hour, minute;
    double second; // 소수점 이하 초도 저장

    int satellites_used; // 위치 계산에 사용한 위성 수
    int fix_quality;     // GPSD 상태 매핑: 0이면 알 수 없거나 위치 계산 실패
    double hdop;         // 위성 배치에 따른 수평 정밀도 지표

    // *_valid가 true일 때만 대응하는 숫자를 측정값으로 사용한다. 숫자 0만 보고 판단하지 않는다.
    bool position_valid;
    bool altitude_valid;
    bool speed_valid;
    bool course_valid;
    bool datetime_valid;
    // GPSD가 이 장치의 보고서를 최근 3초 안에 전달했다. 위치를 못 잡아도 true일 수 있다.
    bool receiver_reporting;
    // 마지막 TPV 수신 이후의 경과 시간. 최초 수신 전에는 알 수 없다.
    bool receiver_age_valid;
    int64_t receiver_age_ms;
} gps_data_point;
