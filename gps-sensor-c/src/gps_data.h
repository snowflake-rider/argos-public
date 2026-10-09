#pragma once
#include <stdbool.h>

/* Shared measurement contract for GPSD, simulation, encoding and recording.
 * Check validity flags before using optional measurements. fix_quality retains
 * the storage schema's NMEA-compatible codes, mapped from GPSD status; zero
 * means unknown or no fix. satellites_used/hdop come from GPSD SKY reports. */

typedef struct
{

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

    // 값이 실제로 유효한지 따로 기록
    bool position_valid;
    bool altitude_valid;
    bool speed_valid;
    bool course_valid;
    bool datetime_valid;
} gps_data_point;
