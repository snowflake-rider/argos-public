/*
 * tft.c
 * 2.2" 240x320 SPI TFT 드라이버 (ILI9341 / ST7789) + UTF-8 한글 출력
 */
#include <stdio.h>
#include <string.h>
#include "tft.h"
#include "font_kr.h"

static SPI_HandleTypeDef *tft_spi;
static tft_type_t tft_type;
static uint8_t pixbuf[FONT_FULL_W * FONT_H * 2 * 4];	// 글자 하나(2배 크기까지) 또는 색 채우기용

#define CS_LOW()   HAL_GPIO_WritePin(TFT_CS_GPIO_Port, TFT_CS_Pin, GPIO_PIN_RESET)
#define CS_HIGH()  HAL_GPIO_WritePin(TFT_CS_GPIO_Port, TFT_CS_Pin, GPIO_PIN_SET)
#define DC_CMD()   HAL_GPIO_WritePin(TFT_DC_GPIO_Port, TFT_DC_Pin, GPIO_PIN_RESET)
#define DC_DATA()  HAL_GPIO_WritePin(TFT_DC_GPIO_Port, TFT_DC_Pin, GPIO_PIN_SET)

static void tft_cmd(uint8_t c, const uint8_t *data, uint16_t len)
{
	CS_LOW();
	DC_CMD();
	HAL_SPI_Transmit(tft_spi, &c, 1, 10);
	if(len)
	{
		DC_DATA();
		HAL_SPI_Transmit(tft_spi, (uint8_t *)data, len, 100);
	}
	CS_HIGH();
}

// 명령 뒤에 n 바이트 읽기 (읽기는 쓰기보다 느려야 해서 잠시 SPI 속도를 낮춤)
static void tft_read(uint8_t c, uint8_t *buf, uint16_t n)
{
	uint32_t br = tft_spi->Init.BaudRatePrescaler;
	tft_spi->Init.BaudRatePrescaler = SPI_BAUDRATEPRESCALER_32;
	HAL_SPI_Init(tft_spi);
	CS_LOW();
	DC_CMD();
	HAL_SPI_Transmit(tft_spi, &c, 1, 10);
	DC_DATA();
	HAL_SPI_Receive(tft_spi, buf, n, 10);
	CS_HIGH();
	tft_spi->Init.BaudRatePrescaler = br;
	HAL_SPI_Init(tft_spi);
}

static void tft_window(int x, int y, int w, int h)
{
	uint8_t d[4];
	d[0] = x >> 8; d[1] = x; d[2] = (x + w - 1) >> 8; d[3] = x + w - 1;
	tft_cmd(0x2A, d, 4);
	d[0] = y >> 8; d[1] = y; d[2] = (y + h - 1) >> 8; d[3] = y + h - 1;
	tft_cmd(0x2B, d, 4);
	tft_cmd(0x2C, NULL, 0);
}

static void tft_pixels(const uint8_t *buf, uint16_t len)
{
	CS_LOW();
	DC_DATA();
	HAL_SPI_Transmit(tft_spi, (uint8_t *)buf, len, 100);
	CS_HIGH();
}

// 명령, 데이터 개수(0x80 이면 뒤에 대기 ms 1바이트), 데이터... / 0x00 으로 끝
static const uint8_t init_ili9341[] = {
	0xEF, 3, 0x03, 0x80, 0x02,
	0xCF, 3, 0x00, 0xC1, 0x30,
	0xED, 4, 0x64, 0x03, 0x12, 0x81,
	0xE8, 3, 0x85, 0x00, 0x78,
	0xCB, 5, 0x39, 0x2C, 0x00, 0x34, 0x02,
	0xF7, 1, 0x20,
	0xEA, 2, 0x00, 0x00,
	0xC0, 1, 0x23,			// 전원 제어
	0xC1, 1, 0x10,
	0xC5, 2, 0x3E, 0x28,	// VCOM
	0xC7, 1, 0x86,
	0x37, 1, 0x00,
	0x3A, 1, 0x55,			// 16비트 색
	0xB1, 2, 0x00, 0x18,
	0xB6, 3, 0x08, 0x82, 0x27,
	0xF2, 1, 0x00,
	0x26, 1, 0x01,			// 감마
	0xE0, 15, 0x0F, 0x31, 0x2B, 0x0C, 0x0E, 0x08, 0x4E, 0xF1, 0x37, 0x07, 0x10, 0x03, 0x0E, 0x09, 0x00,
	0xE1, 15, 0x00, 0x0E, 0x14, 0x03, 0x11, 0x07, 0x31, 0xC1, 0x48, 0x08, 0x0F, 0x0C, 0x31, 0x36, 0x0F,
	0x11, 0x80, 120,		// 슬립 해제
	0x29, 0x80, 20,			// 화면 켜기
	0x00
};
static const uint8_t init_st7789[] = {
	0x3A, 1, 0x55,			// 16비트 색
	0x21, 0,				// 색 반전 (ST7789 모듈은 대부분 켜야 정상 색)
	0x13, 0,
	0x11, 0x80, 120,
	0x29, 0x80, 20,
	0x00
};

static void tft_run(const uint8_t *p)
{
	while(*p)
	{
		uint8_t c = *p++;
		uint8_t n = *p++;
		if(n & 0x80)
		{
			tft_cmd(c, NULL, 0);
			HAL_Delay(*p++);
		}
		else
		{
			tft_cmd(c, p, n);
			p += n;
		}
	}
}

tft_type_t TFT_Init(SPI_HandleTypeDef *hspi)
{
	uint8_t id1[4] = {0}, id2[4] = {0};
	tft_spi = hspi;

	CS_HIGH();
	HAL_GPIO_WritePin(TFT_RST_GPIO_Port, TFT_RST_Pin, GPIO_PIN_RESET);
	HAL_Delay(20);
	HAL_GPIO_WritePin(TFT_RST_GPIO_Port, TFT_RST_Pin, GPIO_PIN_SET);
	HAL_Delay(150);
	tft_cmd(0x01, NULL, 0);		// 소프트웨어 리셋
	HAL_Delay(150);

	// 칩 구분 : ILI9341 은 0xD3 -> xx 00 93 41, ST7789 는 0x04 -> 85 85 52 근처 값
	tft_read(0xD3, id1, 4);
	tft_read(0x04, id2, 4);
	if(id1[2] == 0x93 && id1[3] == 0x41)
		tft_type = TFT_ILI9341;
	else if(id2[1] == 0x85 || id2[2] == 0x85 || id2[1] == 0x42 || id2[2] == 0x52)
		tft_type = TFT_ST7789;
	else
		tft_type = TFT_ILI9341;		// 못 읽으면 (MISO 미연결 등) 가장 흔한 ILI9341
	printf("TFT : ID D3=%02X %02X %02X %02X, 04=%02X %02X %02X %02X -> %s\r\n",
		id1[0], id1[1], id1[2], id1[3], id2[0], id2[1], id2[2], id2[3], tft_type == TFT_ST7789 ? "ST7789" : "ILI9341");

	uint8_t madctl;
	if(tft_type == TFT_ILI9341)
	{
		tft_run(init_ili9341);
		madctl = TFT_FLIP ? 0xE8 : 0x28;	// 가로 (MV, BGR)
	}
	else
	{
		tft_run(init_st7789);
		madctl = TFT_FLIP ? 0xA0 : 0x60;	// 가로 (MV, MX)
	}
	tft_cmd(0x36, &madctl, 1);
	TFT_Fill(TFT_BLACK);
	return tft_type;
}

void TFT_FillRect(int x, int y, int w, int h, uint16_t color)
{
	if(x < 0) { w += x; x = 0; }
	if(y < 0) { h += y; y = 0; }
	if(x + w > TFT_W) w = TFT_W - x;
	if(y + h > TFT_H) h = TFT_H - y;
	if(w <= 0 || h <= 0)
		return;
	uint32_t n = (uint32_t)w * h;
	uint32_t chunk = sizeof(pixbuf) / 2;
	for(uint32_t i = 0; i < chunk && i < n; i++)
	{
		pixbuf[2 * i] = color >> 8;
		pixbuf[2 * i + 1] = color;
	}
	tft_window(x, y, w, h);
	CS_LOW();
	DC_DATA();
	while(n)
	{
		uint32_t k = n < chunk ? n : chunk;
		HAL_SPI_Transmit(tft_spi, pixbuf, k * 2, 100);
		n -= k;
	}
	CS_HIGH();
}

void TFT_Fill(uint16_t color)
{
	TFT_FillRect(0, 0, TFT_W, TFT_H, color);
}

// UTF-8 한 글자 -> 유니코드. 읽은 바이트 수를 *len 에
static uint32_t utf8_next(const char *s, int *len)
{
	const uint8_t *p = (const uint8_t *)s;
	if(p[0] < 0x80) { *len = 1; return p[0]; }
	if((p[0] & 0xE0) == 0xC0 && (p[1] & 0xC0) == 0x80) { *len = 2; return ((p[0] & 0x1F) << 6) | (p[1] & 0x3F); }
	if((p[0] & 0xF0) == 0xE0 && (p[1] & 0xC0) == 0x80 && (p[2] & 0xC0) == 0x80)
	{
		*len = 3;
		return ((p[0] & 0x0F) << 12) | ((p[1] & 0x3F) << 6) | (p[2] & 0x3F);
	}
	*len = 1;			// 깨진 바이트는 하나씩 건너뜀
	return '?';
}

static const uint8_t *glyph(uint32_t code, int *w)
{
	if(code >= 0x20 && code < 0x7F)
	{
		*w = FONT_HALF_W;
		return font_half[code - 0x20];
	}
	*w = FONT_FULL_W;
	int lo = 0, hi = font_full_n - 1;		// 유니코드 오름차순 -> 이진 탐색
	while(lo <= hi)
	{
		int mid = (lo + hi) / 2;
		if(font_full_code[mid] == code)
			return font_full[mid];
		if(font_full_code[mid] < code)
			lo = mid + 1;
		else
			hi = mid - 1;
	}
	return NULL;		// 폰트에 없는 글자 -> 네모
}

static int char_width(uint32_t code, int scale)
{
	int w;
	glyph(code, &w);
	return w * scale;
}

static void draw_glyph(int x, int y, uint32_t code, uint16_t fg, uint16_t bg, int scale)
{
	int w;
	const uint8_t *g = glyph(code, &w);
	int nb = (w + 7) / 8;
	int W = w * scale, H = FONT_H * scale;
	if(x < 0 || y < 0 || x + W > TFT_W || y + H > TFT_H)
		return;
	uint8_t *p = pixbuf;
	for(int Y = 0; Y < H; Y++)
	{
		int gy = Y / scale;
		for(int X = 0; X < W; X++)
		{
			int gx = X / scale;
			int on;
			if(g)
				on = g[gy * nb + gx / 8] & (0x80 >> (gx % 8));
			else	// 없는 글자는 테두리 네모
				on = (gy == 3 || gy == FONT_H - 4) ? (gx >= 3 && gx < w - 3) : (gx == 3 || gx == w - 4) && gy > 3 && gy < FONT_H - 4;
			uint16_t c = on ? fg : bg;
			*p++ = c >> 8;
			*p++ = c;
		}
	}
	tft_window(x, y, W, H);
	tft_pixels(pixbuf, W * H * 2);
}

int TFT_DrawText(int x, int y, const char *s, uint16_t fg, uint16_t bg, int scale)
{
	int x0 = x, n;
	if(scale < 1) scale = 1;
	if(scale > 2) scale = 2;	// pixbuf 크기
	while(*s)
	{
		uint32_t code = utf8_next(s, &n);
		s += n;
		int w = char_width(code, scale);
		if(x + w > TFT_W)
			break;
		draw_glyph(x, y, code, fg, bg, scale);
		x += w;
	}
	return x - x0;
}

int TFT_TextWidth(const char *s, int scale)
{
	int w = 0, n;
	while(*s)
	{
		w += char_width(utf8_next(s, &n), scale);
		s += n;
	}
	return w;
}

// 폭 w 안에서 띄어쓰기 단위로 줄을 바꿔 씀 (한 단어가 폭보다 길면 글자 단위로 자름)
int TFT_DrawTextWrap(int x, int y, int w, int lineH, int maxLines, const char *s, uint16_t fg, uint16_t bg)
{
	int lines = 0;
	while(*s && lines < maxLines)
	{
		while(*s == ' ')
			s++;
		if(*s == '\n')
		{
			TFT_FillRect(x, y + lines * lineH, w, FONT_H, bg);
			lines++;
			s++;
			continue;
		}
		const char *p = s, *cut = NULL;
		int px = 0, n;
		while(*p && *p != '\n')
		{
			uint32_t code = utf8_next(p, &n);
			int cw = char_width(code, 1);
			if(px + cw > w)
				break;
			px += cw;
			p += n;
			if(*p == ' ' || *p == 0)
				cut = p;			// 여기까지는 단어가 안 잘림
		}
		const char *end = (*p && *p != '\n' && cut) ? cut : p;
		if(end == s)
			break;
		char line[128];
		int len = end - s < (int)sizeof(line) - 1 ? end - s : (int)sizeof(line) - 1;
		memcpy(line, s, len);
		line[len] = 0;
		int drawn = TFT_DrawText(x, y + lines * lineH, line, fg, bg, 1);
		TFT_FillRect(x + drawn, y + lines * lineH, w - drawn, FONT_H, bg);	// 줄 끝 이전 글자 지움
		lines++;
		s = end;
		if(*s == '\n') s++;
	}
	return lines;
}
