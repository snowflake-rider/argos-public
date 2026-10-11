#!/usr/bin/env python3
# LD2451 후방 감지 레이더 수신 + 경고 (DB 저장 없음)
# Argos 기본: receiver.py API -> 이 프로그램. --ble: 직접 BLE 연결 (서비스 중지 필요).
#
# ESP32 -> 파이 : T,순번,타깃수,경보[,각도,거리,방향,속도,SNR]...\n   (LD2451 프레임마다, 최대 10Hz)
#                 N,순번\n                                          (ESP32 에 LD2451 데이터가 안 들어올 때)
#                 방향 1=접근, 0=멀어짐 / 각도 도 / 거리 m / 속도 km/h
#
# 설치 : sudo apt install python3-bleak
# 실행 : python3 pi_radar.py
#        python3 pi_radar.py --danger 10 --warning 30     (경고 거리 변경, m)
#        python3 pi_radar.py --quiet                      (경고 단계가 바뀔 때만 출력)
import argparse
import asyncio
import time

from api_client import DEFAULT_API, legacy_targets, read_latest
from protocol import Decoder

NUS_TX = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"  # ESP32 -> 파이 (notify)

# 경고 단계 (숫자가 클수록 위험)
SAFE, CAUTION, WARNING, DANGER = 0, 1, 2, 3
UNKNOWN = -1
LEVEL_TEXT = {UNKNOWN: "UNKNOWN", SAFE: "SAFE", CAUTION: "CAUTION", WARNING: "WARNING", DANGER: "DANGER"}
LEVEL_COLOR = {SAFE: "\033[32m", CAUTION: "\033[36m", WARNING: "\033[33m", DANGER: "\033[1;31m"}
RESET = "\033[0m"

LINK_TIMEOUT = 7  # 초, 이 시간 동안 BLE 데이터가 없으면 연결 이상 (ESP32 RADAR_TIMEOUT 5초 + N 전송 간격 1초보다 길게)


def judge(targets, args):
    """다가오는 타깃 중 가장 위험한 것으로 단계 결정. (단계, 그 타깃, 충돌까지 남은 시간)"""
    level, worst, worst_ttc = SAFE, None, None
    for t in targets:
        if t["dir"] != 1 or t["speed"] == 0:
            continue  # 멀어지거나 멈춘 타깃은 무시
        ttc = t["dist"] / (t["speed"] / 3.6)  # 지금 속도로 다가오면 몇 초 뒤 도달하는지
        if t["dist"] <= args.danger or ttc <= args.danger_ttc:
            lv = DANGER
        elif t["dist"] <= args.warning or ttc <= args.warning_ttc:
            lv = WARNING
        else:
            lv = CAUTION
        if worst is None or lv > level or (lv == level and ttc < worst_ttc):
            level, worst, worst_ttc = lv, t, ttc
    return level, worst, worst_ttc


def describe(level, t, ttc, n):
    if t is None:
        return f"{LEVEL_COLOR[level]}{LEVEL_TEXT[level]:8}{RESET} 다가오는 차량 없음 (타깃 {n})"
    side = "왼쪽" if t["angle"] < 0 else "오른쪽" if t["angle"] > 0 else "정면"
    return (f"{LEVEL_COLOR[level]}{LEVEL_TEXT[level]:8}{RESET} {t['dist']:3d}m {t['speed']:3d}km/h "
            f"도달 {ttc:4.1f}s | {side} {abs(t['angle'])}° | 타깃 {n}")


def on_level_change(old, new, text):
    """경고 단계가 바뀔 때 호출. 부저/LED/STM32 전송 등을 붙이려면 여기에 추가"""
    if new >= WARNING and new > old:
        print("\a", end="")  # 터미널 벨
    print(f"[{time.strftime('%H:%M:%S')}] {LEVEL_TEXT[old]} -> {text}", flush=True)


class Radar:
    def __init__(self, args):
        self.args = args
        self.level = UNKNOWN
        self.decoder = Decoder()
        self.text = ""
        self.last_rx = time.monotonic()
        self.radar_ok = None
        self.rx = 0
        self.lost = 0
        self.last_seq = None

    def on_notify(self, _, data: bytearray):
        for frame in self.decoder.feed(data):
            self.last_rx = time.monotonic()
            seq = frame["sequence"]
            if self.last_seq is not None and seq > self.last_seq + 1:
                self.lost += seq - self.last_seq - 1
            self.last_seq = seq
            self.rx += 1
            self.set_radar_ok(frame["radar_present"])
            if not frame["radar_present"]:
                continue
            targets = legacy_targets({**frame, "status": "ok", "stale": False})
            n = len(targets)
            level, t, ttc = judge(targets, self.args)
            self.text = describe(level, t, ttc, n)
            if level != self.level:
                on_level_change(self.level, level, self.text)
                self.level = level

    def set_radar_ok(self, ok):
        if ok == self.radar_ok:
            return
        self.radar_ok = ok
        if ok:
            print("LD2451 데이터 수신 시작", flush=True)
        else:
            print("\033[35mLD2451 데이터 없음\033[0m (ESP32 에 레이더 배선/전원 확인)", flush=True)
            self.level = UNKNOWN
            self.text = ""


async def run_once(radar, args):
    from bleak import BleakClient, BleakScanner
    print(f"scanning '{args.name}' ...", flush=True)
    dev = await BleakScanner.find_device_by_name(args.name, timeout=15)
    if dev is None:
        print("device not found (ESP32 전원, 이름, 파이 블루투스 켜짐 확인)", flush=True)
        return

    client = BleakClient(dev)
    await client.connect()
    try:
        print(f"connected {dev.address}", flush=True)
        radar.last_rx = time.monotonic()
        radar.last_seq = None
        radar.decoder = Decoder()
        await client.start_notify(NUS_TX, radar.on_notify)

        last_print = time.monotonic()
        while client.is_connected:
            await asyncio.sleep(0.5)
            now = time.monotonic()
            if now - radar.last_rx > LINK_TIMEOUT:
                print("\033[35mBLE 데이터가 끊김\033[0m, 다시 연결", flush=True)
                break
            if now - radar.last_rx >= 2 and radar.radar_ok:
                radar.set_radar_ok(False)
            if not args.quiet and radar.radar_ok and now - last_print >= 1:
                print(f"  {radar.text}  (수신 {radar.rx}, 손실 {radar.lost})", flush=True)
                last_print = now
        print("disconnected", flush=True)
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass  # 종료할 때 D-Bus 연결이 먼저 끊기면 EOFError 가 나는데, 동작에는 영향 없음


async def run(args):
    radar = Radar(args)
    while True:
        try:
            await run_once(radar, args)
        except Exception as e:
            print("BLE error:", e, flush=True)
        radar.radar_ok = None
        radar.level, radar.text = UNKNOWN, ""
        await asyncio.sleep(2)  # ESP32 재부팅 등으로 끊기면 다시 찾음


async def api_loop(args):
    previous = None
    last_print = 0
    while True:
        try:
            snapshot = await asyncio.to_thread(read_latest, args.api)
            if snapshot["status"] == "ok" and not snapshot["stale"]:
                targets = legacy_targets(snapshot)
                level, target, ttc = judge(targets, args)
                text = describe(level, target, ttc, len(targets))
                key = ("ok", level)
            else:
                key = (snapshot["status"], UNKNOWN)
                text = f"UNKNOWN  {snapshot['status']}"
        except (OSError, ValueError, KeyError, TypeError) as exc:
            key, text = ("unavailable", UNKNOWN), f"UNKNOWN  receiver API unavailable: {exc}"
        now = time.monotonic()
        if key != previous or (not args.quiet and now - last_print >= 1):
            print(f"[{time.strftime('%H:%M:%S')}] {text}", flush=True)
            last_print = now
        previous = key
        await asyncio.sleep(0.2)


def main():
    p = argparse.ArgumentParser(description="LD2451 후방 감지 레이더 BLE 수신 + 경고")
    p.add_argument("--name", default="LJH_RADAR", help="ESP32 BLE 이름")
    p.add_argument("--api", default=DEFAULT_API, help="Argos receiver latest endpoint")
    p.add_argument("--ble", action="store_true", help="direct BLE; stop argos-rear-radar.service first")
    p.add_argument("--danger", type=int, default=10, help="DANGER 거리(m)")
    p.add_argument("--warning", type=int, default=30, help="WARNING 거리(m)")
    p.add_argument("--danger-ttc", type=float, default=2.0, help="DANGER 도달 시간(초)")
    p.add_argument("--warning-ttc", type=float, default=4.0, help="WARNING 도달 시간(초)")
    p.add_argument("--quiet", action="store_true", help="경고 단계가 바뀔 때만 출력")
    args = p.parse_args()
    try:
        asyncio.run(run(args) if args.ble else api_loop(args))
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()
