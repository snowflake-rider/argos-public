/**
 * @file json_writer.c
 * @brief 측정값 배열을 사람이 확인할 수 있는 JSON 목록으로 쓴다.
 *
 * 파일 전체를 한 번의 스냅샷으로 덮어쓴다. 누적 기록은 SQLite가 담당하고,
 * 이 파일은 가장 최근 묶음을 눈으로 확인하는 데 사용한다.
 * 유효 여부에 따라 숫자 또는 null을 출력하고 마지막에 쓰기 오류를 확인한다.
 *
 * @note 입력 수치의 범위나 NaN 여부를 별도로 검사하지 않는다.
 * 유효하다고 표시한 값은 호출자가 정상적인 값으로 준비해야 한다.
 */
#include "json_writer.h"
#include <stdio.h>
/**
 * @brief 값이 유효하면 숫자로 쓰고, 모르는 값이면 null로 쓴다.
 *
 * @param[in,out] out      쓸 파일
 * @param[in]     valid    값이 유효한지 (예: gdp->position_valid)
 * @param[in]     value    쓸 숫자
 * @param[in]     decimals 소수점 아래 몇 자리까지 쓸지
 *
 * @note 모르는 값을 0으로 쓰면 안 된다. 위도를 0으로 쓰면 "모른다"가 아니라
 *       "적도 위에 있다"는 뜻이 되어버린다. 그래서 null로 쓴다.
 *
 * @par 예제
 * @code
 * write_number_or_null(out, true, 48.1173, 8);  // 48.11730000
 * write_number_or_null(out, true, 41.485, 3);   // 41.485
 * write_number_or_null(out, false, 0.0, 8);     // null
 * @endcode
 */
static void write_number_or_null(FILE *out, bool valid, double value, int decimals)
{
    if (valid)
    {
        // %.*f: 소수점 아래 자리수를 decimals로 정한다. (decimals = 3 -> "41.485")
        fprintf(out, "%.*f", decimals, value);
    }
    else
    {
        fprintf(out, "null");
    }
}

/**
 * @brief GPS가 알려준 날짜와 시간을 ISO 8601 모양의 글자로 쓴다. 모르면 null로 쓴다.
 *
 * ISO 8601: 날짜와 시간을 적는 세계 공통 약속. "연-월-일T시:분:초Z" 모양이다.
 * 가운데 T는 날짜와 시간을 나누는 표시이고, 끝의 Z는 UTC(세계 표준시)라는 뜻이다.
 * GPS는 어느 나라에 있든 항상 UTC로 알려준다. (한국 시간은 여기에 9시간을 더한 값이다.)
 *
 * @param[in,out] out 쓸 파일
 * @param[in]     gdp 측정값
 *
 * @par 예제
 * @code
 * // datetime_valid = true, 2026년 10월 6일 12시 35분 19.0초
 * write_datetime_or_null(out, gdp); // "2026-10-06T12:35:19.00Z"
 * // datetime_valid = false (실내에서 시간을 아직 모를 때)
 * write_datetime_or_null(out, gdp); // null
 * @endcode
 */
static void write_datetime_or_null(FILE *out, const gps_data_point *gdp)
{
    if (!(gdp->datetime_valid))
    {
        fprintf(out, "null");
        return;
    }
    // %04d: 네 자리로 쓰고, 빈 자리는 0으로 채운다. (2026)
    // %02d: 두 자리로 쓰고, 빈 자리는 0으로 채운다. (6 -> "06")
    // %05.2f: 전체 다섯 칸에 소수점 아래 두 자리. (19.0 -> "19.00", 5.5 -> "05.50")
    // JSON에서 글자는 따옴표로 감싸야 하므로 \"로 따옴표를 쓴다.
    fprintf(out, "\"%04d-%02d-%02dT%02d:%02d:%05.2fZ\"", gdp->year, gdp->month, gdp->day, gdp->hour, gdp->minute, gdp->second);
}

/**
 * @brief 측정값 하나를 JSON 한 덩어리({...})로 쓴다.
 *
 * @param[in,out] out 쓸 파일
 * @param[in]     gdp 측정값
 *
 * @note 줄 끝의 쉼표는 여기서 붙이지 않는다. 마지막 덩어리 뒤에 쉼표가 있으면
 *       JSON이 깨지기 때문에, 부르는 쪽(write_gps_json)에서 판단해서 붙인다.
 */
static void write_one_point(FILE *out, const gps_data_point *gdp)
{
    fprintf(out, "  {\n");

    fprintf(out, "    \"gps_datetime_utc\": ");
    write_datetime_or_null(out, gdp);
    fprintf(out, ",\n");

    // JSON의 참/거짓은 true와 false로 쓴다. (C의 1과 0이 아니다.)
    fprintf(out, "    \"fix_valid\": %s,\n", gdp->position_valid ? "true" : "false");

    // 위도와 경도는 소수점 아래 8자리까지 표시한다. 실제 GPS 측정 정확도를 뜻하지는 않는다.
    fprintf(out, "    \"latitude\": ");
    write_number_or_null(out, gdp->position_valid, gdp->latitude_deg, 8);
    fprintf(out, ",\n");

    fprintf(out, "    \"longitude\": ");
    write_number_or_null(out, gdp->position_valid, gdp->longitude_deg, 8);
    fprintf(out, ",\n");

    fprintf(out, "    \"altitude_m\": ");
    write_number_or_null(out, gdp->altitude_valid, gdp->altitude_m, 1);
    fprintf(out, ",\n");

    fprintf(out, "    \"speed_kmh\": ");
    write_number_or_null(out, gdp->speed_valid, gdp->speed_kmh, 3);
    fprintf(out, ",\n");

    fprintf(out, "    \"course_deg\": ");
    write_number_or_null(out, gdp->course_valid, gdp->course_deg, 1);
    fprintf(out, ",\n");

    // 위성 수와 상태 코드는 입력 숫자를 그대로 쓴다.
    // 0은 입력 상황에 따라 미상이나 측위 실패를 뜻할 수도 있다.
    fprintf(out, "    \"satellites_used\": %d,\n", gdp->satellites_used);

    // 이 프로젝트에서는 HDOP가 양수일 때만 유효한 값으로 출력한다.
    fprintf(out, "    \"hdop\": ");
    write_number_or_null(out, gdp->hdop > 0, gdp->hdop, 2);
    fprintf(out, ",\n");

    fprintf(out, "    \"fix_quality\": %d\n", gdp->fix_quality);

    fprintf(out, "  }");
}

/**
 * @brief 파일을 덮어쓰기 모드로 열고 배열 전체를 JSON 목록으로 기록한다.
 * @note 각 fprintf의 반환값 대신 마지막 ferror와 fclose 결과를 확인한다.
 * 이 함수의 성공은 파일 스트림 쓰기 성공이며 저장 장치 동기화까지 보장하지 않는다.
 */
int write_gps_json(const char *path, const gps_data_point *points, size_t count)
{
    if (path == NULL || points == NULL)
    {
        fprintf(stderr, "path or points is NULL\n");
        return -1;
    }

    // fopen: 파일을 연다. "w"는 쓰기(write)용으로 열고, 파일이 이미 있으면 내용을 비운다.
    FILE *out = fopen(path, "w");
    if (out == NULL)
    {
        perror("Failed to open JSON file");
        return -1;
    }

    // JSON 목록은 '['로 열고 ']'로 닫는다.
    fprintf(out, "[\n");
    for (size_t i = 0; i < count; ++i)
    {
        write_one_point(out, &points[i]);
        // 덩어리 사이에는 쉼표를 넣지만, 마지막 뒤에는 넣지 않는다.
        // JSON은 마지막 쉼표(trailing comma)를 허용하지 않아서, 넣으면 읽을 때 깨진다.
        if (i + 1 < count)
        {
            fprintf(out, ",");
        }
        fprintf(out, "\n");
    }
    fprintf(out, "]\n");

    // ferror: 지금까지 쓰는 동안 오류가 있었는지 확인한다.
    // fprintf도 실패 시 음수를 반환하지만, 여기서는 각 반환값 대신
    // 파일 스트림에 남은 오류 표시를 한 번에 확인한다.
    if (ferror(out) != 0)
    {
        fprintf(stderr, "Failed to write JSON file\n");
        fclose(out);
        return -1;
    }

    // fclose는 C 라이브러리의 출력 버퍼를 비우므로 여기서도 쓰기 실패가 드러날 수 있다.
    if (fclose(out) != 0)
    {
        perror("Failed to close JSON file");
        return -1;
    }

    return 0;
}
