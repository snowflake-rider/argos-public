# Raspberry Pi live verification

[한국어](RASPI-live-verification-20261011.md) · **English**

Moved out of [RASPI.md](../../hardware/RASPI.en.md) on 2026-10-12. A record of past checks; nothing here is current instructions.

## Live verification: 2026-10-11 (KST)

Earlier sensor checks (made with the former separate LoRa services) confirmed both enabled and active, with
incoming packets and peer acknowledgments increasing. Both reported
`connected: true` and `delivery_confirmed: true`, but neither GPS had a fix.
**Valid coordinate delivery still needs an outdoor check with satellite fixes.**

GPS services, publishing, UWB, and radar continued operating; fresh UWB ranges
and fresh zero-target radar frames were observed. pi2304 recovered from an
initial LoRa startup failure and remained stable during the check. A new
PostgreSQL commit and cold-boot recovery were **not verified**. Evidence and
counters: [pi0805](../lora/validation-pi0805.json),
[pi2304](../lora/validation-pi2304.json).
