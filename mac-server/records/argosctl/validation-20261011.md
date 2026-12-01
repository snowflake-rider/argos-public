# argosctl v0.1 검증 — 2026-10-11 (KST)

**한국어** · [English](validation-20261011.en.md)

- 네이티브 픽스처 스위트가 macOS ARM64와 pi0805 Linux ARM64에서
  `-Wall -Wextra -Werror`로 컴파일되어 통과했다.
- AddressSanitizer와 UndefinedBehaviorSanitizer가 macOS에서 네이티브 픽스처
  스위트를 통과했다. 기존에 벤더링된 cJSON 오브젝트는 이 sanitizer 실행을 위해
  macOS `sprintf` 사용 중단 경고를 끈 채 따로 컴파일했다. 새 CLI 코드에서는
  경고가 계속 오류로 처리되었다.
- 호스트 테스트 12개가 모두 통과했다. 연결 전 명령 검증, 셸 인용, Tailscale 전용
  선택, 응답 검증, 바이트/시간 한도, 부분 실패, 네이티브/호스트 스키마 일치를 포함한다.
- 센서 패키지 포함/제외 테스트가 CLI 소스, 스키마, 문서, 네이티브 테스트를 포함한
  상태로 통과했다. 호스트 런처와 Python 테스트는 Pi 패키지 밖에 남는다.
- 설치된 Mac 명령으로 pi0805에 대해 실시간 `schema`, `status`, `doctor`,
  `sensors list`, 세 가지 `sensors latest` 변형 모두, 범위가 제한된 `logs`가
  성공했다. 스테이징 스모크 점검 동안 원격 요청은 약 0.3–0.5초 안에 끝났다. 이는
  성능 보장이 아니다.
- 실시간 관측은 새로운 no-fix GPS, 오래된 UWB, 새로운 레이더, 의도적으로 비활성인
  LoRa를 구분했다. 서비스를 재시작하지 않았고, 시리얼 포트를 열지 않았으며,
  기록기/outbox 데이터를 초기화하지 않았다. 이 관측은 야외 GPS fix, 현재의 UWB
  거리 측정, LoRa 전달, 하류 PostgreSQL 커밋을 검증하지 않는다.
- 실시간 저널 검증에서 `--user`가 pi0805의 공유 저널을 가린다는 것을 발견했다.
  수집기는 이제 `--user-unit`을 쓰며, 회귀 점검이 그 파일 소스 제한이 다시
  들어오는 것을 막는다. 그 뒤 범위가 제한된 실시간 레이더 쿼리는 유효한
  타임스탬프와 메시지를 가진 레코드 세 개를 돌려주었다. 로깅 설정은 바뀌지 않았다.

설치된 Mac 명령: `~/.local/bin/argosctl`은 작업 공간의 런처를 가리킨다.
설치된 Pi 명령: `~/argos-pi/cli/build/argosctl`. 비공개 탐색 보조 프로그램
`~/argos-pi/cli/build/find-modules`와 `~/.local/bin/argosctl` 심볼릭 링크가
함께 있다. 새 CLI 디렉터리와 CLI 에이전트 지침만 설치했다. 기존 센서 실행 파일과
서비스 설정은 보존했다.
