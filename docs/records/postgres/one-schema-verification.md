# 단일 스키마 마이그레이션 검증 — 2026-10-11

**한국어** · [English](one-schema-verification.en.md)

운영 `argos`, 약 23:18 KST. 실제 마이그레이션은 트랜잭션 하나로 커밋되었다.
consumer/API 전체 전환에는 11.2초가 걸렸다.

| app에 유지된 테이블 | 전환 시점 행 수 |
|---|---:|
| users | 2 |
| sessions | 40 |
| gps_batches | 52,363 |
| gps_points | 52,363 |
| telemetry | 0 |
| matched_events | 2,114 |
| matched_points | 1,022 |
| events | 1,560 |
| rides | 5 |

각 테이블은 잠금 상태에서 원래 OID, 개수, 두 가지 행 내용 다이제스트를 모두 유지했다.
Timescale 하이퍼테이블 두 개가 그대로 있으며, GPS 청크는 네 개다. 확장 네 개 모두
설치된 채로 남아 있다. 소스 값은 다시 쓰지 않았다.

- 운영 변경 전에 전체 백업 복원, forward/down/forward 리허설, 새 스키마
  초기화가 통과했다.
- ingestion/API/matched 테스트 84개가 통과했다. 외부 브로커/Pi 테스트 네 개는 건너뛰었다.
- 실제 통합 데이터베이스에서 읽기 권한, GPS 범위/관계, 타임스탬프/결측값 픽스처
  12개가 통과했다.
- 두 Pi GPS consumer 모두 따라잡았다: pending=0, ack_pending=0. 새 PostgreSQL
  수신 경과 시간은 0.40초(pi0805)와 0.23초(pi2304)였다.
- 기존 이벤트 중복 재생은 바이트 단위로 같은 저장 행을 유지했다.
- API health/users/sessions/latest 엔드포인트와 원격 Tailscale Funnel health가
  HTTP 200을 돌려주었다. 새 컨테이너 소스는 수정된 호스트 소스와 일치한다.
- 로컬 Grafana SQL 패널 다섯 개가 데이터 프레임과 함께 HTTP 200을 돌려주었다.
  업데이트된 쿼리를 저장한 뒤 Grafana Cloud에 두 Pi 모두 FLOWING으로 눈에 띄게 표시되었다.
- TablePlus를 새로 고쳐 app의 테이블 아홉 개와 파생 뷰 두 개를 보았다.
- 범위를 제한한 배포 후 consumer/API 로그에 오류 줄은 나타나지 않았다.
- 이 리허설/테스트를 위해 만든 데이터베이스 세 개만 제거했다.
  실제 데이터베이스 목록은 argos, postgres, template0, template1이다.

이 수신 점검은 현재 유효한 위성 fix를 주장하지 않는다. GPS no-fix 판독값은 좌표나
시각을 대신 채우지 않고 계속 보관된다. 비공개 상세 로그, 전체 백업 두 개, 롤백
이미지 태그, 대시보드 백업은 [README.md](../../../server/postgres/README.md)에 문서화된 복구
폴더에 있다.
