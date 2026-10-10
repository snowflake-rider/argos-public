#!/usr/bin/env python3
# ESP32 플래시에 기록된 LD2451 감지 기록(/radar.csv)을 USB 시리얼로 받아서 CSV 저장 + 요약
# 밖에서 차량 대상으로 시험한 뒤, 실내에서 PC 에 USB(COM 단자)로 연결하고 실행
#
# 실행 : python tools/radar_log.py COM5               (받아서 logs/ 에 저장 + 요약)
#        python tools/radar_log.py COM5 --clear       (받은 뒤 ESP32 의 기록 지우기)
#        python tools/radar_log.py --file logs/radar_xxx.csv   (저장해 둔 파일 다시 요약)
# 필요 : pyserial (PlatformIO 의 python 에는 이미 있음)
#        ~/.platformio/penv/Scripts/python.exe tools/radar_log.py COM5
#
# 경고 단계 계산은 radar/pi_radar.py 의 judge() 와 같은 기준 (DANGER 10m/2s, WARNING 30m/4s)
# 주의 : VS Code 시리얼 모니터가 같은 포트를 열고 있으면 먼저 닫을 것
import argparse
import csv
import os
import sys
import time

FIELDS = ["boot", "ms", "count", "alarm", "angle", "dist", "dir", "speed", "snr"]
SAFE, CAUTION, WARNING, DANGER = 0, 1, 2, 3
LEVEL_TEXT = ["SAFE", "CAUTION", "WARNING", "DANGER"]
EVENT_GAP_MS = 3000  # 다가오는 타깃이 이 시간 이상 없으면 다른 차량(이벤트)으로 나눔


def download(port, clear):
    import serial

    ser = serial.Serial()
    ser.port = port
    ser.baudrate = 115200
    ser.timeout = 1
    ser.dtr = False  # 포트를 열 때 ESP32 가 리셋되지 않도록
    ser.rts = False
    ser.open()
    time.sleep(0.5)
    ser.reset_input_buffer()

    ser.write(b"dump\n")
    lines, started, header = [], False, ""
    last = time.time()
    while time.time() - last < 5:  # 5초 동안 아무것도 안 오면 실패
        raw = ser.readline()
        if not raw:
            continue
        last = time.time()
        line = raw.decode(errors="replace").strip()
        if line.startswith("=== RADAR LOG BEGIN"):
            started, header, lines = True, line, []
        elif line.startswith("=== RADAR LOG END"):
            break
        elif started and line and line[0].isdigit():
            lines.append(line)
    else:
        ser.close()
        sys.exit("ESP32 응답 없음 (포트, 시리얼 모니터가 열려 있는지, 펌웨어 확인)")

    print(header)
    if clear:
        ser.write(b"clear\n")
        end = time.time() + 3
        while time.time() < end:
            if b"CLEARED" in ser.readline():
                print("ESP32 기록 지움")
                break
        else:
            print("주의 : clear 응답 없음")
    ser.close()
    return lines


def save(lines):
    os.makedirs("logs", exist_ok=True)
    path = os.path.join("logs", time.strftime("radar_%Y%m%d_%H%M%S.csv"))
    with open(path, "w", newline="", encoding="utf-8") as f:
        f.write(",".join(FIELDS) + "\n")
        for line in lines:
            f.write(line + "\n")
    return path


def load(path):
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return [{k: int(r[k]) for k in FIELDS} for r in rows]


def parse(lines):
    rows = []
    for line in lines:
        p = line.split(",")
        if len(p) == len(FIELDS):
            try:
                rows.append(dict(zip(FIELDS, map(int, p))))
            except ValueError:
                pass
    return rows


def level_of(r, args):
    if r["dir"] != 1 or r["speed"] == 0:
        return None, None
    ttc = r["dist"] / (r["speed"] / 3.6)
    if r["dist"] <= args.danger or ttc <= args.danger_ttc:
        return DANGER, ttc
    if r["dist"] <= args.warning or ttc <= args.warning_ttc:
        return WARNING, ttc
    return CAUTION, ttc


def summarize(rows, args):
    if not rows:
        print("기록 없음 (타깃이 감지된 적 없음)")
        return

    for boot in sorted({r["boot"] for r in rows}):
        br = [r for r in rows if r["boot"] == boot]
        approach = [r for r in br if r["dir"] == 1 and r["speed"] > 0]
        print(f"\n===== 부팅 #{boot} : 기록 {len(br)}줄 (부팅 후 {br[0]['ms']/1000:.0f}s ~ {br[-1]['ms']/1000:.0f}s), "
              f"다가옴 {len(approach)}, 멀어짐 {len(br) - len(approach)}")

        # 다가오는 타깃을 시간 간격으로 묶어서 차량 한 대 = 이벤트 하나
        events, cur = [], []
        for r in approach:
            if cur and r["ms"] - cur[-1]["ms"] > EVENT_GAP_MS:
                events.append(cur)
                cur = []
            cur.append(r)
        if cur:
            events.append(cur)

        if not events:
            continue
        print(f"{'#':>3} {'시작(s)':>8} {'길이(s)':>7} {'처음거리':>8} {'최소거리':>8} {'최고속도':>8} {'최소도달':>8} {'최고단계':>8} {'프레임':>6}")
        for i, ev in enumerate(events, 1):
            lv = [level_of(r, args) for r in ev]
            max_lv = max(l for l, _ in lv)
            min_ttc = min(t for _, t in lv)
            print(f"{i:3d} {ev[0]['ms']/1000:8.1f} {(ev[-1]['ms'] - ev[0]['ms'])/1000:7.1f} "
                  f"{ev[0]['dist']:7d}m {min(r['dist'] for r in ev):7d}m "
                  f"{max(r['speed'] for r in ev):5d}km/h {min_ttc:7.1f}s {LEVEL_TEXT[max_lv]:>8} {len(ev):6d}")

        if args.detail:
            print("  상세 (다가오는 타깃)")
            for r in approach:
                lv, ttc = level_of(r, args)
                side = "왼쪽" if r["angle"] < 0 else "오른쪽" if r["angle"] > 0 else "정면"
                print(f"  {r['ms']/1000:8.1f}s {LEVEL_TEXT[lv]:8} {r['dist']:3d}m {r['speed']:3d}km/h "
                      f"도달 {ttc:5.1f}s | {side} {abs(r['angle'])}° | SNR {r['snr']}")


def main():
    p = argparse.ArgumentParser(description="ESP32 LD2451 감지 기록 받기/요약")
    p.add_argument("port", nargs="?", help="ESP32 COM 포트 (예: COM5)")
    p.add_argument("--file", help="저장해 둔 CSV 를 다시 요약")
    p.add_argument("--clear", action="store_true", help="받은 뒤 ESP32 기록 지우기")
    p.add_argument("--detail", action="store_true", help="다가오는 타깃을 한 줄씩 모두 출력")
    p.add_argument("--danger", type=int, default=10, help="DANGER 거리(m)")
    p.add_argument("--warning", type=int, default=30, help="WARNING 거리(m)")
    p.add_argument("--danger-ttc", type=float, default=2.0, help="DANGER 도달 시간(초)")
    p.add_argument("--warning-ttc", type=float, default=4.0, help="WARNING 도달 시간(초)")
    args = p.parse_args()

    if args.file:
        rows = load(args.file)
    elif args.port:
        lines = download(args.port, args.clear)
        rows = parse(lines)
        print(f"{len(rows)}줄 받음 -> {save(lines)}")
    else:
        p.error("COM 포트나 --file 을 지정하세요")
    summarize(rows, args)


if __name__ == "__main__":
    main()
