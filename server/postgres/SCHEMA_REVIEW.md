# 현재 PostgreSQL 저장소

**한국어** · [English](SCHEMA_REVIEW.en.md)

라이브 데이터베이스는 `argos`이다. 애플리케이션 저장소는 `app` 안의 물리 테이블 다섯 개다:
users, sessions, gps_points, telemetry, environment. 뷰는 두 개로, `rides`
(각 주행의 GPS 포인트)와 `ride_paths`(각 주행의 거리와 경로 선, PostGIS)이다. GPS는 추가 전용이다. 사용자 식별은 주행과
독립적이며, 일시정지 중이거나 세션 밖의 샘플도 계속 조회할 수 있다.

주행은 Mac 세션 API를 통해 네이티브 iOS 앱만 제어한다. 세션 ID는
PostgreSQL에서 생성된다. 스키마에는 일시정지 구간과 리비전이 포함되어 있어
늦게 도착한 데이터와 명령 재시도를 올바르게 처리한다.

PostgreSQL, PostGIS, TimescaleDB의 카탈로그/확장 스키마는 시스템이 관리하도록 둔다.
spatial_ref_sys와 timescaledb_experimental도 마찬가지다. 스키마 이름만 보고
사용되지 않는 데이터라고 추측하지 않는다. 새 데이터베이스 설치에는 sql/schema.sql을 쓴다.

[현재 계약](README.md)과 [검증](../../docs/records/postgres/ios-sessions-verification.md)을 참고한다.
