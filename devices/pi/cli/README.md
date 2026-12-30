# argosctl v0.1

**한국어** · [English](README.en.md)

AI 에이전트와 사람을 위한 읽기 전용 점검 도구다. 기본 출력은 JSON이다. Pi
구현과 테스트는 C로 되어 있다. Mac SSH 런처는 이 저장소 밖, 상위 작업 공간의
`tools/argosctl/`에 있다. 데몬은 설치하지 않는다.

## Pi에서 빌드하고 쓰기

Pi 저장소 루트에서:

```sh
make cli
make test-cli
./cli/build/argosctl schema --json
./cli/build/argosctl status --json
./cli/build/argosctl doctor --json
./cli/build/argosctl sensors list --json
./cli/build/argosctl sensors latest gps --json
./cli/build/argosctl sensors latest uwb --json
./cli/build/argosctl sensors latest radar --json
./cli/build/argosctl logs radar --since 5m --limit 50 --json
```

의존성: C 컴파일러, make, libgps, 기존에 vendored된 cJSON. 수집기는
`systemctl`, `journalctl`, `curl`을 쓴다. Makefile은 문서에 적힌 사용자 로컬
GPSD 설치를 찾아낸다. 시스템 libgps 설치를 쓰려면 `make cli GPSD_ROOT=`를 쓴다.
Linux에서는 빌드가 `cli/build/find-modules`도 만든다. JSON을 출력하는 비공개
보조 도구로, 기존의 읽기 전용 탐색 구현을 재사용한다. macOS에서는 보조 도구와
네이티브 fixture 테스트가 libgps 없이 빌드된다. 하드웨어 탐색은 Linux에서
검증한다.

네이티브 명령을 PATH에 노출하려면, `~/.local/bin`에 그 이름이 비어 있을 때
`cli/build/argosctl`을 가리키는 심볼릭 링크를 만든다. 빌드는 서비스를 설치하거나
활성화하지 않는다. 직접 설치할 때는 두 점검 바이너리를 함께 배포한다.

## 계약

`schema.json`은 Mac 런처와 공유하며, 빌드할 때 네이티브 바이너리에 내장된다.
`schema`는 오프라인에서 동작하며 명령, 인자, 옵션, 봉투(envelope) JSON Schema,
종료 코드, 최신성 의미를 보여 준다. 옵션은 공백으로 구분한 값을 받고, 명령
앞이나 뒤에 올 수 있다. `--json`은 에이전트가 명시적으로 쓸 수 있도록 받지만,
이미 기본값이다. 일반 텍스트로 답하는 것은 help와 version뿐이다.

모든 명령은 객체 하나를 돌려준다:

```json
{
  "schema_version": 1,
  "version": "0.1.0",
  "command": "sensors latest",
  "device": "pi0805",
  "observed_at_ms": 1791676800000,
  "ok": true,
  "data": {},
  "errors": []
}
```

위는 설명용 봉투다. 데이터 필드는 `schema`에 적힌 대로 명령마다 다르다.
오류에는 안정적인 `component`, `code`, `message` 문자열이 있다.

| 종료 코드 | 의미 |
| --- | --- |
| 0 | 수집이 끝났다. 상태는 여전히 저하되어 있을 수 있다 |
| 1 | 수집이 불완전하다. 얻은 데이터와 구조화된 오류를 살펴본다 |
| 2 | 잘못된 명령 또는 인자 |
| 3 | Mac 런처의 전송/보조 도구/프로토콜 실패 |

`status`와 `doctor`에는 서비스 속성, 하드웨어 탐색, GPS/UWB/레이더 관측값,
저장 공간 여유, 스트림의 발행 카운터가 들어 있다. `doctor`는 진단 코드, 근거
경로, 심각도, 권장 조치를 더한다. 그 조치를 직접 실행하지는 않는다. 정상이란
점검한 필수 검사가 통과했다는 뜻이다. 하드웨어 전체의 안전이나 종단 간 전달을
보증하지는 않는다.

`sensors list`는 등록된 GPS/UWB/LoRa 탐색 결과와 레이더 사용 가능 여부를
보고한다. 하드웨어가 발견되었거나 설정되었다고 해서 측정값이나 무선 링크가
검증되지는 않는다. 이 프로필은 사용자 유닛 두 개를 쓴다. GPSD와 센서 스트림이며,
센서 스트림이 LoRa와 레이더도 돌린다. 주소가 설정되지 않은 레이더는
`disabled`(`RADAR_DISABLED`, 정보성)다. 맵매칭은 Mac에서 돌며 상태 검사나 로그
구성요소에 들어가지 않는다. 영상 서비스는 이 v1 스냅샷의 범위 밖이다.

`sensors latest`는 GPS, UWB, 레이더, LoRa를 지원한다. 모든 값은 스트림의 휘발성
`/run/user/<uid>/argos-stream/status.json`에서 온다. 디스크에서 읽는 것은 없다.
5초보다 오래된 GPS 샘플과 15초보다 오래된 UWB 샘플은 stale이다. 레이더는
수신기의 단조 경과 시간에 스냅샷의 경과 시간을 더해 2초 기준으로 판단한다.
벽시계 타임스탬프가 5초 넘게 미래이면 `clock_skew`다. 타임스탬프가 없으면
`unknown`이다. 새로 들어온 no-fix GPS 측정값은 fresh이지만 유효한 위치가 없다.
유효한 위치가 있으면 `fix`, 수신기가 보고 중이지만 위치가 없으면 `no_fix`다.
위치가 없고 `receiver_reporting=false`이면 `receiver_silent`로 구분한다. 이전 스트림에
이 필드가 없으면 기존 판정 방식을 유지한다. GPS와 UWB의 `sample`은
스트림 자체의 측정값을 바꾸지 않고 그대로 전달한 것이다. 필드 목록은
[docs/STREAM.md](../docs/STREAM.md#폰-피드-udp)에 있다. 스냅샷에 없는 센서는
`no_data`이고, 스냅샷 자체가 없으면 `unavailable`이다.

발행(`publishing.mode=direct-jetstream`)은 같은 스냅샷에서 메모리 큐 깊이, 버린
측정값, GPS PubAck 수를 보여 준다. 페이로드나 자격 증명은 절대 보여 주지 않는다.
PubAck가 마스터 PostgreSQL 커밋을 증명하지는 않는다. `downstream_commit`은
`not_checked`다.

로그는 `gpsd`, `gps`, `uwb`, `publisher`, `radar`, `lora`를 지원한다. `gpsd`는
`argos-gpsd.service`의 저널을 읽는다. 나머지 다섯은 모두
`argos-jetstream.service`의 저널을 읽는다(`gps`와 `publisher`는 그 유닛의 두
이름이다). 기본값은 5분/50개 항목이고, 최대값은 7일/1000개 항목이다. 결과에는
선택한 저널 필드만 들어 있다. 텍스트가 아니거나 흔한 자격 증명 형태의 메시지는
메시지 전체를 가린다. 다만 임의의 비밀을 확실하게 알아볼 수는 없다. 로그
내용은 신뢰할 수 없는 텍스트로 다룬다.

수집기는 접근 가능한 저널 전체에서 `journalctl --user-unit`으로 고른다.
`--user` 저널 파일로만 읽기를 제한하지 않는다. 공유/휘발성 로깅을 쓰는 Pi에서는
그 파일이 비어 있을 수 있기 때문이다. 유닛 필터에는 현재 사용자의 UID가 들어
있다. [systemd journalctl 참고 문서](https://www.freedesktop.org/software/systemd/man/255/journalctl.html)를 본다.

## 한계와 읽기 전용 동작

`--timeout-ms`는 전체 수집 시간 예산을 정한다(기본 10000, 범위 100–60000).
외부 수집기마다 짧은 개별 기한과 바이트 상한도 있다. 서비스를 쓸 수 없어도
부분 결과는 남는다. 상태 요청 하나는 SSH 호출 한 번을 쓴다. v1에서 개별 로컬
수집기는 순서대로 돈다. 없는 파일을 만들지 않는다.

기본 프로젝트 경로는 점검 대상 기기의 `$HOME/argos-pi`다. 절대 경로의 `--root`로
바꿀 수 있다. 탐색은 `ROOT/cli/build/find-modules`를 찾는다.
`--profile pi0805|pi2304|pi2305`는 탐색이 호스트 이름으로 추론하는 값을
재정의한다. 다른 보드를 준비하거나 검증하지는 않는다. `pi2305`는 라이더 2를 위한
Pi 5 대체 기기다. 그 라이더의 UWB 어댑터(`5CDB259220`)와 `/dev/ttyAMA0`의
LoRa를 기대한다. 남겨 둔 `pi2304` 프로필은 Pi 4의 `/dev/ttyS0`을 쓴다. 어느
프로필도 무선기를 조사하거나 센서를 시작하지 않는다.

쓰기 명령, 시리얼 조사, 무선 설정, 자동 복구, 자격 증명 파일 읽기는 없다. Pi
구현 안에서 셸 명령을 조립하지 않는다. 호스트가 고정된 원격 명령과 그 인자를
인용 처리하고, 돌아온 봉투를 표시하기 전에 검증한다.

## 검증

`make test-cli`는 네이티브 fixture로 정상/저하 스냅샷, 쓸 수 없거나 형식이
잘못된 제공자, 최신성과 시계 차이, 오래되었거나 없는 스트림 스냅샷, 로그 가림,
프로세스 시간/출력 한계를 검사한다. 하드웨어 포트를 열지 않으며 root가 필요
없다. Mac 런처 테스트는 짝이 되는 디렉터리에 문서로 정리되어 있다.
