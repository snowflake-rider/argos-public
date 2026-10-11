/*
 * dht.c
 *
 *  Created on: Nov 20, 2024
 *      Author: IoT Main
 */

#include "DHT.h"
uint32_t DWT_Delay_Init(void)
{
  /* Disable TRC */
  CoreDebug->DEMCR &= ~CoreDebug_DEMCR_TRCENA_Msk; // ~0x01000000;
  /* Enable TRC */
  CoreDebug->DEMCR |=  CoreDebug_DEMCR_TRCENA_Msk; // 0x01000000;

  /* Disable clock cycle counter */
  DWT->CTRL &= ~DWT_CTRL_CYCCNTENA_Msk; //~0x00000001;
  /* Enable  clock cycle counter */
  DWT->CTRL |=  DWT_CTRL_CYCCNTENA_Msk; //0x00000001;

  /* Reset the clock cycle counter value */
  DWT->CYCCNT = 0;

     /* 3 NO OPERATION instructions */
  __ASM volatile ("NOP");
  __ASM volatile ("NOP");
  __ASM volatile ("NOP");

  /* Check if clock cycle counter has started */
  if(DWT->CYCCNT)
  {
 	return 0; /*clock cycle counter started*/
  }
  else
  {
  	return 1; /*clock cycle counter not started*/
  }

}

void DWT_Delay_us(volatile uint32_t microseconds)
{
  uint32_t clk_cycle_start = DWT->CYCCNT;

  /* Go to number of cycles for system */
  microseconds *= (HAL_RCC_GetHCLKFreq() / 1000000);

  /* Delay till end */
  while ((DWT->CYCCNT - clk_cycle_start) < microseconds);
}

void Set_Pin_Output (GPIO_TypeDef *GPIOx, uint16_t GPIO_Pin)
{
	GPIO_InitTypeDef GPIO_InitStruct = {0};
	GPIO_InitStruct.Pin = GPIO_Pin;
	GPIO_InitStruct.Mode = GPIO_MODE_OUTPUT_PP;
	GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;
	HAL_GPIO_Init(GPIOx, &GPIO_InitStruct);
}

void Set_Pin_Input (GPIO_TypeDef *GPIOx, uint16_t GPIO_Pin)
{
	GPIO_InitTypeDef GPIO_InitStruct = {0};
	GPIO_InitStruct.Pin = GPIO_Pin;
	GPIO_InitStruct.Mode = GPIO_MODE_INPUT;
	//GPIO_InitStruct.Pull = GPIO_PULLUP;
	HAL_GPIO_Init(GPIOx, &GPIO_InitStruct);
}

/*********************************** DHT11 FUNCTIONS ********************************************/

void DHT11_Init(void)
{
	DWT_Delay_Init();
	Set_Pin_Output (DHT11_PORT, DHT11_PIN);  // set the pin as output
	HAL_GPIO_WritePin (DHT11_PORT, DHT11_PIN, 1);   // pull the pin high
	HAL_Delay(1000);
}

void DHT11_Start (void)
{
	Set_Pin_Output (DHT11_PORT, DHT11_PIN);  // set the pin as output
	HAL_GPIO_WritePin (DHT11_PORT, DHT11_PIN, 1);   // pull the pin high
	HAL_GPIO_WritePin (DHT11_PORT, DHT11_PIN, 0);   // pull the pin low
	DWT_Delay_us(18000);
	//delay_us (18000);   // wait for 18ms
	HAL_GPIO_WritePin (DHT11_PORT, DHT11_PIN, 1);   // pull the pin high
	DWT_Delay_us(20);
	//delay_us (20);   // wait for 20us
	Set_Pin_Input(DHT11_PORT, DHT11_PIN);    // set as input
}

void DHT11_Stop (void)
{
	Set_Pin_Output (DHT11_PORT, DHT11_PIN);  // set the pin as output
	HAL_GPIO_WritePin (DHT11_PORT, DHT11_PIN, 1);   // pull the pin high
}

// 핀이 level 이 될 때까지 기다림. us 안에 안 바뀌면 0 (센서가 빠져 있어도 멈추지 않도록)
static uint8_t DHT11_Wait(GPIO_PinState level, uint32_t us)
{
	uint32_t start = DWT->CYCCNT;
	uint32_t cycles = us * (HAL_RCC_GetHCLKFreq() / 1000000);
	while (HAL_GPIO_ReadPin (DHT11_PORT, DHT11_PIN) != level)
	{
		if (DWT->CYCCNT - start > cycles) return 0;
	}
	return 1;
}

// 응답 신호 (LOW 80us -> HIGH 80us) 를 확인. 1 = 정상, 0 = 응답 없음
uint8_t DHT11_Check_Response (void)
{
	if (!DHT11_Wait(GPIO_PIN_RESET, 100)) return 0;
	if (!DHT11_Wait(GPIO_PIN_SET, 100)) return 0;
	if (!DHT11_Wait(GPIO_PIN_RESET, 100)) return 0;
	return 1;
}

// 1바이트 읽기. 시간 초과면 *ok = 0
uint8_t DHT11_Read (uint8_t *ok)
{
	uint8_t i = 0, j;
	for (j=0;j<8;j++)
	{
		if (!DHT11_Wait(GPIO_PIN_SET, 100)) { *ok = 0; return 0; }   // wait for the pin to go high
		DWT_Delay_us(40);
		if (HAL_GPIO_ReadPin (DHT11_PORT, DHT11_PIN))  // 40us 뒤에도 HIGH 면 1
			i |= (1<<(7-j));
		if (!DHT11_Wait(GPIO_PIN_RESET, 100)) { *ok = 0; return 0; }  // wait for the pin to go low
	}
	return i;
}

// status : 1 = 정상(체크섬 일치), 0 = 응답 없음/시간 초과/체크섬 오류
DHT11_TypeDef DHT11_readData()
{
	DHT11_TypeDef dht11 = {0};
	uint8_t ok = 1;
	DHT11_Start();
	if (!DHT11_Check_Response())
	{
		DHT11_Stop();
		return dht11;
	}
	dht11.rh_byte1 = DHT11_Read (&ok);
	dht11.rh_byte2 = DHT11_Read (&ok);
	dht11.temp_byte1 = DHT11_Read (&ok);
	dht11.temp_byte2 = DHT11_Read (&ok);
	dht11.checksum = DHT11_Read(&ok);
	DHT11_Stop();
	dht11.status = ok && (uint8_t)(dht11.rh_byte1 + dht11.rh_byte2 + dht11.temp_byte1 + dht11.temp_byte2) == dht11.checksum;
	return dht11;
}


