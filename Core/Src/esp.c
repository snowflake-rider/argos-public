/*
 * esp.c
 * ESP-01 AT 명령 처리. 수신은 링 버퍼에 쌓았다가 ESP_Task / 명령 대기 중에 줄 단위로 해석
 * 서버 데이터는 "+IPD,길이:데이터" 로 오며, 길이만큼 그대로 ESP_OnData 로 넘김 (한글 UTF-8 그대로)
 */
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "esp.h"

#define RX_BUF 8192
#define RETRY_MS 5000		// 접속 실패 후 다시 시도할 간격

static UART_HandleTypeDef *esp_uart;
static volatile uint8_t rxbuf[RX_BUF];
static volatile uint16_t rx_head, rx_tail;

static char line[256];		// 지금 모으는 줄
static int line_len;
static int ipd_left;		// +IPD 데이터 중 남은 바이트
static char ipd[512];
static int ipd_len;

static volatile uint8_t got_ok, got_err, got_prompt, got_send_ok;
static uint8_t wifi_up, tcp_up;
static esp_state_t state = ESP_OFF;
static uint32_t last_try;
static char ip_addr[16];

__weak void ESP_OnConnected(void) {}
__weak void ESP_OnData(const char *data, int len) { (void)data; (void)len; }

static volatile uint32_t rx_count;	// 진단용 : 지금까지 받은 바이트 수

void ESP_RxByte(uint8_t b)
{
	rx_count++;
	uint16_t next = (rx_head + 1) % RX_BUF;
	if(next != rx_tail)		// 가득 차면 버림
	{
		rxbuf[rx_head] = b;
		rx_head = next;
	}
}

static void handle_line(void)
{
	line[line_len] = 0;
	if(line_len == 0)
		return;
	if(!strcmp(line, "OK") || !strcmp(line, "ALREADY CONNECTED") || !strcmp(line, "no change"))
		got_ok = 1;
	else if(!strcmp(line, "ERROR") || !strcmp(line, "FAIL"))
		got_err = 1;
	else if(!strcmp(line, "SEND OK"))
		got_send_ok = 1;
	else if(!strcmp(line, "SEND FAIL"))
		got_err = 1;
	else if(!strcmp(line, "CLOSED") || !strcmp(line, "0,CLOSED"))
	{
		if(tcp_up)
			printf("esp : server closed\r\n");
		tcp_up = 0;
	}
	else if(!strcmp(line, "WIFI DISCONNECT"))
	{
		printf("esp : wifi disconnected\r\n");
		wifi_up = 0;
		tcp_up = 0;
	}
	else if(!strcmp(line, "WIFI GOT IP"))
		wifi_up = 1;
	else if(!strncmp(line, "+CIFSR:STAIP,\"", 14))
	{
		char *e = strchr(line + 14, '"');
		if(e && e - (line + 14) < (int)sizeof(ip_addr))
		{
			memcpy(ip_addr, line + 14, e - (line + 14));
			ip_addr[e - (line + 14)] = 0;
		}
	}
}

// 쌓인 수신 바이트 해석
static void esp_poll(void)
{
	while(rx_tail != rx_head)
	{
		uint8_t b = rxbuf[rx_tail];
		rx_tail = (rx_tail + 1) % RX_BUF;

		if(ipd_left)	// +IPD 데이터 부분
		{
			ipd[ipd_len++] = b;
			ipd_left--;
			if(ipd_left == 0 || ipd_len == sizeof(ipd))
			{
				ESP_OnData(ipd, ipd_len);
				ipd_len = 0;
			}
			continue;
		}
		if(b == '\n')
		{
			if(line_len && line[line_len - 1] == '\r')
				line_len--;
			handle_line();
			line_len = 0;
			continue;
		}
		if(line_len < (int)sizeof(line) - 1)
			line[line_len++] = b;
		if(line_len == 1 && b == '>')		// AT+CIPSEND 프롬프트 (줄바꿈 없음)
		{
			got_prompt = 1;
			line_len = 0;
		}
		else if(b == ':' && !strncmp(line, "+IPD,", 5))	// +IPD,길이:  또는 +IPD,번호,길이:
		{
			line[line_len] = 0;
			char *comma = strrchr(line, ',');
			ipd_left = atoi(comma + 1);
			ipd_len = 0;
			line_len = 0;
		}
	}
}

static void esp_write(const char *s, int len)
{
	HAL_UART_Transmit(esp_uart, (uint8_t *)s, len, 1000);
}

// AT 명령을 보내고 OK / ERROR 를 기다림. 0 = OK, -1 = ERROR, -2 = 응답 없음
static int esp_cmd(const char *cmd, uint32_t timeout)
{
	char buf[160];
	int len = snprintf(buf, sizeof(buf), "%s\r\n", cmd);
	esp_poll();
	got_ok = got_err = 0;
	esp_write(buf, len);
	uint32_t start = HAL_GetTick();
	while(HAL_GetTick() - start < timeout)
	{
		esp_poll();
		if(got_ok)
			return 0;
		if(got_err)
			return -1;
	}
	return -2;
}

void ESP_Init(UART_HandleTypeDef *huart)
{
	esp_uart = huart;
	rx_head = rx_tail = 0;
	state = ESP_OFF;
	last_try = HAL_GetTick() - RETRY_MS;
}

esp_state_t ESP_State(void)
{
	return state;
}

const char *ESP_IP(void)
{
	return ip_addr;
}

// 한 단계씩 접속 (모듈 확인 -> WiFi -> 서버). 각 단계는 응답을 기다리는 동안만 멈춤
static void esp_connect(void)
{
	if(esp_cmd("AT", 500) != 0 && esp_cmd("AT", 500) != 0)
	{
		if(state != ESP_OFF)
			printf("esp : no response (wiring/power)\r\n");
		state = ESP_OFF;
		return;
	}
	if(state == ESP_OFF)
	{
		esp_cmd("ATE0", 500);			// 명령 되돌려 보내기 끔
		esp_cmd("AT+CWMODE=1", 1000);	// 스테이션 모드
#ifdef ARGOS_REVERSE_API
        /* The ESP can retain an old TCP connection across an STM32 reset. */
        esp_cmd("AT+CIPCLOSE", 1000);
#endif
		esp_cmd("AT+CIPMUX=0", 1000);	// 연결 하나
		state = ESP_NO_WIFI;
	}

	if(!wifi_up)
	{
		// ESP-01 은 마지막 AP 를 기억해서 스스로 다시 붙으므로 먼저 IP 가 있는지 확인
		ip_addr[0] = 0;
		esp_cmd("AT+CIFSR", 1000);
		if(ip_addr[0] && strcmp(ip_addr, "0.0.0.0"))
			wifi_up = 1;
		else
		{
			char cmd[128];
			printf("esp : wifi connecting %s\r\n", WIFI_SSID);
			snprintf(cmd, sizeof(cmd), "AT+CWJAP=\"%s\",\"%s\"", WIFI_SSID, WIFI_PASS);
			if(esp_cmd(cmd, 20000) != 0)
			{
				printf("esp : wifi connect failed\r\n");
				state = ESP_NO_WIFI;
				return;
			}
			esp_cmd("AT+CIFSR", 1000);
			wifi_up = 1;
		}
		printf("esp : wifi ok, ip %s\r\n", ip_addr);
	}
	state = ESP_NO_SERVER;

	char cmd[96];
	printf("esp : server connecting %s:%d\r\n", SERVER_IP, SERVER_PORT);
	snprintf(cmd, sizeof(cmd), "AT+CIPSTART=\"TCP\",\"%s\",%d", SERVER_IP, SERVER_PORT);
	if(esp_cmd(cmd, 5000) != 0)
	{
		printf("esp : server connect failed\r\n");
		return;
	}
	tcp_up = 1;
	state = ESP_ONLINE;
	printf("esp : server connected\r\n");
	ESP_OnConnected();
}

void ESP_Task(void)
{
	esp_poll();
	if(state == ESP_ONLINE && !tcp_up)
    {
        state = wifi_up ? ESP_NO_SERVER : ESP_NO_WIFI;
        return; /* Let the UI mark cached positions offline before retrying. */
    }
	if(state != ESP_ONLINE && HAL_GetTick() - last_try >= RETRY_MS)
	{
		esp_connect();
		last_try = HAL_GetTick();
	}
}

void ESP_Close(void)
{
    if(tcp_up) esp_cmd("AT+CIPCLOSE", 1000);
    tcp_up = 0;
    state = wifi_up ? ESP_NO_SERVER : ESP_NO_WIFI;
}

// ---------------- 진단용 ----------------
uint32_t ESP_RxCount(void)
{
	return rx_count;
}

// 명령을 보내고 ms 동안 받은 내용을 그대로 출력 (보이지 않는 문자는 <XX>)
void ESP_Raw(const char *cmd, uint32_t ms)
{
	char buf[160];
	int len = snprintf(buf, sizeof(buf), "%s\r\n", cmd);
	rx_tail = rx_head;		// 이전 내용 버림
	esp_write(buf, len);
	uint32_t start = HAL_GetTick(), n = 0;
	printf("[");
	while(HAL_GetTick() - start < ms)
	{
		while(rx_tail != rx_head)
		{
			uint8_t b = rxbuf[rx_tail];
			rx_tail = (rx_tail + 1) % RX_BUF;
			n++;
			if(b >= 0x20 && b < 0x7F)
				printf("%c", b);
			else if(b == '\n')
				printf("\\n");
			else if(b != '\r')
				printf("<%02X>", b);
		}
	}
	printf("] %lu bytes\r\n", (unsigned long)n);
}

int ESP_Send(const char *data, int len)
{
	char cmd[32];
	if(state != ESP_ONLINE)
		return -1;
	snprintf(cmd, sizeof(cmd), "AT+CIPSEND=%d", len);
	got_prompt = got_send_ok = 0;
	esp_poll();
	got_ok = got_err = 0;
	strcat(cmd, "\r\n");
	esp_write(cmd, strlen(cmd));
	uint32_t start = HAL_GetTick();
	while(!got_prompt)
	{
		esp_poll();
		if(got_err || HAL_GetTick() - start > 1000)
		{
			printf("esp : send failed (no prompt)\r\n");
			tcp_up = 0;
			return -1;
		}
	}
	esp_write(data, len);
	start = HAL_GetTick();
	while(!got_send_ok)
	{
		esp_poll();
		if(got_err || HAL_GetTick() - start > 3000)
		{
			printf("esp : send failed\r\n");
			tcp_up = 0;
			return -1;
		}
	}
	return 0;
}
