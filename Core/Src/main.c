/* USER CODE BEGIN Header */
/**
  ******************************************************************************
  * @file           : main.c
  * @brief          : Main program body
  ******************************************************************************
  * @attention
  *
  * Copyright (c) 2024 STMicroelectronics.
  * All rights reserved.
  *
  * This software is licensed under terms that can be found in the LICENSE file
  * in the root directory of this software component.
  * If no LICENSE file comes with this software, it is provided AS-IS.
  *
  ******************************************************************************
  */
/* USER CODE END Header */
/* Includes ------------------------------------------------------------------*/
#include "main.h"

/* Private includes ----------------------------------------------------------*/
/* USER CODE BEGIN Includes */
#include <stdio.h>
#include <string.h>
#include <dht.h>
#include "tft.h"
#include "esp.h"
#ifdef ARGOS_REVERSE_API
#include "reverse_http.h"
#include <math.h>
#endif
/* USER CODE END Includes */

/* Private typedef -----------------------------------------------------------*/
/* USER CODE BEGIN PTD */

/* USER CODE END PTD */

/* Private define ------------------------------------------------------------*/
/* USER CODE BEGIN PD */
#ifdef __GNUC__
/* With GCC, small printf (option LD Linker->Libraries->Small printf
   set to 'Yes') calls __io_putchar() */
#define PUTCHAR_PROTOTYPE int __io_putchar(int ch)
#else
#define PUTCHAR_PROTOTYPE int fputc(int ch, FILE *f)
#endif /* __GNUC__ */
#define ARR_CNT 5

// 센서 : DHT11 DATA -> PA15 (CN7 17번), CDS 모듈 AO -> PA0 (A0)  -> TFT 에 표시, 서버로 전송
// WiFi : ESP-01 (USART6, esp.h)  TFT : 2.2" 240x320 SPI (SPI2, tft.h)
// PC 시리얼(USART2, 115200) 시험 명령 : addr1 <주소>, addr2 <주소>  (TFT 에 주소 표시)
//                                       name1 <이름>, name2 <이름>  (칸 제목)
//                                       send <문자열>  (서버로 그대로 보냄)
//                                       status         (WiFi/서버 상태)
#define SENSOR_INTERVAL 5000	// ms (DHT11 은 1초에 1번 이상 읽으면 안 됨)
#define CDS_INVERT 1			// 대부분의 CDS 모듈은 어두울수록 AO 전압이 높음. 손으로 가렸는데 값이 커지면 0 으로

// ---- 서버 메시지 형식 (서버가 정해지면 이 부분과 server_Line(), sensor_Send() 만 바꿈) ----
// 지금은 기존 iot_server 형식 : 로그인 [ID:PW], 보내기 [받는ID]명령@값..., 받기 [보낸ID]명령@값...
// SERVER_LOGIN is provisioned privately through argos_private.h.
#define SQL_ID "LJH_SQL"		// DB 에 저장하는 클라이언트 ID
// 받는 명령 : ADDR@번호@도로명 주소 (번호 1 = 위쪽, 2 = 아래쪽 칸에 표시)
//             NAME@번호@이름 (칸 제목, 처음에는 "위치 1", "위치 2"), LED@ON / LED@OFF
/* USER CODE END PD */

/* Private macro -------------------------------------------------------------*/
/* USER CODE BEGIN PM */

/* USER CODE END PM */

/* Private variables ---------------------------------------------------------*/
ADC_HandleTypeDef hadc1;

SPI_HandleTypeDef hspi2;

UART_HandleTypeDef huart2;
UART_HandleTypeDef huart6;

/* USER CODE BEGIN PV */
uint8_t rx2char;
#define RX2_LINES 4				// PC 명령 대기열 (WiFi 접속 중 몇 초 멈춰도 줄을 잃지 않도록)
char rx2Data[RX2_LINES][200];	// 한글 주소 시험용으로 넉넉히 (UTF-8 한글 1자 = 3바이트)
volatile uint8_t rx2Head = 0, rx2Tail = 0;
uint8_t espchar;
char srvLine[300];				// 서버에서 온 한 줄
int srvLen = 0;
char addrText[2][256];			// TFT 에 표시할 두 사람의 주소
char addrName[2][32] = {"User 1", "User 2"};	// 칸 제목
volatile unsigned char addrNew = 0;	// 다시 그릴 칸 (비트 0 = 1번, 비트 1 = 2번)
static uint32_t lastServerData;
static uint8_t serverDataSeen;
#ifdef ARGOS_REVERSE_API
static rg_http_parser httpParser;
static argos_reverse_LocationResponse reverseResponse;
static uint32_t lastRequest, requestStarted, pollAfter = 10000, viewChanged;
static uint8_t httpPending, httpFailed, showGps;
static rg_environment environment;
static uint32_t environmentAt;
static uint8_t environmentSeen;
static uint8_t liveUser[2];
static double receivedAge[2];
static char gpsText[2][96];
#endif
/* USER CODE END PV */

/* Private function prototypes -----------------------------------------------*/
void SystemClock_Config(void);
static void MX_GPIO_Init(void);
static void MX_USART2_UART_Init(void);
static void MX_USART6_UART_Init(void);
static void MX_ADC1_Init(void);
static void MX_SPI2_Init(void);
/* USER CODE BEGIN PFP */
int CDS_Read(void);
void sensor_Event(void);
void sensor_Send(int t10, int humi, int light);
void gps_MarkOffline(void);
void server_Line(char *line);
void debug_Command(char *cmd);
void screen_Init(void);
void screen_Status(esp_state_t st);
void set_Address(int who, const char *addr, const char *name);
void screen_Address(int who);
void screen_Sensor(int ok, int t10, int humi, int light);
#ifdef ARGOS_REVERSE_API
void reverse_Task(void);
void reverse_Received(void);
#endif
/* USER CODE END PFP */

/* Private user code ---------------------------------------------------------*/
/* USER CODE BEGIN 0 */

/* USER CODE END 0 */

/**
  * @brief  The application entry point.
  * @retval int
  */
int main(void)
{

  /* USER CODE BEGIN 1 */

  /* USER CODE END 1 */

  /* MCU Configuration--------------------------------------------------------*/

  /* Reset of all peripherals, Initializes the Flash interface and the Systick. */
  HAL_Init();

  /* USER CODE BEGIN Init */

  /* USER CODE END Init */

  /* Configure the system clock */
  SystemClock_Config();

  /* USER CODE BEGIN SysInit */

  /* USER CODE END SysInit */

  /* Initialize all configured peripherals */
  MX_GPIO_Init();
  MX_USART2_UART_Init();
  MX_USART6_UART_Init();
  MX_ADC1_Init();
  MX_SPI2_Init();
  /* USER CODE BEGIN 2 */
  HAL_UART_Receive_IT(&huart2, &rx2char,1);
  HAL_UART_Receive_IT(&huart6, &espchar,1);

  // 온습도/밝기는 이 보드의 DHT11, CDS 로 읽어서 TFT 에 표시하고 WiFi 로 서버에 보냄
  printf("start main() : DHT11 + CDS -> TFT, WiFi(ESP-01)\r\n");
  DHT11_Init();
  TFT_Init(&hspi2);
  screen_Init();
  ESP_Init(&huart6);
  uint32_t lastSensor = HAL_GetTick() - SENSOR_INTERVAL;
  esp_state_t shownState = (esp_state_t)-1;
  /* USER CODE END 2 */

  /* Infinite loop */
  /* USER CODE BEGIN WHILE */
  while (1)
  {
      if(serverDataSeen && HAL_GetTick() - lastServerData >=
#ifdef ARGOS_REVERSE_API
          25000
#else
          10000
#endif
      )
      {
          gps_MarkOffline();
      }
	  while(rx2Tail != rx2Head)
	  {
			debug_Command(rx2Data[rx2Tail]);
			rx2Tail = (rx2Tail + 1) % RX2_LINES;
	  }
	  ESP_Task();			// WiFi/서버가 끊겨 있으면 다시 접속 (접속 중에는 몇 초 멈출 수 있음)
#ifdef ARGOS_REVERSE_API
      reverse_Task();
#endif
	  if(ESP_State() != shownState)
	  {
			shownState = ESP_State();
            if(shownState != ESP_ONLINE) gps_MarkOffline();
			screen_Status(shownState);
	  }
	  for(int i = 0; i < 2; i++)
	  {
			if(addrNew & (1 << i))
			{
				addrNew &= ~(1 << i);
				screen_Address(i);
			}
	  }
	  if(HAL_GetTick() - lastSensor >= SENSOR_INTERVAL
#ifdef ARGOS_REVERSE_API
         && !httpPending
#endif
      )
	  {
			lastSensor = HAL_GetTick();
			sensor_Event();
	  }

    /* USER CODE END WHILE */

    /* USER CODE BEGIN 3 */
  }
  /* USER CODE END 3 */
}

/**
  * @brief System Clock Configuration
  * @retval None
  */
void SystemClock_Config(void)
{
  RCC_OscInitTypeDef RCC_OscInitStruct = {0};
  RCC_ClkInitTypeDef RCC_ClkInitStruct = {0};

  /** Configure the main internal regulator output voltage
  */
  __HAL_RCC_PWR_CLK_ENABLE();
  __HAL_PWR_VOLTAGESCALING_CONFIG(PWR_REGULATOR_VOLTAGE_SCALE1);

  /** Initializes the RCC Oscillators according to the specified parameters
  * in the RCC_OscInitTypeDef structure.
  */
  RCC_OscInitStruct.OscillatorType = RCC_OSCILLATORTYPE_HSI;
  RCC_OscInitStruct.HSIState = RCC_HSI_ON;
  RCC_OscInitStruct.HSICalibrationValue = RCC_HSICALIBRATION_DEFAULT;
  RCC_OscInitStruct.PLL.PLLState = RCC_PLL_ON;
  RCC_OscInitStruct.PLL.PLLSource = RCC_PLLSOURCE_HSI;
  RCC_OscInitStruct.PLL.PLLM = 16;
  RCC_OscInitStruct.PLL.PLLN = 336;
  RCC_OscInitStruct.PLL.PLLP = RCC_PLLP_DIV4;
  RCC_OscInitStruct.PLL.PLLQ = 4;
  if (HAL_RCC_OscConfig(&RCC_OscInitStruct) != HAL_OK)
  {
    Error_Handler();
  }

  /** Initializes the CPU, AHB and APB buses clocks
  */
  RCC_ClkInitStruct.ClockType = RCC_CLOCKTYPE_HCLK|RCC_CLOCKTYPE_SYSCLK
                              |RCC_CLOCKTYPE_PCLK1|RCC_CLOCKTYPE_PCLK2;
  RCC_ClkInitStruct.SYSCLKSource = RCC_SYSCLKSOURCE_PLLCLK;
  RCC_ClkInitStruct.AHBCLKDivider = RCC_SYSCLK_DIV1;
  RCC_ClkInitStruct.APB1CLKDivider = RCC_HCLK_DIV2;
  RCC_ClkInitStruct.APB2CLKDivider = RCC_HCLK_DIV1;

  if (HAL_RCC_ClockConfig(&RCC_ClkInitStruct, FLASH_LATENCY_2) != HAL_OK)
  {
    Error_Handler();
  }
}

/**
  * @brief ADC1 Initialization Function
  * @param None
  * @retval None
  */
static void MX_ADC1_Init(void)
{

  /* USER CODE BEGIN ADC1_Init 0 */

  /* USER CODE END ADC1_Init 0 */

  ADC_ChannelConfTypeDef sConfig = {0};

  /* USER CODE BEGIN ADC1_Init 1 */

  /* USER CODE END ADC1_Init 1 */

  /** Configure the global features of the ADC (Clock, Resolution, Data Alignment and number of conversion)
  */
  hadc1.Instance = ADC1;
  hadc1.Init.ClockPrescaler = ADC_CLOCK_SYNC_PCLK_DIV4;
  hadc1.Init.Resolution = ADC_RESOLUTION_12B;
  hadc1.Init.ScanConvMode = DISABLE;
  hadc1.Init.ContinuousConvMode = DISABLE;
  hadc1.Init.DiscontinuousConvMode = DISABLE;
  hadc1.Init.ExternalTrigConvEdge = ADC_EXTERNALTRIGCONVEDGE_NONE;
  hadc1.Init.ExternalTrigConv = ADC_SOFTWARE_START;
  hadc1.Init.DataAlign = ADC_DATAALIGN_RIGHT;
  hadc1.Init.NbrOfConversion = 1;
  hadc1.Init.DMAContinuousRequests = DISABLE;
  hadc1.Init.EOCSelection = ADC_EOC_SINGLE_CONV;
  if (HAL_ADC_Init(&hadc1) != HAL_OK)
  {
    Error_Handler();
  }

  /** Configure for the selected ADC regular channel its corresponding rank in the sequencer and its sample time.
  */
  sConfig.Channel = ADC_CHANNEL_0;
  sConfig.Rank = 1;
  sConfig.SamplingTime = ADC_SAMPLETIME_480CYCLES;
  if (HAL_ADC_ConfigChannel(&hadc1, &sConfig) != HAL_OK)
  {
    Error_Handler();
  }
  /* USER CODE BEGIN ADC1_Init 2 */

  /* USER CODE END ADC1_Init 2 */

}

/**
  * @brief SPI2 Initialization Function
  * @param None
  * @retval None
  */
static void MX_SPI2_Init(void)
{

  /* USER CODE BEGIN SPI2_Init 0 */

  /* USER CODE END SPI2_Init 0 */

  /* USER CODE BEGIN SPI2_Init 1 */

  /* USER CODE END SPI2_Init 1 */
  /* SPI2 parameter configuration*/
  hspi2.Instance = SPI2;
  hspi2.Init.Mode = SPI_MODE_MASTER;
  hspi2.Init.Direction = SPI_DIRECTION_2LINES;
  hspi2.Init.DataSize = SPI_DATASIZE_8BIT;
  hspi2.Init.CLKPolarity = SPI_POLARITY_LOW;
  hspi2.Init.CLKPhase = SPI_PHASE_1EDGE;
  hspi2.Init.NSS = SPI_NSS_SOFT;
  hspi2.Init.BaudRatePrescaler = SPI_BAUDRATEPRESCALER_4;
  hspi2.Init.FirstBit = SPI_FIRSTBIT_MSB;
  hspi2.Init.TIMode = SPI_TIMODE_DISABLE;
  hspi2.Init.CRCCalculation = SPI_CRCCALCULATION_DISABLE;
  hspi2.Init.CRCPolynomial = 10;
  if (HAL_SPI_Init(&hspi2) != HAL_OK)
  {
    Error_Handler();
  }
  /* USER CODE BEGIN SPI2_Init 2 */

  /* USER CODE END SPI2_Init 2 */

}

/**
  * @brief USART2 Initialization Function
  * @param None
  * @retval None
  */
static void MX_USART2_UART_Init(void)
{

  /* USER CODE BEGIN USART2_Init 0 */

  /* USER CODE END USART2_Init 0 */

  /* USER CODE BEGIN USART2_Init 1 */

  /* USER CODE END USART2_Init 1 */
  huart2.Instance = USART2;
  huart2.Init.BaudRate = 115200;
  huart2.Init.WordLength = UART_WORDLENGTH_8B;
  huart2.Init.StopBits = UART_STOPBITS_1;
  huart2.Init.Parity = UART_PARITY_NONE;
  huart2.Init.Mode = UART_MODE_TX_RX;
  huart2.Init.HwFlowCtl = UART_HWCONTROL_NONE;
  huart2.Init.OverSampling = UART_OVERSAMPLING_16;
  if (HAL_UART_Init(&huart2) != HAL_OK)
  {
    Error_Handler();
  }
  /* USER CODE BEGIN USART2_Init 2 */

  /* USER CODE END USART2_Init 2 */

}

/**
  * @brief USART6 Initialization Function
  * @param None
  * @retval None
  */
static void MX_USART6_UART_Init(void)
{

  /* USER CODE BEGIN USART6_Init 0 */

  /* USER CODE END USART6_Init 0 */

  /* USER CODE BEGIN USART6_Init 1 */

  /* USER CODE END USART6_Init 1 */
  huart6.Instance = USART6;
  huart6.Init.BaudRate = 38400;
  huart6.Init.WordLength = UART_WORDLENGTH_8B;
  huart6.Init.StopBits = UART_STOPBITS_1;
  huart6.Init.Parity = UART_PARITY_NONE;
  huart6.Init.Mode = UART_MODE_TX_RX;
  huart6.Init.HwFlowCtl = UART_HWCONTROL_NONE;
  huart6.Init.OverSampling = UART_OVERSAMPLING_16;
  if (HAL_UART_Init(&huart6) != HAL_OK)
  {
    Error_Handler();
  }
  /* USER CODE BEGIN USART6_Init 2 */

  /* USER CODE END USART6_Init 2 */

}

/**
  * @brief GPIO Initialization Function
  * @param None
  * @retval None
  */
static void MX_GPIO_Init(void)
{
  GPIO_InitTypeDef GPIO_InitStruct = {0};
  /* USER CODE BEGIN MX_GPIO_Init_1 */
  /* USER CODE END MX_GPIO_Init_1 */

  /* GPIO Ports Clock Enable */
  __HAL_RCC_GPIOC_CLK_ENABLE();
  __HAL_RCC_GPIOH_CLK_ENABLE();
  __HAL_RCC_GPIOA_CLK_ENABLE();
  __HAL_RCC_GPIOB_CLK_ENABLE();

  /*Configure GPIO pin Output Level */
  HAL_GPIO_WritePin(GPIOA, LD3_Pin|LD2_Pin|DHT11_Pin, GPIO_PIN_RESET);

  /*Configure GPIO pin Output Level */
  HAL_GPIO_WritePin(TFT_DC_GPIO_Port, TFT_DC_Pin, GPIO_PIN_RESET);

  /*Configure GPIO pin Output Level */
  HAL_GPIO_WritePin(GPIOB, TFT_RST_Pin|TFT_CS_Pin, GPIO_PIN_SET);

  /*Configure GPIO pin : B1_Pin */
  GPIO_InitStruct.Pin = B1_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_IT_FALLING;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  HAL_GPIO_Init(B1_GPIO_Port, &GPIO_InitStruct);

  /*Configure GPIO pins : LD3_Pin LD2_Pin DHT11_Pin */
  GPIO_InitStruct.Pin = LD3_Pin|LD2_Pin|DHT11_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_OUTPUT_PP;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;
  HAL_GPIO_Init(GPIOA, &GPIO_InitStruct);

  /*Configure GPIO pins : TFT_DC_Pin TFT_CS_Pin */
  GPIO_InitStruct.Pin = TFT_DC_Pin|TFT_CS_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_OUTPUT_PP;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_VERY_HIGH;
  HAL_GPIO_Init(GPIOB, &GPIO_InitStruct);

  /*Configure GPIO pin : TFT_RST_Pin */
  GPIO_InitStruct.Pin = TFT_RST_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_OUTPUT_PP;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;
  HAL_GPIO_Init(TFT_RST_GPIO_Port, &GPIO_InitStruct);

  /* USER CODE BEGIN MX_GPIO_Init_2 */
  /* USER CODE END MX_GPIO_Init_2 */
}

/* USER CODE BEGIN 4 */
void MX_GPIO_LED_ON(int pin)
{
	HAL_GPIO_WritePin(LD2_GPIO_Port, pin, GPIO_PIN_SET);
}
void MX_GPIO_LED_OFF(int pin)
{
	HAL_GPIO_WritePin(LD2_GPIO_Port, pin, GPIO_PIN_RESET);
}

// ---------------- CDS (ADC1 채널 0 = PA0) ----------------
// 밝기 0(어두움)~100(밝음) %
int CDS_Read(void)
{
	uint32_t sum = 0;
	for(int i = 0; i < 8; i++)
	{
		HAL_ADC_Start(&hadc1);
		if(HAL_ADC_PollForConversion(&hadc1, 5) != HAL_OK)
		{
			HAL_ADC_Stop(&hadc1);
			return -1;
		}
		sum += HAL_ADC_GetValue(&hadc1);
		HAL_ADC_Stop(&hadc1);
	}
	int pct = (sum / 8) * 100 / 4095;
	return CDS_INVERT ? 100 - pct : pct;
}

// DHT11, CDS 를 읽어 TFT 에 표시하고 서버로 보냄
void sensor_Event(void)
{
	DHT11_TypeDef d = DHT11_readData();
	int light = CDS_Read();
	if(!d.status)
	{
		printf("DHT11 read failed\r\n");
		screen_Sensor(0, 0, 0, light);
		return;
	}
	int t10 = d.temp_byte1 * 10 + d.temp_byte2 % 10;	// 온도 x10 (소수 printf 를 안 쓰려고)
	screen_Sensor(1, t10, d.rh_byte1, light);
	sensor_Send(t10, d.rh_byte1, light);
}

// ---------------- 서버 통신 (메시지 형식) ----------------
void gps_MarkOffline(void)
{
    if(!serverDataSeen) return;
    serverDataSeen = 0;
    set_Address(0, NULL, "User 1 (OFFLINE)");
    set_Address(1, NULL, "User 2 (OFFLINE)");
    printf("gps : updates unavailable; cached positions are offline\r\n");
}

void ESP_OnConnected(void)
{
#ifdef ARGOS_REVERSE_API
    rg_http_reset(&httpParser);
    httpPending = httpFailed = 0;
    lastRequest = HAL_GetTick() - pollAfter;
#else
	ESP_Send(SERVER_LOGIN, strlen(SERVER_LOGIN));
#endif
}

void sensor_Send(int t10, int humi, int light)
{
#ifdef ARGOS_REVERSE_API
    /* Sent with the next location poll; see reverse_Task(). */
    environment.t10 = t10; environment.humidity = humi; environment.light = light;
    environmentAt = HAL_GetTick(); environmentSeen = 1;
#else
	char buf[64];
	if(ESP_State() != ESP_ONLINE)
		return;
	int len = snprintf(buf, sizeof(buf), "[%s]DHT@%d.%d@%d@%d\n", SQL_ID, t10 / 10, t10 % 10, humi, light);
	if(ESP_Send(buf, len) == 0)
		printf("send : %s", buf);
#endif
}

// 서버 데이터는 조각으로 올 수 있어서 줄('\n') 단위로 모음
void ESP_OnData(const char *data, int len)
{
#ifdef ARGOS_REVERSE_API
    if(!httpPending || len <= 0) return;
    int result = rg_http_feed(&httpParser, (const uint8_t *)data, (size_t)len, &reverseResponse);
    if(result == RG_READY)
    {
        httpPending = 0;
        reverse_Received();
    }
    else if(result == RG_RETRY)
    {
        httpPending = 0;
        lastRequest = HAL_GetTick();
        pollAfter = 2000;
        printf("reverse : server busy; retry in 2 seconds\r\n");
    }
    else if(result == RG_ERROR)
    {
        httpPending = 0;
        httpFailed = 1;
        printf("reverse : invalid HTTP/protobuf response\r\n");
    }
#else
	for(int i = 0; i < len; i++)
	{
		if(data[i] == '\n' || data[i] == '\r')
		{
			if(srvLen)
			{
				srvLine[srvLen] = 0;
				server_Line(srvLine);
			}
			srvLen = 0;
		}
		else if(srvLen < (int)sizeof(srvLine) - 1)
			srvLine[srvLen++] = data[i];
	}
#endif
}

#ifdef ARGOS_REVERSE_API
static void coordinate_Text(char *output, size_t capacity, double value)
{
    int32_t scaled = (int32_t)(value * 1000); /* Truncate toward zero for display. */
    long magnitude = scaled < 0 ? -(long)scaled : (long)scaled;
    snprintf(output, capacity, "%s%ld.%03ld", value < 0 ? "-" : "", magnitude/1000, magnitude%1000);
}

void reverse_Received(void)
{
    static const char *states[] = {"NO DATA", "NO FIX", "LIVE", "STALE"};
    static const char *addressErrors[] = {"주소 조회 대기", "", "주소 결과 없음",
        "NAVER 키 설정 필요", "NAVER 인증 오류", "주소 요청 한도 초과", "주소 조회 일시 오류"};
    lastServerData = HAL_GetTick();
    serverDataSeen = 1;
    pollAfter = reverseResponse.poll_after_ms;
    for(unsigned i=0; i<reverseResponse.locations_count; ++i)
    {
        const argos_reverse_Location *loc = &reverseResponse.locations[i];
        int who = (int)loc->user_id-1;
        char title[32];
        snprintf(title,sizeof(title),"User %d (%s)",who+1,states[loc->state]);
        const char *display = loc->has_fix && loc->address.status != argos_reverse_AddressStatus_OK
            ? addressErrors[loc->address.status] : loc->display_text;
        set_Address(who,display,title);
        liveUser[who] = loc->state == argos_reverse_GpsState_LIVE;
        receivedAge[who] = loc->has_age_seconds ? loc->age_seconds : -1;
        if(loc->has_fix)
        {
            char latitude[20], longitude[20], speed[24] = "속도 정보 없음";
            coordinate_Text(latitude,sizeof(latitude),loc->point.latitude_deg);
            coordinate_Text(longitude,sizeof(longitude),loc->point.longitude_deg);
            if(loc->point.has_speed_kmh && isfinite(loc->point.speed_kmh) &&
               loc->point.speed_kmh >= 0 && loc->point.speed_kmh < 10000)
            {
                unsigned v = (unsigned)(loc->point.speed_kmh*10+0.5);
                snprintf(speed,sizeof(speed),"속도 %u.%u km/h",v/10,v%10);
            }
            snprintf(gpsText[who],sizeof(gpsText[who]),"위도%s 경도%s\n%s",latitude,longitude,speed);
        }
        else snprintf(gpsText[who],sizeof(gpsText[who]),"%s",
                      loc->state == argos_reverse_GpsState_NO_DATA ? "GPS 데이터 없음" : "GPS 위치 미확인");
        /* Verify decoding without recording Naver's returned address text. */
        printf("reverse : user=%u state=%u address=%u kind=%u gps=%u text_bytes=%u\r\n",
            (unsigned)loc->user_id,(unsigned)loc->state,(unsigned)loc->address.status,
            (unsigned)loc->address.selected_kind,(unsigned)loc->has_fix,(unsigned)strlen(loc->display_text));
    }
}

void reverse_Task(void)
{
    uint32_t now = HAL_GetTick();
    if(now-viewChanged >= 5000)
    {
        viewChanged=now; showGps=!showGps; addrNew |= 3;
    }
    for(int i=0; i<2; ++i)
    {
        if(serverDataSeen && liveUser[i] && receivedAge[i]+(now-lastServerData)/1000.0 >= 10)
        {
            char title[32];
            liveUser[i]=0;
            snprintf(title,sizeof(title),"User %d (STALE)",i+1);
            set_Address(i,NULL,title);
        }
    }
    if(ESP_State()!=ESP_ONLINE) { httpPending=0; return; }
    if(httpFailed || (httpPending && now-requestStarted >= 15000))
    {
        httpPending=httpFailed=0;
        gps_MarkOffline();
        ESP_Close();
        return;
    }
    if(!httpPending && now-lastRequest >= pollAfter)
    {
        char request[512];
        /* A reading older than 30 seconds (DHT11 failing) is not reported as current. */
        int length = rg_http_request(request,sizeof(request),SERVER_IP,SERVER_PORT,REVERSE_API_TOKEN,
            environmentSeen && now-environmentAt < 30000 ? &environment : NULL);
        rg_http_reset(&httpParser);
        requestStarted=lastRequest=now; httpPending=1;
        if(length<0 || ESP_Send(request,length)!=0)
        {
            httpPending=0; httpFailed=1;
        }
    }
}
#endif

// [보낸ID]명령@값 한 줄 처리 (ESP 수신 처리 중에 불리므로 여기서 서버로 보내지 말 것)
void server_Line(char *line)
{
	printf("recv : %s\r\n", line);
	char *p = strchr(line, ']');
	if(line[0] != '[' || p == NULL)
		return;
	p++;
    if(!strncmp(p, "ADDR@", 5) || !strncmp(p, "NAME@", 5))
    {
        lastServerData = HAL_GetTick();
        serverDataSeen = 1;
    }
	if(!strncmp(p, "ADDR@", 5) && (p[5] == '1' || p[5] == '2') && p[6] == '@')	// ADDR@번호@주소
		set_Address(p[5] - '1', p + 7, NULL);
	else if(!strncmp(p, "NAME@", 5) && (p[5] == '1' || p[5] == '2') && p[6] == '@')	// NAME@번호@이름
		set_Address(p[5] - '1', NULL, p + 7);
	else if(!strcmp(p, "LED@ON"))
		MX_GPIO_LED_ON(LD2_Pin);
	else if(!strcmp(p, "LED@OFF"))
		MX_GPIO_LED_OFF(LD2_Pin);
	else if(strstr(p, "Already log"))
		printf("esp : duplicate device session\r\n");
}

// PC 시리얼 시험 명령
void debug_Command(char *cmd)
{
	if(!strncmp(cmd, "addr", 4) && (cmd[4] == '1' || cmd[4] == '2') && cmd[5] == ' ')	// addr1 <주소>
		set_Address(cmd[4] - '1', cmd + 6, NULL);
	else if(!strncmp(cmd, "name", 4) && (cmd[4] == '1' || cmd[4] == '2') && cmd[5] == ' ')	// name1 <이름>
		set_Address(cmd[4] - '1', NULL, cmd + 6);
	else if(!strncmp(cmd, "send ", 5))
	{
#ifdef ARGOS_REVERSE_API
        printf("HTTP mode: automatic latest-location requests enabled\r\n");
#else
		char buf[220];
		int len = snprintf(buf, sizeof(buf), "%s\n", cmd + 5);
		printf("send %s\r\n", ESP_Send(buf, len) == 0 ? "ok" : "failed (not online)");
#endif
	}
	else if(!strcmp(cmd, "status"))
	{
		static const char *names[] = {"no module", "no wifi", "no server", "online"};
		printf("esp : %s, ip %s, server %s:%d, rx %lu bytes\r\n", names[ESP_State()], ESP_IP(), SERVER_IP, SERVER_PORT,
			(unsigned long)ESP_RxCount());
	}
	else if(!strncmp(cmd, "at", 2))		// ESP-01 에 AT 명령을 그대로 보내고 응답 출력 (예: at AT+GMR)
	{
		ESP_Raw(cmd[2] == ' ' ? cmd + 3 : "AT", 1500);
	}
	else if(!strcmp(cmd, "baud"))		// 여러 통신 속도로 AT 를 보내 ESP-01 이 응답하는 속도 찾기
	{
		static const uint32_t bauds[] = {115200, 9600, 57600, 74880, 38400, 19200};
		for(unsigned i = 0; i < sizeof(bauds) / sizeof(bauds[0]); i++)
		{
			huart6.Init.BaudRate = bauds[i];
			HAL_UART_Init(&huart6);
			HAL_UART_Receive_IT(&huart6, &espchar, 1);
			printf("%6lu : ", (unsigned long)bauds[i]);
			ESP_Raw("AT", 500);
		}
		huart6.Init.BaudRate = 38400;		// ESP-01 설정 속도로 되돌림
		HAL_UART_Init(&huart6);
		HAL_UART_Receive_IT(&huart6, &espchar, 1);
	}
	else if(!strcmp(cmd, "tft"))		// TFT 색 시험 (빨강/초록/파랑 -> 다시 화면)
	{
		TFT_Fill(TFT_RED);
		HAL_Delay(700);
		TFT_Fill(TFT_GREEN);
		HAL_Delay(700);
		TFT_Fill(TFT_BLUE);
		HAL_Delay(700);
		screen_Init();
		screen_Status(ESP_State());
	}
	else if(cmd[0])
		printf("recv2 : %s\r\n", cmd);
}

// 주소/이름을 바꾸고 그 칸을 다시 그리도록 표시 (NULL 이면 그대로)
void set_Address(int who, const char *addr, const char *name)
{
	if(addr)
	{
		strncpy(addrText[who], addr, sizeof(addrText[who]) - 1);
		addrText[who][sizeof(addrText[who]) - 1] = 0;
	}
	if(name)
	{
		strncpy(addrName[who], name, sizeof(addrName[who]) - 1);
		addrName[who][sizeof(addrName[who]) - 1] = 0;
	}
	addrNew |= 1 << who;
}

// ---------------- TFT 화면 (가로 320x240) ----------------
//  0~34    : 제목 "현재 위치" + WiFi/서버 상태
//  36~120  : 1번 위치 (제목 + 주소 2줄)
//  121~205 : 2번 위치 (제목 + 주소 2줄)
//  212~236 : 온도 습도 밝기 한 줄
#define SCR_BG     TFT_BLACK
#define HALF_Y     36		// 1번 칸 시작
#define HALF_H     85		// 칸 높이
#define ADDR_LINE  28		// 주소 줄 간격
#define ADDR_LINES 2
#define SENS_Y     212
static const uint16_t whoColor[2] = {TFT_RGB(90, 200, 255), TFT_RGB(255, 140, 200)};

void screen_Init(void)
{
	TFT_Fill(SCR_BG);
	TFT_FillRect(0, 0, TFT_W, 34, TFT_NAVY);
	TFT_DrawText(8, 5, "현재 위치", TFT_WHITE, TFT_NAVY, 1);
	TFT_FillRect(8, HALF_Y + HALF_H - 1, TFT_W - 16, 1, TFT_DGRAY);		// 두 칸 사이
	TFT_FillRect(0, SENS_Y - 6, TFT_W, 1, TFT_DGRAY);					// 센서 줄 위
	screen_Address(0);
	screen_Address(1);
}

void screen_Status(esp_state_t st)
{
	static const char *text[] = {"모듈 없음", "WiFi 없음", "서버 대기", "서버 연결"};
	static const uint16_t color[] = {TFT_RED, TFT_RED, TFT_YELLOW, TFT_GREEN};
	int w = TFT_TextWidth(text[st], 1);
	TFT_FillRect(150, 0, TFT_W - 150, 34, TFT_NAVY);
	TFT_FillRect(TFT_W - 8 - w - 16, 13, 8, 8, color[st]);	// 상태 점
	TFT_DrawText(TFT_W - 8 - w, 5, text[st], color[st], TFT_NAVY, 1);
}

// who 번 칸 (0 = 위, 1 = 아래) : 색 네모 + 이름, 그 아래 주소 2줄
void screen_Address(int who)
{
	int y = HALF_Y + who * HALF_H;
	TFT_FillRect(0, y, TFT_W, HALF_H - 2, SCR_BG);
	TFT_FillRect(10, y + 8, 10, 10, whoColor[who]);
	TFT_DrawText(28, y + 1, addrName[who], whoColor[who], SCR_BG, 1);
    const char *text = addrText[who];
#ifdef ARGOS_REVERSE_API
    if(showGps && gpsText[who][0]) text=gpsText[who];
#endif
	if(text[0])
		TFT_DrawTextWrap(10, y + 28, TFT_W - 20, ADDR_LINE, ADDR_LINES, text, TFT_WHITE, SCR_BG);
	else
		TFT_DrawText(10, y + 28, "주소 수신 대기", TFT_GRAY, SCR_BG, 1);
}

// 온도 습도 밝기를 한 줄 가운데에 (예: T 25.3°C  H 61%  L 75%  /  T=Temperature, H=Humidity, L=Light)
void screen_Sensor(int ok, int t10, int humi, int light)
{
	char s1[24], s2[24], s3[24];
	if(ok)
	{
		snprintf(s1, sizeof(s1), "T %d.%d°C", t10 / 10, t10 % 10);
		snprintf(s2, sizeof(s2), "  H %d%%", humi);
	}
	else
	{
		snprintf(s1, sizeof(s1), "DHT11 오류");
		s2[0] = 0;
	}
	snprintf(s3, sizeof(s3), "  L %d%%", light);
	int w = TFT_TextWidth(s1, 1) + TFT_TextWidth(s2, 1) + TFT_TextWidth(s3, 1);
	int x = (TFT_W - w) / 2;
	if(x < 0)
		x = 0;
	TFT_FillRect(0, SENS_Y, x, 24, SCR_BG);
	x += TFT_DrawText(x, SENS_Y, s1, ok ? TFT_ORANGE : TFT_RED, SCR_BG, 1);
	x += TFT_DrawText(x, SENS_Y, s2, TFT_RGB(90, 200, 255), SCR_BG, 1);
	x += TFT_DrawText(x, SENS_Y, s3, TFT_YELLOW, SCR_BG, 1);
	TFT_FillRect(x, SENS_Y, TFT_W - x, 24, SCR_BG);
}

/**
  * @brief  Retargets the C library printf function to the USART.
  * @param  None
  * @retval None
  */
PUTCHAR_PROTOTYPE
{
  HAL_UART_Transmit(&huart2, (uint8_t *)&ch, 1, 0xFFFF);

  return ch;
}
void HAL_UART_RxCpltCallback(UART_HandleTypeDef *huart)
{
    if(huart->Instance == USART2)
    {
    	static int i=0;
    	char *buf = rx2Data[rx2Head];
    	if((rx2char == '\r')||(rx2char == '\n'))
    	{
    		uint8_t next = (rx2Head + 1) % RX2_LINES;
    		if(i > 0 && next != rx2Tail)	// 빈 줄은 무시, 대기열이 가득 차면 버림
    		{
    			buf[i] = '\0';
    			rx2Head = next;
    		}
    		i = 0;
    	}
    	else if(i < sizeof(rx2Data[0]) - 1)
    	{
    		buf[i++] = rx2char;
    	}
    	HAL_UART_Receive_IT(&huart2, &rx2char,1);
    }
    if(huart->Instance == USART6)
    {
    	ESP_RxByte(espchar);
    	HAL_UART_Receive_IT(&huart6, &espchar,1);
    }
}
// 오버런 등 수신 오류가 나면 HAL 이 수신을 멈추므로 다시 시작
void HAL_UART_ErrorCallback(UART_HandleTypeDef *huart)
{
	if(huart->Instance == USART2)
		HAL_UART_Receive_IT(&huart2, &rx2char,1);
	else if(huart->Instance == USART6)
		HAL_UART_Receive_IT(&huart6, &espchar,1);
}
/* USER CODE END 4 */

/**
  * @brief  This function is executed in case of error occurrence.
  * @retval None
  */
void Error_Handler(void)
{
  /* USER CODE BEGIN Error_Handler_Debug */
  /* User can add his own implementation to report the HAL error return state */
  __disable_irq();
  while (1)
  {
  }
  /* USER CODE END Error_Handler_Debug */
}
#ifdef USE_FULL_ASSERT
/**
  * @brief  Reports the name of the source file and the source line number
  *         where the assert_param error has occurred.
  * @param  file: pointer to the source file name
  * @param  line: assert_param error line source number
  * @retval None
  */
void assert_failed(uint8_t *file, uint32_t line)
{
  /* USER CODE BEGIN 6 */
  /* User can add his own implementation to report the file name and line number,
     ex: printf("Wrong parameters value: file %s on line %d\r\n", file, line) */
  /* USER CODE END 6 */
}
#endif /* USE_FULL_ASSERT */
