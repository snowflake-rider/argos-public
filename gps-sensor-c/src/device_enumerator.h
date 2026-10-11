/**
 * @file device_enumerator.h
 * @brief 디렉터리 아래의 항목을 재귀적으로 출력하는 진단 함수를 제공한다.
 *
 * GPS 장치를 여는 함수는 아니다. 예를 들어 /dev 아래의 경로를 출력해서
 * 어떤 장치 이름이 있는지 살펴보는 데 사용한다.
 */
#pragma once

/**
 * @brief 시작 디렉터리 아래의 항목을 표준 출력에 한 줄씩 쓴다.
 * @param[in] starting_dir 탐색할 디렉터리 경로. NULL이나 빈 문자열은 허용하지 않는다.
 * @retval EXIT_SUCCESS 탐색을 마쳤다.
 * @retval EXIT_FAILURE 인자, 메모리 할당 또는 디렉터리 처리에 문제가 있었다.
 * @note 심볼릭 링크는 따라가지 않는다. 일부 항목에서 실패해도 가능한 나머지 탐색은 계속한다.
 */
int list_devices(const char *starting_dir);
