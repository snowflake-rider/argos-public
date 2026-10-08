#define _DEFAULT_SOURCE

#include "gps_reader.h"
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <termios.h>
#include <string.h>
#include <ctype.h>
#include <stdbool.h>

// NEO-M8L-01A-81
#define GPS_SENSOR_DEVICE_PATH "/dev/serial/by-id/usb-u-blox_AG_-_www.u-blox.com_u-blox_GNSS_receiver-if00"
// termios는 숫자 115200이 아니라 B가 붙은 전용 상수를 쓴다.
// 115200 baud(초당 전송 속도)를 고르며, 수신기의 시리얼 설정과 같아야 한다.
#define GPS_SENSOR_BAUD_RATE B115200
#define BUF_SIZE 256
#define LINE_SIZE 128
#define NMEA_MAX_FIELDS 24

// read()가 문장 중간에서 끊어서 줄 수 있으므로, 아직 한 줄이 안 된 글자를 여기에 모아둔다.
// static: 함수가 끝나도 값이 사라지지 않고 계속 남아 있다.
static char line_buf[512];
static size_t line_len = 0; // line_buf에 지금 들어 있는 글자 수

/**
 * @brief GPS가 보낸 글자를 모아, 줄 끝('\n')까지 도착한 한 줄(문장 하나)을 꺼낸다.
 *
 * 줄이 아직 덜 왔으면 read()로 더 읽는다.
 *
 * @param[in]  fd        GPS 연결 번호
 * @param[out] line      완성된 한 줄을 담을 곳
 * @param[in]  line_size line의 크기
 *
 * @retval  0 한 줄을 꺼냈다.
 * @retval -1 정해진 시간(1초) 동안 데이터가 안 오거나 오류가 났다.
 *
 * @par 예제 1: 줄이 이미 모여 있을 때
 * @code
 * // line_buf = "$GNRMC,,V,,,,,,,,,,N*4D\r\n$GNVTG,,,,,,,,,N*2E\r\n"
 * read_line(fd, line, sizeof(line)); // line = "$GNRMC,,V,,,,,,,,,,N*4D", 반환 0 (\r\n은 빠진다)
 * read_line(fd, line, sizeof(line)); // line = "$GNVTG,,,,,,,,,N*2E", 반환 0
 * @endcode
 *
 * @par 예제 2: 줄이 덜 왔을 때
 * @code
 * // line_buf = "$GNGG" (줄 끝 '\n'이 아직 안 왔다. 문장이 끊겨서 올 수 있다.)
 * read_line(fd, line, sizeof(line)); // read()로 더 읽는다. 1초 동안 안 오면 반환 -1
 * @endcode
 */
static int read_line(int fd, char *line, size_t line_size)
{
    while (1)
    {
        // 1. 모아둔 글자 안에서 줄 끝('\n')을 찾는다.
        char *newline = memchr(line_buf, '\n', line_len);
        // 찾았으면 읽기를 멈추고, line_buf에서 line으로 한 줄을 복사한다.
        if (newline != NULL)
        {
            // len: 줄 끝 앞까지의 글자 수. line이 작으면 들어갈 만큼만 복사한다.
            size_t len = (size_t)(newline - line_buf);
            size_t copy_len = len < (line_size - 1) ? len : line_size - 1;

            memcpy(line, line_buf, copy_len); // line_buf의 앞 copy_len개 글자를 line에 복사
            line[copy_len] = '\0';            // 문자열의 끝 표시

            // 줄 끝에 '\r'(줄바꿈의 앞부분)이 붙어 있으면 지운다.
            if (copy_len > 0 && line[copy_len - 1] == '\r')
            {
                line[copy_len - 1] = '\0';
            }

            // 꺼낸 한 줄은 버리고, 남은 글자를 앞으로 당겨 놓는다.
            line_len -= (len + 1);
            memmove(line_buf, newline + 1, line_len);
            return 0;
        }

        // 2. 아직 한 줄이 안 됐으면 더 읽는다.
        // 줄 끝 없이 모아둔 공간이 가득 차면 쓰레기 데이터이므로 비우고 다시 시작한다.
        if (line_len == sizeof(line_buf))
        {
            line_len = 0;
        }
        ssize_t count = read(fd, line_buf + line_len, sizeof(line_buf) - line_len);
        if (count == -1)
        {
            perror("Failed to read from GPS sensor");
            return -1;
        }
        if (count == 0)
        {
            return -1; // 정해진 시간(1초) 동안 아무것도 안 왔다.
        }
        line_len += (size_t)count;
    }
}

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
 * @brief "061026" (일월년) 글자를 gdp의 day, month, year에 채운다.
 *
 * @param[in]  text 날짜 글자
 * @param[out] gdp  결과를 채울 상자
 *
 * @retval true  날짜를 채웠다.
 * @retval false 칸이 비었거나 숫자가 아니다.
 *
 * @par 예제 1: 날짜로 바뀌는 글자
 * @code
 * parse_date("061026", gdp); // true, day = 6, month = 10, year = 2026
 * parse_date("311299", gdp); // true, day = 31, month = 12, year = 2099
 * // 일월년 순서이고, 연도는 두 자리라서 2000을 더한다.
 * @endcode
 *
 * @par 예제 2: 날짜를 모를 때
 * @code
 * parse_date("", gdp);     // false (날짜를 아직 모를 때)
 * parse_date("6126", gdp); // false (여섯 글자가 아니다.)
 * @endcode
 */
static bool parse_date(const char *text, gps_data_point *gdp)
{
    if (strlen(text) != 6)
    {
        return false;
    }
    for (int i = 0; i < 6; ++i)
    {
        if (!isdigit((unsigned char)text[i]))
        {
            return false;
        }
    }
    // 일
    gdp->day = (text[0] - '0') * 10 + (text[1] - '0');
    // 월
    gdp->month = (text[2] - '0') * 10 + (text[3] - '0');
    // 연: 두 자리("26")라서 2000을 더해 2026으로 만든다.
    gdp->year = 2000 + (text[4] - '0') * 10 + (text[5] - '0');
    return true;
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
 * @brief RMC 문장에서 시간, 날짜, 속도, 방향을 읽어 gdp에 채운다.
 *
 * 칸 번호는 fields[칸]이다.
 * - 1: 시간
 * - 2: 상태 ('A' = 정상, 'V' = 무효)
 * - 7: 속도 (노트)
 * - 8: 방향
 * - 9: 날짜
 *
 * 시간과 날짜는 위치를 못 잡아도 알려줄 때가 있어서, 상태와 상관없이 읽는다.
 *
 * @param[in]  fields split_fields로 나눈 칸들
 * @param[out] gdp    결과를 채울 상자
 *
 * @par 예제 1: 정상(A)일 때
 * @code
 * // "$GNRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,061026,003.1,W*xx"
 * // 12시 35분 19초, 2026년 10월 6일, datetime_valid = true
 * // speed_kmh  = 41.485 (22.4노트 x 1.852)
 * // course_deg = 84.4   (동쪽으로 조금 치우친 북동쪽)
 * // speed_valid = true, course_valid = true
 * @endcode
 *
 * @par 예제 2: 실내에서 위치를 못 잡았을 때(V)
 * @code
 * // "$GNRMC,123500.00,V,,,,,,,061026,8.82,W,N*2E"
 * // 12시 35분 0초, 2026년 10월 6일, datetime_valid = true
 * // (시간과 날짜는 알려줄 때가 있다.)
 * // speed_valid = false, course_valid = false
 * @endcode
 */
static void handle_rmc(char *fields[], gps_data_point *gdp)
{
    bool time_ok = parse_time(fields[1], gdp);
    bool date_ok = parse_date(fields[9], gdp);
    gdp->datetime_valid = time_ok && date_ok;

    if (fields[2][0] == 'A')
    {
        double knots;
        if (parse_number(fields[7], &knots))
        {
            gdp->speed_kmh = knots * 1.852; // 1노트 = 1.852km/h
            gdp->speed_valid = true;
        }
        gdp->course_valid = parse_number(fields[8], &(gdp->course_deg));
    }
}

/**
 * @brief GPS 장치를 열고, 통신 설정(날것 모드, 속도, 기다리는 시간)을 맞춘다.
 *
 * @retval >=0 센서 연결 번호(fd)
 * @retval  -1 장치를 열거나 설정하는 데 실패했다.
 *
 * @note 다 쓰면 호출한 쪽에서 close(fd)해야 한다.
 *
 * @par 예제 1: GPS가 USB에 꽂혀 있을 때
 * @code
 * int fd = prepare_gps_sensor(); // fd = 3 같은 숫자(0 이상)
 * // 0, 1, 2는 이미 키보드, 화면, 오류 출력이 쓰고 있어서 3부터 받는다.
 * close(fd);
 * @endcode
 *
 * @par 예제 2: GPS가 없을 때
 * @code
 * int fd = prepare_gps_sensor(); // fd = -1
 * // 화면에 출력: Failed to open GPS sensor: No such file or directory
 * @endcode
 */
int prepare_gps_sensor(void)
{
    // 1. GPS 장치를 열고, 나중에 데이터를 읽을 준비를 한다.
    // O_RDONLY: GPS가 보내는 데이터를 읽기만 한다.
    // O_NOCTTY: GPS 포트를 프로그램의 제어 터미널로 삼지 않는다.
    // O_NONBLOCK: 장치를 열 때 준비 신호를 기다리며 멈춰 있지 않게 한다.
    // |는 옵션을 합친다는 뜻이다. fd는 열린 연결을 가리키는 번호다.
    // A simulator can supply a pseudo-terminal without touching the real receiver.
    const char *device_path = getenv("GPS_SENSOR_DEVICE");
    if (device_path == NULL || device_path[0] == '\0')
        device_path = GPS_SENSOR_DEVICE_PATH;
    int fd = open(device_path, O_RDONLY | O_NOCTTY | O_NONBLOCK);
    // open()이 -1을 반환하면 장치를 여는 데 실패한 것이다.
    if (fd == -1)
    {
        perror("Failed to open GPS sensor");
        return -1;
    }

    // 연결을 열었으니, 이제 데이터를 읽을 때는 기다릴 수 있게 바꾼다.
    // F_SETFL은 이미 열린 연결의 옵션 중 변경 가능한 것만 바꾼다.
    // 0을 주면 변경 가능한 옵션을 끈다. 위에서 켠 것 중에는 O_NONBLOCK만 해당한다.
    // O_RDONLY는 그대로 유지되고, O_NOCTTY로 열었던 효과도 바뀌지 않는다.
    // 이 줄은 설정만 바꾼다. 실제 데이터는 나중에 read()로 읽는다.
    // read()가 얼마나 기다릴지는 별도의 통신 설정에 따라 달라진다.
    // if 안에서도 fcntl()은 실행된다. 실행 결과가 -1이면 설정에 실패한 것이다.
    // 설정은 한 번만 하면 되므로 if를 쓴다. 계속 읽을 때는 read()를 반복한다.
    if (fcntl(fd, F_SETFL, 0) == -1)
    {
        perror("Failed to set blocking mode");
        // 설정에 실패했으므로 열린 연결을 닫고 실패를 알린다.
        close(fd);
        return -1;
    }

    // 장치의 현재 통신 설정을 담을 변수를 만든다.
    struct termios tty;

    // fd에 연결된 장치의 현재 설정을 tty에 복사한다.
    // &tty는 설정을 저장할 변수의 주소다.
    // GPS 데이터를 읽는 것이 아니라, 통신 설정을 가져오는 것이다.
    if (tcgetattr(fd, &tty) != 0)
    {
        // 설정을 가져오는 데 실패하면 오류를 출력하고 연결을 닫는다.
        perror("Failed to get serial settings");
        close(fd);
        return -1;
    }

    // 지금부터 tty(방금 복사한 설정표)를 우리가 원하는 값으로 고친다.
    // 아직 장치에는 아무 영향이 없다. 아래 tcsetattr()를 해야 실제로 적용된다.

    // [날것 모드] 터미널은 원래 친절해서 글자를 마음대로 바꾼다.
    // (예: 줄바꿈 변환, 입력한 글자 되돌려 보여주기)
    // GPS 데이터는 한 글자도 바뀌면 안 되므로, 이런 친절을 전부 끈다.
    cfmakeraw(&tty);

    // [속도] 두 기기는 같은 속도로 말해야 서로 알아듣는다. 빠르게 말하는 사람과
    // 느리게 듣는 사람이 만나면 대화가 안 되는 것과 같다.
    // 읽기(input)와 쓰기(output) 속도를 둘 다 115200으로 맞춘다.
    cfsetispeed(&tty, GPS_SENSOR_BAUD_RATE); // 받는(읽는) 속도
    cfsetospeed(&tty, GPS_SENSOR_BAUD_RATE); // 보내는(쓰는) 속도

    // CLOCAL: 모뎀 신호선(옛날 전화선 모뎀이 쓰던 신호)을 무시한다.
    //         우리 GPS는 USB로 직접 연결돼 있어서 그 신호가 필요 없다.
    // CREAD:  수신기를 켠다. 이걸 켜야 GPS가 보낸 데이터를 받는다. (귀를 여는 것)
    tty.c_cflag |= (CLOCAL | CREAD);

    // [기다리는 시간] 데이터가 안 올 때 read()가 얼마나 기다릴지 정한다.
    // VMIN = 0:   "한 글자도 안 와도 괜찮으니 시간이 되면 돌아와라"
    // VTIME = 10: 최대 1초 기다린다. (단위가 0.1초라서 10 x 0.1초 = 1초)
    // 이 값이 없으면 GPS가 조용할 때 프로그램이 영원히 멈춰 있을 수 있다.
    tty.c_cc[VMIN] = 0;
    tty.c_cc[VTIME] = 10;
    // Leave room for scheduling jitter when a simulator emits at exactly 1 Hz.
    const char *timeout = getenv("GPS_SENSOR_TIMEOUT_DS");
    if (timeout != NULL)
    {
        char *end;
        long value = strtol(timeout, &end, 10);
        if (end == timeout || *end != '\0' || value < 1 || value > 255)
        {
            fprintf(stderr, "GPS_SENSOR_TIMEOUT_DS must be between 1 and 255.\n");
            close(fd);
            return -1;
        }
        tty.c_cc[VTIME] = (cc_t)value;
    }

    // tty에 담긴 설정을 실제 장치에 적용한다.
    // TCSANOW는 변경한 설정을 지금 바로 적용하라는 뜻이다.
    // TCSANOW: Terminal Control: Set Act Now
    // tty를 변경하지 않았다면 기존 설정을 그대로 다시 적용하게 된다.
    if (tcsetattr(fd, TCSANOW, &tty) != 0)
    {
        // 설정 적용에 실패하면 오류를 출력하고 연결을 닫는다.
        perror("Failed to apply serial settings");
        close(fd);
        return -1;
    }

    // 연결을 닫지 않고 번호를 돌려준다. 호출한 쪽에서 읽고, 다 쓰면 close(fd)한다.
    line_len = 0;
    return fd;
}

/**
 * @brief GPS가 1초마다 보내는 문장 중 GGA(위치)와 RMC(시간, 속도)를 한 쌍 읽어 gdp에 채운다.
 *
 * 한 번 읽을 때마다 gdp를 0(false)으로 비우고 시작하므로, 이전 값이 남지 않는다.
 *
 * @param[in]  gps_fd prepare_gps_sensor가 돌려준 연결 번호
 * @param[out] gdp    결과를 채울 상자
 *
 * @retval  0 한 쌍을 읽었다.
 * @retval -1 gdp가 NULL이거나, 정해진 시간(1초) 동안 데이터가 안 왔다.
 *
 * @note 실내처럼 위치를 못 잡는 상황은 오류가 아니다. 그때도 0을 반환하고,
 *       읽은 값 중 유효한 것만 *_valid를 true로 한다.
 *
 * @par 예제 1: 위치를 잡았을 때
 * @code
 * // "$GNRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,061026,003.1,W*xx"
 * // "$GNGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*xx"
 * read_gps(fd, &gdp); // 반환 0
 * // position_valid  = true
 * // latitude_deg    = 48.1173
 * // longitude_deg   = 11.51666667
 * // satellites_used = 8
 * // speed_kmh       = 41.485
 * // 2026-10-06 12:35:19
 * @endcode
 *
 * @par 예제 2: 실내에서 위치를 못 잡았을 때
 * @code
 * // "$GNRMC,,V,,,,,,,,,,N*4D"
 * // "$GNGGA,,,,,,0,00,99.99,,,,,,*56"
 * read_gps(fd, &gdp); // 반환 0 (오류가 아니다)
 * // 모든 *_valid = false, satellites_used = 0
 * @endcode
 *
 * @par 예제 3: 실패할 때
 * @code
 * read_gps(fd, &gdp);  // -1 (1초 동안 아무것도 안 왔다)
 * read_gps(fd, NULL);  // -1, 화면에 출력: gdp is NULL
 * @endcode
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

int read_gps(int gps_fd, gps_data_point *gdp)
{
    // gdp는 결과를 채워 넣을 상자다. 상자가 없으면(NULL) 담을 곳이 없으니 실패로 돌려보낸다.
    if (gdp == NULL)
    {
        fprintf(stderr, "gdp is NULL\n");
        return -1;
    }
    // gdp 안의 값을 전부 0으로 비운다.
    memset(gdp, 0, sizeof(*gdp));

    // GPS는 1초마다 여러 종류의 문장을 보낸다. 우리는 GGA(위치)와 RMC(시간, 속도) 둘이 필요하다.
    // 둘 다 받을 때까지 한 줄씩 읽는다.
    bool got_gga = false;
    bool got_rmc = false;
    char line[LINE_SIZE];
    while (!(got_gga && got_rmc))
    {
        if (read_line(gps_fd, line, sizeof(line)) == -1)
        {
            return -1; // 1초 동안 데이터가 안 왔다.
        }
        if (!nmea_checksum_ok(line))
        {
            continue; // 체크섬 검사에 실패한(깨진) 문장이니 버리고 다음 줄을 읽는다.
        }

        char *fields[NMEA_MAX_FIELDS];
        int count = split_fields(line, fields, NMEA_MAX_FIELDS);

        // fields[0]: 문장 이름. 예: GNRMC, GPGSV
        // 앞 2글자(GN, GP 등): 어떤 위성 시스템인지
        // 끝 3글자(RMC, GSV 등): 문장의 종류
        size_t name_len = strlen(fields[0]);
        if (name_len < 3)
        {
            continue;
        }
        const char *kind = fields[0] + name_len - 3;
        // count: 칸이 충분히 있는지 확인한다. 모자라면 fields[칸]이 엉뚱한 곳을 가리킨다.
        if (strcmp(kind, "GGA") == 0 && count >= 15)
        {
            handle_gga(fields, gdp);
            got_gga = true;
        }
        else if (strcmp(kind, "RMC") == 0 && count >= 12)
        {
            handle_rmc(fields, gdp);
            got_rmc = true;
        }
    }

    // RMC가 GGA보다 먼저 오므로 마지막에 정리한다.
    // 위치를 못 잡았으면 속도와 방향도 믿지 않는다.
    if (!(gdp->position_valid))
    {
        gdp->speed_valid = false;
        gdp->course_valid = false;
        gdp->speed_kmh = 0;
        gdp->course_deg = 0;
    }

    return 0;
}
