# 기록 (읽기 전용 이력)

**한국어** · [English](README.en.md)

무엇을 했고 무엇을 확인했는지에 대한 증거다. 배포 로그, 검증 결과, 스크린샷,
스키마 스냅샷, 그리고 당시 실행한 스크립트가 들어 있다.

- **여기 있는 것은 아무것도 실행하지 않는다.** 스크립트가 겨냥한 시스템은 그 뒤로
  바뀌었다(Pi SQLite 기록기, 분리된 LoRa/레이더 서비스, 예전 스키마). 읽기만 하고
  실행하지 않는다.
- 실행 중인 시스템은 이 폴더에서 아무것도 읽지 않는다.
- 새 항목의 이름은 `<topic>-YYYYMMDD`로 짓는다. 예전 항목은 고치지 않는다.
- 복구 아카이브는 여기 두지 않는다. [../backups/](../../server/backups/README.md)에 있다.

| 폴더 | 내용 |
| --- | --- |
| `deployments/` | 2026-10-11의 Pi 배포 기록(그 폴더의 README 참고). 현재 pi2305 기록은 [../deployments/](../../server/deployments/README.md)에 그대로 둔다 |
| `history/` | 2026-10-11의 작업 공간 수준 노트: 점검, 단순화 검토, Pi 실시간 검증, STM32 기록 |
| `validation/` | 2026-10-11의 파이프라인 및 현장 검증 실행 |
| `lora/` | 2026-10-11의 LoRa 점검. 예전의 별도 `argos-lora.service`로 수행했다 |
| `beszel/` | Beszel 등록 점검과 일회성 Alloy 폐기 스크립트 |
| `grafana-cloud/` | 2026-10-12의 대시보드 스크린샷 |
| `argosctl/`, `argos-sensor-sim/` | 첫 버전 검증 노트 |
| `postgres-schema-20261011/` | 2026-10-12 단순화 이전의 스키마 내보내기 |
| `postgres/`, `ingest/`, `nats/`, `api/` | 각 구성요소가 채운다: 폐기된 마이그레이션, 검증 보고서, 재생 도구 |
