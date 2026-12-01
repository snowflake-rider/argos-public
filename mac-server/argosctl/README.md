# argosctl Mac 런처

**한국어** · [English](README.en.md)

Tailscale 위의 SSH로 네이티브 Argos 점검 명령을 실행한다. Python 3.11 이상과 SSH가 필요하며,
Python 표준 라이브러리만 쓴다. 체크아웃에는 이웃한 `argos-pi/cli/schema.json`이 남아 있어야
한다. Pi에는 Python을 배포하지 않는다.

Argos 작업 공간에서:

```sh
mac-server/argosctl/argosctl schema --json
mac-server/argosctl/argosctl --host pi0805 status --json
mac-server/argosctl/argosctl --host pi0805 doctor --json
mac-server/argosctl/argosctl --host pi0805 sensors list --json
mac-server/argosctl/argosctl --host pi0805 sensors latest gps --json
mac-server/argosctl/argosctl --host pi0805 logs radar --since 5m --limit 50 --json
```

먼저 `argos-pi`에서 `make cli`로 Pi 구성요소를 빌드한다. 전체 계약과 한계는 네이티브
`argos-pi/cli/README.md`를 본다. 기본 원격 도우미는 `$HOME/argos-pi/cli/build/argosctl`이다.
`--remote-bin`으로 다른 절대 경로의 도우미를 고를 수 있다. 소스 데이터와 그 탐색용 동반 파일은
기본으로 `$HOME/argos-pi`에 있다. Pi의 다른 절대 경로를 고르려면 `--root`를 쓴다. 런처는 파일을
올리거나, 코드를 빌드하거나, 서비스를 관리하지 않는다.

`argosctl` 명령으로 편하게 쓰려면, 이름이 쓰이지 않는지 확인한 뒤 이 실행 파일을 이미 PATH에
있는 디렉터리(예: `~/.local/bin`)에 심볼릭 링크한다. 심볼릭 링크를 지원하며, 런처는 자기 실제
소스 위치를 찾아낸다.

`pi0805`, `pi2304`, `pi2305`는 사용자와 키 선택을 위해 기존 SSH 별칭을 그대로 쓰고, 문서에
적힌 `<hostname>.example-tailnet.ts.net` 목적지를 고정하므로 Tailscale CLI에 묻지 않고도
동작한다. 다른 기기는 `tailscale status --json`을 통해 모호하지 않게 Tailscale IP 하나로
풀려야 한다. LAN 대체 경로는 없다. SSH에는 이미 신뢰한 호스트 키와 키 인증이 필요하다. 프롬프트를
띄우거나, 새 호스트 키를 받아들이거나, 설정된 로컬 명령을 실행하거나, 다중화된 연결을 재사용하거나,
설정된 포워드/프록시를 켜지 않는다. `schema`는 언제나 로컬이며, `--host`를 주더라도 연결하지
않는다.

오류를 포함해 JSON이 기본이다. 네이티브 종료 코드 0/1/2는 그대로 유지되고, 호스트 쪽 전송,
도우미, 프로토콜 실패는 종료 코드 3을 쓴다. `ok`는 수집이 성공했다는 뜻이지 센서 상태를 뜻하지
않는다. 어떤 원격 동작도 자동으로 재시도하지 않는다. SSH는 연결에 최대 8초를 받으며, 호스트 쪽
전체 기한은 네이티브 예산에 10초를 더한 값이다. 원격 stdout은 2 MiB로 제한되고, 날것의 SSH
stderr는 JSON에 노출하지 않는다.

작업 공간 루트에서 돌리는 테스트:

```sh
make -C argos-pi test-cli
python3 -m unittest discover -s mac-server/argosctl/tests -v
```

테스트는 모의 전송을 쓰므로 실제 SSH 연결이 필요 없다. 요청 하나짜리 SSH 디스패치, 안전한 따옴표
처리, tailnet 선택, 네트워크 접근 전의 인수 검증, 시간과 출력 한계, 부분 실패, JSON 프로토콜
검증, 네이티브 도우미와의 스키마 일치를 다룬다.

개발할 때는 `--local-bin /absolute/path/to/argosctl`로 네이티브 도우미를 로컬에서 실행한다.
호스트 픽스처 테스트는 Pi 배포 패키지 밖인 여기에 둔다.
