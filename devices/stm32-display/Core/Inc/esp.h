/*
 * esp.h
 * ESP-01(ESP8266, AT 펌웨어) WiFi TCP 클라이언트 - USART6 (PC6 TX -> ESP RX, PC7 RX <- ESP TX), 38400 (이 모듈의 설정 속도)
 * WiFi 접속, 서버 TCP 접속, 끊기면 다시 접속, 데이터 송수신만 담당 (메시지 형식은 main.c 에서)
 *
 * 사용 : 수신 인터럽트에서 ESP_RxByte() 호출, loop 에서 ESP_Task() 호출
 *        접속되면 ESP_OnConnected(), 서버 데이터가 오면 ESP_OnData() 가 불림 (main.c 에서 구현)
 */
#ifndef INC_ESP_H_
#define INC_ESP_H_

#include "main.h"

#include "argos_private.h" /* Kept outside the source tree; see ARGOS.md. */
#ifdef ARGOS_REVERSE_API
#include "argos_reverse_private.h"
#undef SERVER_IP
#undef SERVER_PORT
#define SERVER_IP REVERSE_API_HOST
#define SERVER_PORT REVERSE_API_PORT
#endif

typedef enum
{
	ESP_OFF,		// 모듈 응답 없음
	ESP_NO_WIFI,	// WiFi 접속 안 됨
	ESP_NO_SERVER,	// WiFi 는 됐지만 서버 접속 안 됨
	ESP_ONLINE		// 서버 접속됨
} esp_state_t;

void ESP_Init(UART_HandleTypeDef *huart);
void ESP_RxByte(uint8_t b);				// 수신 인터럽트에서 호출
void ESP_Task(void);					// loop 에서 계속 호출 (끊기면 다시 접속)
void ESP_Close(void);
int ESP_Send(const char *data, int len);	// 0 = 성공
esp_state_t ESP_State(void);
const char *ESP_IP(void);
uint32_t ESP_RxCount(void);					// 진단용 : 받은 바이트 수
void ESP_Raw(const char *cmd, uint32_t ms);	// 진단용 : 명령 보내고 받은 내용 그대로 출력

void ESP_OnConnected(void);					// 서버 접속 직후 (로그인 등)
void ESP_OnData(const char *data, int len);	// 서버에서 온 데이터 (조각으로 올 수 있음)

#endif /* INC_ESP_H_ */
