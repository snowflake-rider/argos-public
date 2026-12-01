# Argos 데이터베이스 뷰어

**한국어** · [English](README.en.md)

Mac에 설치된 **Beekeeper Studio** 앱을 쓴다. TablePlus는 사용자의 요청으로 2026-10-11에
제거했다.

저장된 연결: **Argos PostgreSQL**

| 설정 | 값 |
|---|---|
| 유형 | PostgreSQL |
| 호스트 / 포트 | 127.0.0.1 / 5432 |
| 데이터베이스 | argos |
| 사용자 | argos_viewer |
| 스키마 | app |

비밀번호는 사용자의 요청으로 작업 공간 AGENTS.md와 `~/.config/argos/db-viewer/login.json`(모드
0600)에 기록되어 있다. Beekeeper는 연결 정보를 저장하지만 비밀번호는 남기지 않는다. 연결할 때
입력한다. 이 역할은 SELECT 권한, 기본 읽기 전용 트랜잭션, 30초 문 실행 제한 시간을 가진다.
애플리케이션 테이블을 수정할 수 없다.

GPS 측정값은 **app**을 펼치고 **gps_points**를 연다. 물리 테이블 다섯 개와 파생 뷰 하나
(`rides`)는 모두 app에 속한다. 수많은 PostgreSQL/PostGIS/Timescale 함수를 피하려면 엔티티
필터에서 Routines를 숨긴다.

**telemetry**는 비어 있고 아무것도 쓰지 않는다. 그 UWB, 레이더, LoRa 행은 Pi가 Mac으로 보내기를
멈춘 2026-10-12에 제거되었고, 영상 클립 소비자도 같은 날 웹캠 녹화기와 함께 사라졌다. `events`는
퇴역했다.

최근 도착한 데이터는 다음을 실행한다.

```sql
SELECT point_id, received_at, point_time, session_id, is_raw, lat, lon,
       ground_speed_kmh, satellites_used, fix_quality
FROM app.gps_points
ORDER BY received_at DESC, point_id DESC
LIMIT 100;
```

Beekeeper 6.1.6에는 수동 새로 고침(Cmd+R 또는 새로 고침 버튼)이 있다. 설치된 앱에는 주기적 자동
새로 고침 설정이 없었다.

`python3 setup.py`가 읽기 전용 뷰어 계정을 준비한다. `argos-postgres-postgres-1`이 필요하다.
퇴역한 시범 데이터베이스와 옛 수집 스키마는 다시 만들지 않는다.
