#pragma once
#include <stdbool.h>

/**
 * @file gps_reader.h
 * @brief u-blox GPS 수신기(NEO-M8L)에서 NMEA 문장을 읽어 하나의 측정값으로 만든다.
 *
 * @par 센서가 보내는 문장의 예 (실내: 위치를 아직 못 잡은 상태)
 * @code
 * $GNRMC,123500.00,V,,,,,,,061026,8.82,W,N*2E
 * $GNGGA,123500.00,,,,,0,00,99.99,,,,,,*7D
 * $GPGSV,4,1,14,01,44,179,,02,69,157,,07,57,263,,08,66,024,*75
 * $GLGSV,2,1,08,70,00,315,,77,13,131,,78,68,102,,79,48,333,*6C
 * $GPGSV,4,2,14,09,00,227,,10,11,062,,14,13,302,,16,20,107,*74
 * $GPGSV,4,3,14,17,01,250,,23,02,033,,27,31,057,,30,33,305,*78
 * $GLGSV,2,2,08,81,59,213,,82,11,211,,87,04,032,,88,61,033,*6D
 * $GPGSV,4,4,14,42,32,230,,50,46,180,*74
 * @endcode
 *
 * @par 용어: 문장 이름의 앞 2글자 (어느 위성 시스템인지)
 * - GP: GPS (미국)
 * - GL: GLONASS (러시아)
 * - GN: GNSS (여러 시스템을 합쳐서 계산한 값. 예: GPS + GLONASS)
 *
 * @par 용어: 문장 이름의 끝 3글자 (문장의 종류)
 * - GGA: GPS Fix Data - 위치(위도, 경도, 고도)
 * - RMC: Recommended Minimum Specific GNSS Data - 시간과 움직임(속도, 방향)
 * - GSV: GNSS Satellites in View - 지금 보이는 위성들의 상태
 */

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
    int fix_quality;     // GGA 상태 코드: 0이면 위치 계산 실패
    double hdop;         // 위성 배치에 따른 수평 정밀도 지표

    // 값이 실제로 유효한지 따로 기록
    bool position_valid;
    bool altitude_valid;
    bool speed_valid;
    bool course_valid;
    bool datetime_valid;
} gps_data_point;

/**
 * @brief GPS 장치를 열고 통신 설정을 맞춘다.
 *
 * @retval >=0 센서 연결 번호(fd)
 * @retval  -1 장치를 열거나 설정하는 데 실패했다.
 *
 * @note 다 쓰면 호출한 쪽에서 close(fd)해야 한다.
 */
int prepare_gps_sensor(void);

/**
 * @brief gps_fd에서 GPS 데이터를 한 번 읽어 gdp에 채운다.
 *
 * @param[in]  gps_fd prepare_gps_sensor가 돌려준 연결 번호
 * @param[out] gdp    결과를 채울 상자
 *
 * @retval  0 읽었다. (실내처럼 위치를 못 잡은 경우도 0이고, 그때는 *_valid가 false다.)
 * @retval -1 gdp가 NULL이거나, 정해진 시간(1초) 동안 데이터가 안 왔다.
 */
int read_gps(int gps_fd, gps_data_point *gdp);

/* Decode a checksum-valid GGA using the same parser as the direct reader.
 * Used by the GPSD adapter only for the original NMEA quality/sky diagnostics. */
int parse_gga_sentence(const char *sentence, gps_data_point *point);
