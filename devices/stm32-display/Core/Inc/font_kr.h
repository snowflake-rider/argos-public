/*
 * font_kr.h
 * TFT 용 비트맵 폰트 (tools/make_font.py 로 생성한 Core/Src/font_kr.c)
 *  반각 12x24 : ASCII 0x20~0x7E
 *  전각 24x24 : KS X 1001 한글 2350자 + 기호 몇 개 (font_full_code 는 유니코드 오름차순)
 *  1비트, 가로줄 단위, 왼쪽 픽셀이 MSB
 */
#ifndef INC_FONT_KR_H_
#define INC_FONT_KR_H_

#include <stdint.h>

#define FONT_H 24
#define FONT_HALF_W 12
#define FONT_FULL_W 24
#define FONT_HALF_N 95

extern const uint8_t font_half[FONT_HALF_N][2 * FONT_H];
extern const uint16_t font_full_n;			// 전각 글자 수
extern const uint16_t font_full_code[];
extern const uint8_t font_full[][3 * FONT_H];

#endif /* INC_FONT_KR_H_ */
