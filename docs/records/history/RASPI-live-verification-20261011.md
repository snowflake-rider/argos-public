# Raspberry Pi 라이브 검증

**한국어** · [English](RASPI-live-verification-20261011.en.md)

2026-10-12에 [RASPI.md](../../hardware/RASPI.md)에서 옮겨 왔다. 지난 점검의 기록이며, 여기 있는 것은 현재 지침이 아니다.

## 라이브 검증: 2026-10-11 (KST)

예전에 따로 있던 LoRa 서비스로 한 이전 센서 점검에서 두 서비스 모두 활성화되어 동작하고,
수신 패킷과 상대 확인 응답이 늘어나는 것을 확인했다. 둘 다
`connected: true`와 `delivery_confirmed: true`를 보고했지만, 어느 GPS도 fix가 없었다.
**유효한 좌표 전달은 아직 위성 fix를 잡은 실외 점검이 필요하다.**

GPS 서비스, 발행, UWB, 레이더는 계속 동작했다. 새 UWB 거리 값과
타깃 0개인 새 레이더 프레임이 관측되었다. pi2304는 초기 LoRa 시작 실패에서
회복한 뒤 점검 동안 안정적으로 유지되었다. 새 PostgreSQL 커밋과 콜드 부팅 복구는
**검증되지 않았다**. 증거와
카운터: [pi0805](../lora/validation-pi0805.json),
[pi2304](../lora/validation-pi2304.json).
