# C 스트리밍 검증 — 2026-10-10

**한국어** · [English](STREAM-VALIDATION.en.md)

로컬 저장소 변경을 macOS ARM64와 Docker 안의 Debian Bookworm
ARM64에서, nats.c v3.11.0과 일회용 NATS 2.12 JetStream 브로커로 확인했다.
실제 브로커나 PostgreSQL 데이터베이스에는 테스트 메시지를 보내지 않았다.

통과한 것:

- 두 플랫폼에서 `-std=c11 -Wall -Wextra -Werror`로 한 기본 C 카메라 빌드.
- ARM64 Linux에서 당시 선택 사항이던 카메라 브로커 빌드(이후 은퇴).
- `make -C camera-stream test`: 정확한 프레임 바이트, 쪼개진 확인 응답,
  거부된 핸드셰이크, 거부된 불완전 전달 확인 응답, 잘못된 포트.
- `make -C src test`: 정규 UUID 세션 인코딩, protobuf 호환성,
  서로 구별되는 동일한 no-fix 샘플, 지속되는 대기 페이로드, 잘못된 행 보존.
- `NATS_TEST_URL`로 한 격리 브로커 통합: 첫 시작에서 과거 행 건너뜀,
  PubAck 없이 대기 데이터 보존, 재시작 뒤 정확한 대기 바이트 재전송,
  서로 다른 메시지 두 개가 확인 응답되어 JetStream에 저장됨.
- 스테이징된 Git 공백 검사. 빌드 산출물과 자격 증명은 제외됨.

GPS 테스트가 세션 길이 버그를 잡았다. 36자 기록기
UUID 앞에 `r1-`을 붙이면 인코더 한도를 넘었다. 이제 접두사를 붙이기 전에 UUID
하이픈을 제거해 UUID의 모든 비트를 보존하며, 이 경우에 회귀 테스트가 있다.

기존 Pi 의존성 배치로 테스트를 다시 돌린다:

```sh
make -C camera-stream test
make -C src test
# Only against an empty disposable broker with JetStream enabled and no auth:
NATS_TEST_URL=nats://127.0.0.1:44222 make -C src test
```

nats.c 체크아웃과 `nats-build/lib/libnats_static.a`가 다른 곳에 있으면
`NATS_ROOT`를 재정의한다. macOS에서는 make 실행 전에 `CPPFLAGS=-D_DARWIN_C_SOURCE`도
export해서 POSIX 기능 빌드가 BSD `flock` 선언을 드러내게 한다.

이번 검증 실행에서 실제 Pi 빌드와 카메라 테스트는 새로 끝내지 못했다.
Pi SSH는 처음에 Tailscale로 응답했으나, 이후 쓸 수 있는 원격 경로에서
모두 시간 초과되었다. 닿았던 점검 동안 `/dev/video0`은 없었다.
ARM64 Linux 컨테이너 결과로 실제 카메라 동작이 입증되지는 않는다.
