/*
 * tft.h
 * 2.2" 240x320 SPI TFT (ILI9341, ST7789 자동 구분) - 가로 320x240 으로 사용
 * 배선 : SCK PB13, SDI(MOSI) PB15, SDO(MISO) PB14, CS PB12, DC PB1, RESET PB2, VCC/LED 3.3V
 * 글자 : font_kr.c (반각 12x24 ASCII, 전각 24x24 한글 2350자), 문자열은 UTF-8
 */
#ifndef INC_TFT_H_
#define INC_TFT_H_

#include "main.h"

#define TFT_W 320
#define TFT_H 240
#define TFT_FLIP 0		// 화면이 위아래로 뒤집혀 보이면 1

// RGB565
#define TFT_BLACK   0x0000
#define TFT_WHITE   0xFFFF
#define TFT_GRAY    0x8410
#define TFT_DGRAY   0x39E7
#define TFT_RED     0xF800
#define TFT_GREEN   0x07E0
#define TFT_YELLOW  0xFFE0
#define TFT_ORANGE  0xFD20
#define TFT_NAVY    0x10A6
#define TFT_BLUE    0x2C5F
#define TFT_RGB(r, g, b) ((uint16_t)((((r) & 0xF8) << 8) | (((g) & 0xFC) << 3) | ((b) >> 3)))

typedef enum { TFT_ILI9341, TFT_ST7789 } tft_type_t;

tft_type_t TFT_Init(SPI_HandleTypeDef *hspi);
void TFT_FillRect(int x, int y, int w, int h, uint16_t color);
void TFT_Fill(uint16_t color);
int TFT_DrawText(int x, int y, const char *utf8, uint16_t fg, uint16_t bg, int scale);	// 그린 폭(px)
int TFT_TextWidth(const char *utf8, int scale);
int TFT_DrawTextWrap(int x, int y, int w, int lineH, int maxLines, const char *utf8, uint16_t fg, uint16_t bg);	// 쓴 줄 수

#endif /* INC_TFT_H_ */
