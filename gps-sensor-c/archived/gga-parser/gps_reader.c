#include "gps_reader.h"
#include <ctype.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>

#define LINE_SIZE 128
#define NMEA_MAX_FIELDS 24

/**
 * @brief 문장이 전송 중에 깨지지 않았는지 검사한다.
 *
 * 체크섬: '*' 뒤의 두 글자(16진수). '$'와 '*' 사이의 모든 글자를 XOR(^)해서 만든 값이다.
 * 우리가 직접 계산한 값과 문장에 적힌 값이 같아야 믿을 수 있다.
 *
 * @param[in] line GPS에서 읽은 한 줄 (예: "$GNRMC,...*4D")
 *
 * @retval true  깨지지 않은 정상 문장이다.
 * @retval false 깨졌거나 모양이 틀린 문장이다.
 *
 * @par 예제 1: 정상 문장
 * @code
 * nmea_checksum_ok("$GNRMC,,V,,,,,,,,,,N*4D"); // true (계산한 값 4D와 적힌 값 4D가 같다)
 * @endcode
 *
 * @par 예제 2: 받아들이지 않는 문장
 * @code
 * nmea_checksum_ok("$GNRMC,,V,,,,,,,,,,N*4E"); // false (적힌 값이 틀리다. 전송 중에 깨졌다.)
 * nmea_checksum_ok("GNRMC,,V,,,,,,,,,,N*4D");  // false ('$'로 시작하지 않는다.)
 * nmea_checksum_ok("$GNRMC,,V,,,,,,,,,,N");    // false ('*'와 체크섬이 없다.)
 * @endcode
 */
static bool nmea_checksum_ok(const char *line)
{
    // 1. 문장은 반드시 '$'로 시작한다.
    if (line[0] != '$')
    {
        return false;
    }
    // 2. 문장 안에서 '*'를 찾는다.
    // strrchr: 문자열에서 어떤 글자가 마지막으로 나오는 위치를 찾는다.
    // str: 문자열, r: 오른쪽(뒤)에서부터, chr: 글자(character)
    const char *star = strrchr(line, '*');
    // '*' 뒤에는 체크섬 두 글자만 있어야 한다. 없거나 길이가 다르면 정상 문장이 아니다.
    if (star == NULL || strlen(star + 1) != 2)
    {
        return false;
    }
    unsigned char actual = 0;
    for (const char *p = line + 1; p < star; p++)
    {
        actual ^= (unsigned char)*p;
    }
    char *end;
    long expected = strtol(star + 1, &end, 16); // 16진수 글자("4D")를 숫자로 바꾼다.
    // 숫자로 바꾸고 남은 글자가 없고(끝이 '\0'), 계산한 값과 적힌 값이 같아야 true
    return (*end == '\0') && (actual == expected);
}

/**
 * @brief 문장을 쉼표 기준으로 잘라서, 각 조각(칸)이 시작하는 위치를 fields에 담는다.
 *
 * 빈 칸(,,)도 빈 문자열("")로 남겨서 칸 번호가 밀리지 않는다.
 *
 * @param[in,out] line       한 줄. 이 함수가 직접 고친다.
 * @param[out]    fields     각 칸의 시작 위치를 담을 배열
 * @param[in]     max_fields fields에 담을 수 있는 최대 칸 수
 *
 * @return 나눈 칸의 개수
 *
 * @note line의 글자를 직접 고친다. 쉼표와 '*'를 '\0'으로 바꿔서 조각을 만들기 때문에,
 *       이 함수를 부른 뒤에는 line을 원래 문장으로 쓸 수 없다.
 *
 * @par 예제: 빈 칸이 있는 문장
 * @code
 * char line[] = "$GNGGA,12,,34*00";
 * char *fields[NMEA_MAX_FIELDS];
 * int count = split_fields(line, fields, NMEA_MAX_FIELDS);
 * // count     = 4
 * // fields[0] = "GNGGA"
 * // fields[1] = "12"
 * // fields[2] = ""       (빈 칸도 남는다)
 * // fields[3] = "34"
 * // 그래서 fields[3]은 항상 4번째 칸이다.
 * // 빈 칸을 건너뛰면 칸 번호가 밀려서 엉뚱한 값을 읽게 된다.
 * @endcode
 */
static int split_fields(char *line, char *fields[], const int max_fields)
{
    // 체크섬(*XX)은 필요 없으니 '*' 자리를 문장 끝으로 만들어서 잘라낸다.
    char *star = strrchr(line, '*');
    if (star != NULL)
    {
        *star = '\0';
    }
    int count = 0;
    char *p = line + 1; // 맨 앞의 '$'는 건너뛴다.
    // 첫 번째 칸
    fields[count++] = p;
    while (*p != '\0' && count < max_fields)
    {
        if (*p == ',')
        {
            *p = '\0';
            fields[count++] = p + 1; // 다음 칸의 시작
        }
        p++;
    }
    return count;
}

/**
 * @brief 글자("123.45")를 숫자(double)로 바꾼다.
 *
 * 빈 칸이거나 숫자가 아닌 글자가 섞여 있으면 값이 없다고 본다.
 *
 * @param[in]  text 숫자 글자
 * @param[out] out  바꾼 숫자를 담을 곳
 *
 * @retval true  숫자로 바꿨다.
 * @retval false 바꿀 수 없다. (*out은 바뀌지 않는다)
 *
 * @par 예제 1: 숫자로 바뀌는 글자
 * @code
 * double out;
 * parse_number("123.45", &out); // true,  out = 123.45
 * parse_number("-5", &out);     // true,  out = -5.0
 * @endcode
 *
 * @par 예제 2: 숫자가 아닌 글자
 * @code
 * parse_number("", &out);      // false (빈 칸: 위성을 못 잡았을 때 GPS가 보내는 모양)
 * parse_number("12abc", &out); // false (숫자 뒤에 글자가 섞여 있다.)
 * @endcode
 */
static bool parse_number(const char *text, double *out)
{
    if (text[0] == '\0')
    {
        return false;
    }
    char *end;
    // strtod: string to double (글자를 소수 숫자로 바꾼다)
    // 숫자가 어디서 끝나는지도 알아서 찾아주고, 그 다음 글자의 위치를 end에 담는다.
    // value: text에서 읽은 숫자
    // end: 숫자 바로 다음 글자를 가리키는 포인터
    double value = strtod(text, &end);
    if (*end != '\0')
    {
        return false; // 숫자 뒤에 남은 글자가 있으면 숫자가 아닌 글자가 섞인 것이다.
    }
    *out = value;
    return true;
}

/**
 * @brief NMEA 좌표를 도 단위 소수점으로 바꾼다.
 *
 * NMEA 좌표는 "도 x 100 + 분" 모양이다: 4807.038 = 48도 07.038분.
 * 1도 = 60분이므로 분을 60으로 나눠서 도에 더한다.
 * 남쪽(S)과 서쪽(W)은 음수로 만든다.
 *
 * @param[in]  text       좌표 글자 (예: "4807.038")
 * @param[in]  hemisphere 방향 ('N', 'S', 'E', 'W')
 * @param[out] out        도 단위 소수점 결과를 담을 곳
 *
 * @retval true  좌표로 바꿨다.
 * @retval false 칸이 비었거나 말이 안 되는 값이다.
 *
 * @par 예제 1: 북쪽과 동쪽 (양수)
 * @code
 * double out;
 * parse_coordinate("4807.038", 'N', &out);  // true, out = 48.1173     (48도 + 7.038분 / 60)
 * parse_coordinate("01131.000", 'E', &out); // true, out = 11.51666667 (11도 + 31분 / 60)
 * @endcode
 *
 * @par 예제 2: 남쪽과 서쪽 (음수)
 * @code
 * parse_coordinate("3351.000", 'S', &out);  // true, out = -33.85
 * parse_coordinate("15112.000", 'W', &out); // true, out = -151.2
 * @endcode
 *
 * @par 예제 3: 받아들이지 않는 값
 * @code
 * parse_coordinate("", 'N', &out);         // false (빈 칸)
 * parse_coordinate("4875.000", 'N', &out); // false (분이 75인데 분은 60 미만이어야 한다.)
 * parse_coordinate("4807.038", 'X', &out); // false (방향이 N, S, E, W가 아니다.)
 * @endcode
 */
static bool parse_coordinate(const char *text, char hemisphere, double *out)
{
    double value;
    if (!parse_number(text, &value))
    {
        return false;
    }
    int max_degrees;
    if (hemisphere == 'N' || hemisphere == 'S')
    {
        max_degrees = 90; // 위도 : [-90:90]
    }
    else if (hemisphere == 'E' || hemisphere == 'W')
    {
        max_degrees = 180; // 경도: [-180:180]
    }
    else
    {
        return false;
    }

    int degrees = (int)(value / 100);
    double minutes = value - degrees * 100;
    if (minutes >= 60 || degrees > max_degrees)
    {
        return false; // 말이 안 되는 값이니 믿지 않고 버린다.
    }
    double result = degrees + minutes / 60;
    if (hemisphere == 'S' || hemisphere == 'W')
    {
        result = -result;
    }
    *out = result;
    return true;
}

/**
 * @brief "123519.00" (시분초) 글자를 gdp의 hour, minute, second에 채운다.
 *
 * @param[in]  text 시간 글자
 * @param[out] gdp  결과를 채울 상자
 *
 * @retval true  시간을 채웠다.
 * @retval false 칸이 비었거나 숫자가 아니다.
 *
 * @par 예제 1: 시간으로 바뀌는 글자
 * @code
 * parse_time("123519.00", gdp); // true, hour = 12, minute = 35, second = 19.0
 * parse_time("000005.50", gdp); // true, hour = 0,  minute = 0,  second = 5.5
 * @endcode
 *
 * @par 예제 2: 시간을 모를 때
 * @code
 * parse_time("", gdp);          // false (실내에서 시간을 아직 모를 때)
 * parse_time("12ab19.00", gdp); // false (숫자가 아닌 글자가 있다.)
 * @endcode
 */
static bool parse_time(const char *text, gps_data_point *gdp)
{

    if (strlen(text) < 6)
    {
        return false;
    }
    // 앞의 6글자가 모두 숫자인지 확인한다.
    for (int i = 0; i < 6; ++i)
    {
        if (!isdigit((unsigned char)text[i]))
        {
            return false;
        }
    }
    // 시, 분: 글자 '1'에서 글자 '0'을 빼면 숫자 1이 된다. 두 자리를 합쳐서 한 숫자로 만든다.
    gdp->hour = (text[0] - '0') * 10 + (text[1] - '0');
    gdp->minute = (text[2] - '0') * 10 + (text[3] - '0');
    return parse_number(text + 4, &(gdp->second)); // 나머지 "19.00"은 초(소수점 포함)
}

/**
 * @brief GGA 문장에서 위치, 고도, 위성 수, 정밀도를 읽어 gdp에 채운다.
 *
 * 칸 번호는 fields[칸]이다.
 * - 2,3: 위도, 남북
 * - 4,5: 경도, 동서
 * - 6: 위치 계산 상태
 * - 7: 위성 수
 * - 8: hdop
 * - 9: 고도
 * - 10: 고도 단위 ('M' = 미터)
 *
 * 위치 계산 상태(fix quality): 0이면 위치를 못 구한 것이고, 1 이상이면 구한 것이다.
 *
 * hdop: 위성이 하늘에 고르게 퍼져 있으면 작고(좋음), 한쪽에 몰려 있으면 크다(나쁨).
 * 99.99는 아직 모른다는 뜻이다.
 *
 * @param[in]  fields split_fields로 나눈 칸들
 * @param[out] gdp    결과를 채울 상자
 *
 * @par 예제 1: 위치를 잡았을 때
 * @code
 * // "$GNGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*xx"
 * // fix_quality     = 1
 * // satellites_used = 8
 * // hdop            = 0.9
 * // latitude_deg    = 48.1173
 * // longitude_deg   = 11.51666667
 * // altitude_m      = 545.4
 * // position_valid  = true,  altitude_valid = true
 * @endcode
 *
 * @par 예제 2: 실내에서 위치를 못 잡았을 때
 * @code
 * // "$GNGGA,123500.00,,,,,0,00,99.99,,,,,,*7D"
 * // fix_quality     = 0
 * // satellites_used = 0
 * // hdop            = 99.99
 * // position_valid  = false, altitude_valid = false
 * // (위치 칸이 비어 있어서 읽지 않는다.)
 * @endcode
 */
static void handle_gga(char *fields[], gps_data_point *gdp)
{
    gdp->fix_quality = isdigit((unsigned char)fields[6][0]) ? atoi(fields[6]) : 0;
    if (isdigit((unsigned char)fields[7][0]))
    {
        gdp->satellites_used = atoi(fields[7]);
    }
    parse_number(fields[8], &(gdp->hdop));

    // 위치 계산 상태가 0보다 클 때만 위치 칸을 읽는다. (0이면 칸이 비어 있다.)
    if (gdp->fix_quality > 0)
    {
        bool lat_ok = parse_coordinate(
            fields[2], fields[3][0], &(gdp->latitude_deg));
        bool lon_ok = parse_coordinate(
            fields[4], fields[5][0], &(gdp->longitude_deg));
        gdp->position_valid = (lat_ok & lon_ok); // 위도와 경도를 둘 다 읽어야 유효하다.
        // 고도는 단위가 미터('M')일 때만 읽는다.
        if (strcmp(fields[10], "M") == 0)
        {
            gdp->altitude_valid = parse_number(fields[9], &(gdp->altitude_m));
        }
    }
}

/**
 * @brief 체크섬이 맞는 GGA 문장 하나를 해석해 point에 채운다.
 *
 * GPSD 어댑터가 libgps로는 얻지 못하는 NMEA 고유 진단값(fix_quality,
 * satellites_used, hdop)을 얻으려고 호출한다. 직렬 포트를 열지 않는다.
 *
 * @param[in]  sentence '$'로 시작하는 NMEA GGA 문장 한 줄
 * @param[out] point    결과를 채울 상자. 성공할 때만 0으로 비우고 채운다.
 *
 * @retval  0 해석했다. GGA에는 날짜가 없으므로 datetime_valid는 false로 남는다.
 * @retval -1 인자가 NULL이거나, 너무 길거나, 체크섬/칸 수/문장 종류가 맞지 않다.
 */
int parse_gga_sentence(const char *sentence, gps_data_point *point)
{
    if (!sentence || !point || strlen(sentence) >= LINE_SIZE || !nmea_checksum_ok(sentence))
        return -1;
    char copy[LINE_SIZE];
    strcpy(copy, sentence);
    char *fields[NMEA_MAX_FIELDS];
    int count = split_fields(copy, fields, NMEA_MAX_FIELDS);
    size_t length = strlen(fields[0]);
    if (count < 15 || length < 3 || strcmp(fields[0] + length - 3, "GGA") != 0)
        return -1;
    memset(point, 0, sizeof *point);
    handle_gga(fields, point);
    parse_time(fields[1], point);
    return 0;
}
