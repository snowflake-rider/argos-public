#!/usr/bin/env python3
# LD2451 후방 감지 레이더 화면 (파이 모니터 전용 창, pygame)
# Argos 기본: receiver.py API -> 화면. --ble: 직접 BLE 연결 (서비스 중지 필요).
# 경고 판단은 pi_radar.py 의 judge() 를 그대로 사용 (같은 폴더에 있어야 함)
# API 모드에서는 콘솔/GUI/서비스 동시 실행 가능. 직접 BLE 모드에서는 하나만 실행.
#
# 실내 환경 : STM32(DHT11, CDS) --LoRa(RYLR896)--> 파이 /dev/serial0 의 RYLR896 -> 오른쪽 패널에 표시
#             받은 값은 iot_server 에 [LJH_SQL]DHT@온도@습도@밝기 로 넘겨서 dht_sql_client 가 DB 에 저장
#             (예전에 ESP32 가 보내던 것과 같은 형식, 로그인 ID 도 ESP32 가 쓰던 LJH_ESP 를 이어서 사용)
#             STM32 가 보내는 데이터 : D,순번,온도,습도,밝기
#             배선 : RYLR896 TXD -> 파이 GPIO15(RXD, 10번 핀), RXD -> GPIO14(TXD, 8번 핀), VDD 3.3V(1번 핀), GND
#
# 실행 : python3 pi_radar_gui.py                  (창)
#        python3 pi_radar_gui.py --fullscreen     (전체 화면, 차량용 모니터)
#        python3 pi_radar_gui.py --demo           (ESP32/STM32 없이 가짜 차량과 환경값으로 화면 확인)
#        python3 pi_radar_gui.py --no-lora        (LoRa 수신/DB 전달 없이 레이더만)
#        python3 pi_radar_gui.py --no-db          (LoRa 값을 화면에만 표시, iot_server 로 안 넘김)
#        SSH 에서 파이 모니터에 띄울 때 : DISPLAY=:0 python3 pi_radar_gui.py
# 키   : ESC / Q 종료, F 전체 화면 전환
import argparse
import asyncio
import math
import os
import random
import signal
import socket
import threading
import time
from collections import deque

import pygame

from pi_radar import LINK_TIMEOUT, NUS_TX, UNKNOWN, SAFE, CAUTION, WARNING, DANGER, LEVEL_TEXT, judge
from api_client import DEFAULT_API, legacy_targets, read_latest
from protocol import Decoder

MAX_DIST = 100      # m, 화면 가장자리 거리 (ESP32 RADAR_MAX_DIST 와 맞춤)
STALE_SEC = 2.5     # 이 시간 동안 새 프레임이 없으면 타깃을 흐리게
MARKS = [60, 100]   # m, 거리 눈금 (위험/경고 거리 눈금은 따로 자동 추가)
LANE_W = 3.5        # m, 차로 폭
LANE_SCREEN = 0.33  # 차로선 위치 (화면 반폭에 대한 비율) -> 좌우로 약 5m 까지 보임
Y_POWER = 0.6       # 세로 눈금 (1 = 거리에 비례, 작을수록 가까운 쪽이 넓음)

LORA_MY_ADDR = 2            # 이 모듈 주소 (STM32 쪽은 1)
LORA_NETWORK = 6            # 아래 세 값은 STM32 main.c 의 LORA_* 와 같아야 함
LORA_BAND = 920900000       # Hz, 국내 LoRa 대역
LORA_PARAM = "9,7,1,12"     # SF9, BW125kHz, CR4/5, 프리앰블 12
ENV_STALE_SEC = 15          # 이 시간 동안 환경값이 안 오면 흐리게 (STM32 는 5초마다 보냄)

BG = (14, 17, 22)
PANEL = (24, 28, 36)
GRID = (60, 68, 80)
TEXT = (225, 230, 236)
SUB = (140, 150, 162)
LEVEL_COLOR = {SAFE: (40, 167, 69), CAUTION: (23, 162, 184), WARNING: (255, 193, 7), DANGER: (220, 53, 69)}
LEVEL_COLOR[UNKNOWN] = (90, 96, 108)
LEVEL_KO = {SAFE: "안전", CAUTION: "주의", WARNING: "경고", DANGER: "위험"}
OFFLINE = (90, 96, 108)
NO_RADAR = (130, 80, 160)
RECEDING = (110, 118, 130)
ROAD = (51, 51, 51)
LANE = (115, 115, 115)
BEAM = (60, 130, 200)
BEAM_EDGE = (80, 160, 235)
MARK = (200, 210, 220)
ENV_EDGE = (80, 160, 235)
ENV_TEMP = (255, 170, 90)

FONT_FILES = [
    os.path.expanduser("~/.local/share/fonts/argos/NotoSansKR[wght].ttf"),
    "/usr/share/fonts/truetype/unfonts-core/UnDotumBold.ttf",
    "/usr/share/fonts/truetype/unfonts-core/UnDotum.ttf",
    "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
]


class State:
    """BLE 스레드가 쓰고 화면이 읽는 공유 상태"""

    def __init__(self):
        self.lock = threading.Lock()
        self.link = "찾는 중"       # BLE 상태 문자열
        self.connected = False
        self.radar_ok = None        # None=모름, True/False
        self.targets = []
        self.level, self.worst, self.ttc = UNKNOWN, None, None
        self.decoder = Decoder()
        self.frame_time = 0.0
        self.last_rx = time.monotonic()
        self.last_seq = None
        self.rx = 0
        self.lost = 0
        self.history = deque(maxlen=6)  # 경고 단계 변화 (시각, 이전, 새 단계, 설명)
        self.stop = False           # 창을 닫으면 True -> BLE 연결을 끊고 끝냄
        # LoRa 로 받은 실내 환경 (STM32 DHT11, CDS)
        self.env = None             # {"temp", "humi", "light", "rssi", "snr", "time"}
        self.lora_link = "LoRa 끔"
        self.lora_rx = 0
        self.lora_lost = 0
        self.lora_last_seq = None
        self.db_link = ""

    def set_targets(self, targets, args):
        level, worst, ttc = judge(targets, args)
        with self.lock:
            if level != self.level:
                desc = f"{worst['dist']}m {worst['speed']}km/h" if worst else "차량 없음"
                self.history.appendleft((time.strftime("%H:%M:%S"), self.level, level, desc))
            self.targets = targets
            self.level, self.worst, self.ttc = level, worst, ttc
            self.frame_time = time.monotonic()

    def unavailable(self, connected, radar_ok, link):
        with self.lock:
            self.connected, self.radar_ok, self.link = connected, radar_ok, link
            self.targets = []
            self.level, self.worst, self.ttc = UNKNOWN, None, None
            self.frame_time = 0.0


def apply_snapshot(state, args, snapshot):
    if snapshot["status"] != "ok" or snapshot["stale"]:
        state.unavailable(snapshot["connected"], snapshot["radar_present"],
                          f"Argos API: {snapshot['status']}")
        return
    targets = legacy_targets(snapshot)
    state.set_targets(targets, args)
    with state.lock:
        state.connected, state.radar_ok = True, True
        state.link = f"Argos API · {snapshot['device_address']}"
        state.frame_time = time.monotonic() - snapshot["age_seconds"]
        state.rx = snapshot["frames_received"]
        state.last_seq = snapshot["sequence"]


def api_loop(state, args):
    while not state.stop:
        try:
            apply_snapshot(state, args, read_latest(args.api))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            state.unavailable(False, None, f"Argos API 연결 안 됨: {exc}"[:90])
        time.sleep(0.2)


# ---------------- BLE 수신 (별도 스레드) ----------------

def on_notify(state, args, data):
    for frame in state.decoder.feed(data):
        state.last_rx = time.monotonic()
        seq = frame["sequence"]
        if state.last_seq is not None and seq > state.last_seq + 1:
            state.lost += seq - state.last_seq - 1
        state.last_seq = seq
        state.rx += 1
        if not frame["radar_present"]:
            state.unavailable(True, False, state.link)
            continue
        targets = legacy_targets({**frame, "status": "ok", "stale": False})
        state.radar_ok = True
        state.set_targets(targets, args)


async def ble_loop(state, args):
    from bleak import BleakClient, BleakScanner

    while not state.stop:
        state.unavailable(False, None, f"'{args.name}' 찾는 중")
        state.decoder = Decoder()
        try:
            dev = await BleakScanner.find_device_by_name(args.name, timeout=15)
            if dev is None:
                state.link = "ESP32 를 찾지 못함 (전원/블루투스 확인)"
                await asyncio.sleep(2)
                continue
            state.link = "연결 중"
            client = BleakClient(dev)
            await client.connect()
            try:
                state.connected, state.link = True, f"연결됨 {dev.address}"
                state.last_rx, state.last_seq = time.monotonic(), None
                await client.start_notify(NUS_TX, lambda _, d: on_notify(state, args, d))
                while client.is_connected and not state.stop and time.monotonic() - state.last_rx <= LINK_TIMEOUT:
                    await asyncio.sleep(0.2)
            finally:
                try:
                    await client.disconnect()
                except Exception:
                    pass
        except Exception as e:
            state.link = f"BLE 오류 : {e}"[:60]
        state.unavailable(False, None, "BLE 연결 안 됨")
        await asyncio.sleep(2)  # ESP32 재부팅 등으로 끊기면 다시 찾음


def demo_loop(state, args):
    """ESP32 없이 화면 확인용 : 차 세 대가 각자 차로(옆 거리 m)를 따라 다른 속도로 다가옴"""
    state.connected, state.radar_ok, state.link = True, True, "데모 모드 (가짜 차량)"
    cars = [{"dist": 95.0, "speed": 40, "lat": 0.0}, {"dist": 60.0, "speed": 15, "lat": 3.5},
            {"dist": 30.0, "speed": 55, "lat": -3.5}]
    seq = 0
    while not state.stop:
        targets = []
        for c in cars:
            c["dist"] -= c["speed"] / 3.6 * 0.2
            if c["dist"] < 2:
                c.update(dist=random.uniform(70, 99), speed=random.choice([15, 25, 40, 55]),
                         lat=random.choice([-3.5, 0.0, 3.5]))
            lat = c["lat"] + random.uniform(-0.3, 0.3)
            angle = int(round(math.degrees(math.asin(max(-1, min(1, lat / c["dist"]))))))
            targets.append({"angle": angle, "dist": int(c["dist"]), "dir": 1, "speed": c["speed"], "snr": 120})
        if random.random() < 0.3:  # 가끔 멀어지는 물체
            targets.append({"angle": -12, "dist": 20, "dir": 0, "speed": 5, "snr": 60})
        state.rx, state.last_seq, state.last_rx = seq, seq, time.monotonic()
        if seq % 25 == 0:  # 5초마다 가짜 환경값
            state.env = {"temp": round(random.uniform(24, 27), 1), "humi": random.randint(40, 60),
                         "light": random.randint(60, 80), "rssi": -45, "snr": 10, "time": time.monotonic()}
            state.lora_link, state.lora_rx = "데모 모드", state.lora_rx + 1
        seq += 1
        state.set_targets(targets, args)
        time.sleep(0.2)


# ---------------- LoRa 수신 (별도 스레드) + iot_server 로 전달 ----------------

class DbForwarder:
    """받은 환경값을 iot_server 에 [LJH_SQL]DHT@온도@습도@밝기 로 넘김 (끊기면 다음 값 때 다시 접속)"""

    def __init__(self, state, args):
        self.state, self.args = state, args
        self.sock = None

    def connect(self):
        host, port = self.args.server.rsplit(":", 1)
        s = socket.create_connection((host, int(port)), timeout=2)
        s.sendall(f"[{self.args.server_id}:{self.args.server_pw}]".encode())
        s.setblocking(False)
        self.sock = s

    def send(self, env):
        msg = f"[{self.args.sql_id}]DHT@{env['temp']}@{env['humi']}@{env['light']}\n".encode()
        for _ in range(2):  # 끊긴 소켓이면 한 번 다시 접속해서 보냄
            try:
                if self.sock is None:
                    self.connect()
                self.drain()
                self.sock.sendall(msg)
                self.state.db_link = f"DB 전달 OK ({self.args.server})"
                return
            except OSError as e:
                self.close()
                self.state.db_link = f"DB 전달 실패 : {e}"[:60]

    def drain(self):
        """서버가 보내는 메시지(로그인 결과 등)는 읽어서 버림. 연결이 끊겼으면 예외"""
        while True:
            try:
                data = self.sock.recv(1024)
            except BlockingIOError:
                return
            if not data:
                raise ConnectionError("서버 연결 끊김")

    def close(self):
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None


def lora_command(ser, cmd, timeout=1.0):
    """AT 명령을 보내고 +OK / +ERR 응답을 기다림"""
    ser.reset_input_buffer()
    ser.write((cmd + "\r\n").encode())
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        line = ser.readline().decode(errors="replace").strip()
        if line.startswith("+OK") or line.startswith("+ERR"):
            return line
    return "응답 없음"


def parse_rcv(line):
    """+RCV=보낸주소,길이,데이터,RSSI,SNR -> (주소, 데이터, rssi, snr). 데이터 안에도 쉼표가 있어서 길이로 자름"""
    addr, length, rest = line[5:].split(",", 2)
    length = int(length)
    data = rest[:length]
    rssi, snr = rest[length + 1:].split(",")[:2]
    return int(addr), data, int(rssi), int(snr)


def on_lora(state, args, db, line):
    if not line.startswith("+RCV="):
        return
    try:
        addr, data, rssi, snr = parse_rcv(line)
        p = data.split(",")
        if p[0] != "D":
            return
        seq = int(p[1])
        env = {"temp": float(p[2]), "humi": int(p[3]), "light": int(p[4]), "rssi": rssi, "snr": snr,
               "time": time.monotonic()}
    except (IndexError, ValueError):
        return  # 깨진 줄
    if state.lora_last_seq is not None and seq > state.lora_last_seq + 1:
        state.lora_lost += seq - state.lora_last_seq - 1
    state.lora_last_seq = seq
    state.lora_rx += 1
    state.env = env
    state.lora_link = f"LoRa 수신 중 (보낸 주소 {addr})"
    if db:
        db.send(env)


def lora_loop(state, args):
    import serial

    db = None if args.no_db else DbForwarder(state, args)
    while not state.stop:
        try:
            with serial.Serial(args.lora_port, 115200, timeout=0.5) as ser:
                state.lora_link = "LoRa 설정 중"
                setup = [f"AT+ADDRESS={LORA_MY_ADDR}", f"AT+NETWORKID={LORA_NETWORK}",
                         f"AT+BAND={LORA_BAND}", f"AT+PARAMETER={LORA_PARAM}"]
                bad = [c for c in ["AT"] + setup if not lora_command(ser, c).startswith("+OK")]
                if bad:
                    state.lora_link = f"LoRa 응답 없음 ({args.lora_port}, 배선 확인)"
                    time.sleep(3)
                    continue
                state.lora_link = "LoRa 대기 중 (STM32 데이터 기다림)"
                while not state.stop:
                    line = ser.readline().decode(errors="replace").strip()
                    if line:
                        on_lora(state, args, db, line)
        except Exception as e:  # 포트 없음, USB 빠짐 등 -> 잠시 뒤 다시 열기
            state.lora_link = f"LoRa 오류 : {e}"[:60]
            time.sleep(3)
    if db:
        db.close()


# ---------------- 화면 ----------------

def draw_car(surf, rect, color, front_up=True):
    """위에서 내려다본 자동차 아이콘. front_up=True 면 앞쪽이 화면 위"""
    w, h = rect.w, rect.h
    ww, wh = max(3, w // 4), max(5, h // 5)
    for fy in (0.24, 0.76):  # 바퀴 4개
        y = rect.top + int(h * fy) - wh // 2
        pygame.draw.rect(surf, (20, 20, 20), (rect.left - ww // 2, y, ww, wh), border_radius=2)
        pygame.draw.rect(surf, (20, 20, 20), (rect.right - ww + ww // 2, y, ww, wh), border_radius=2)
    radius = max(4, w // 3)
    pygame.draw.rect(surf, color, rect, border_radius=radius)
    pygame.draw.rect(surf, (255, 255, 255), rect, max(1, w // 12), border_radius=radius)
    glass = tuple(int(c * 0.3) for c in color)
    inset = max(2, w // 6)
    front = pygame.Rect(rect.left + inset, 0, w - 2 * inset, max(3, int(h * 0.18)))  # 앞 유리
    rear = pygame.Rect(rect.left + inset, 0, w - 2 * inset, max(2, int(h * 0.12)))   # 뒤 유리
    if front_up:
        front.top, rear.bottom = rect.top + int(h * 0.2), rect.bottom - int(h * 0.12)
    else:
        front.bottom, rear.top = rect.bottom - int(h * 0.2), rect.top + int(h * 0.12)
    pygame.draw.rect(surf, glass, front, border_radius=3)
    pygame.draw.rect(surf, glass, rear, border_radius=3)


class Screen:
    def __init__(self, args):
        self.args = args
        self.fullscreen = args.fullscreen
        self.open_window()

    def open_window(self):
        if self.fullscreen:
            self.surf = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        else:
            self.surf = pygame.display.set_mode(self.args.size, pygame.RESIZABLE)
        self.make_fonts()

    def make_fonts(self):
        h = self.surf.get_height()
        path = next((f for f in FONT_FILES if os.path.exists(f)), None)
        mk = lambda px: pygame.font.Font(path, max(10, int(px)))
        self.f_big, self.f_mid, self.f_small, self.f_tiny = mk(h * 0.075), mk(h * 0.042), mk(h * 0.032), mk(h * 0.026)

    def text(self, s, font, color, pos, anchor="topleft"):
        img = font.render(s, True, color)
        rect = img.get_rect(**{anchor: pos})
        self.surf.blit(img, rect)
        return rect

    def draw(self, st):
        W, H = self.surf.get_size()
        now = time.monotonic()
        with st.lock:
            targets, level, worst, ttc = list(st.targets), st.level, st.worst, st.ttc
            frame_age = now - st.frame_time if st.frame_time else None
            history = list(st.history)
        self.surf.fill(BG)

        # 위쪽 경고 띠
        top_h = int(H * 0.17)
        if not st.connected:
            color, title, sub = OFFLINE, "연결 안 됨", st.link
        elif st.radar_ok is False:
            color, title, sub = NO_RADAR, "레이더 없음", "ESP32 에 LD2451 데이터가 들어오지 않음 (배선/전원 확인)"
        elif st.radar_ok is None or frame_age is None or frame_age >= 2:
            color, title, sub = OFFLINE, "UNKNOWN  수신 대기", "새 레이더 데이터를 기다리는 중"
            targets = []
        else:
            color = LEVEL_COLOR[level]
            title = f"{LEVEL_TEXT[level]}  {LEVEL_KO[level]}"
            if worst:
                side = "왼쪽" if worst["angle"] < 0 else "오른쪽" if worst["angle"] > 0 else "정면"
                sub = f"{worst['dist']}m  {worst['speed']}km/h  도달 {ttc:.1f}초  ·  {side} {abs(worst['angle'])}°"
            else:
                sub = "다가오는 차량 없음"
            if level == DANGER and int(now * 4) % 2:  # 위험이면 깜박임
                color = tuple(int(c * 0.55) for c in color)
        pygame.draw.rect(self.surf, color, (0, 0, W, top_h))
        dark = (20, 20, 20) if color == LEVEL_COLOR[WARNING] else (255, 255, 255)
        self.text(title, self.f_big, dark, (int(W * 0.03), top_h // 2), "midleft")
        self.text(sub, self.f_mid, dark, (W - int(W * 0.03), top_h // 2), "midright")

        # 레이더 빔 화면 (왼쪽)
        view = pygame.Rect(0, top_h, int(W * 0.64), H - top_h)
        self.draw_radar(view, targets, frame_age)

        # 오른쪽 패널
        panel = pygame.Rect(view.right, top_h, W - view.right, H - top_h)
        self.draw_panel(panel, st, targets, history, frame_age)

    def draw_radar(self, view, targets, frame_age):
        # 도로 위에서 내려다본 모습 : 레이더(내 차)는 위쪽 꼭짓점, 뒤에서 오는 차량은 아래에서 다가옴
        th = max(20, int(view.height * 0.075))             # 감지 차량 아이콘 길이/폭
        tw = max(11, int(th * 0.55))
        me_label = self.f_tiny.render("me", True, ROAD)
        car_w, car_h = me_label.get_width() + 16, me_label.get_height() + 8  # 내 차 (글씨 상자)
        top = view.top + 8 + car_h + 6                     # 빔 꼭짓점 (내 차 바로 아래)
        L = view.bottom - 24 - top                         # 꼭짓점 ~ MAX_DIST 까지 길이(px)
        cx = view.centerx
        base_hw = view.width * 0.46                        # MAX_DIST 에서 빔 반폭(px)
        kx = view.width / 2 * LANE_SCREEN / (LANE_W / 2)   # 옆 거리 1m 당 px (차로선이 화면 반폭의 LANE_SCREEN 위치)

        def y_of(forward):
            f = min(max(forward, 0), MAX_DIST) / MAX_DIST
            return top + L * f ** Y_POWER                  # 가까운 쪽을 조금 넓게

        def hw_of(y):
            return base_hw * (y - top) / L                 # 그 높이에서 빔 반폭

        pygame.draw.rect(self.surf, ROAD, view)

        # 차로 점선 (빔보다 먼저 그려서 빔 아래로 비치게)
        dash, gap = max(14, L // 16), max(14, L // 16)
        for side in (-1, 1):
            x = cx + side * LANE_W / 2 * kx
            for y in range(view.top, view.bottom, dash + gap):
                pygame.draw.rect(self.surf, LANE, (x - 4, y, 8, dash))

        # 빔 (아래로 갈수록 흐려짐) - 크기가 바뀔 때만 다시 만듦
        key = (view.size, top)
        if getattr(self, "_beam_key", None) != key:
            beam = pygame.Surface(view.size, pygame.SRCALPHA)
            for y in range(top, view.bottom):
                f = (y - top) / L
                alpha = int(190 * max(0.0, 1 - max(0.0, (f - 0.62) / 0.38)) ** 1.5)  # 62% 부터 흐려짐
                hw = hw_of(y)
                pygame.draw.line(beam, (*BEAM, alpha), (cx - hw - view.left, y - view.top), (cx + hw - view.left, y - view.top))
            apex, hw = (cx - view.left, top - view.top), hw_of(view.bottom)
            pygame.draw.line(beam, (*BEAM_EDGE, 230), apex, (cx - hw - view.left, view.height), 3)
            pygame.draw.line(beam, (*BEAM_EDGE, 230), apex, (cx + hw - view.left, view.height), 3)
            self._beam, self._beam_key = beam, key
        self.surf.blit(self._beam, view.topleft)

        # 거리 눈금 (위험/경고 거리는 그 색으로). 글자는 차량 위에 보이도록 마지막에 씀
        marks = []
        for d in sorted({self.args.danger, self.args.warning, *MARKS}):
            y = y_of(d)
            hw = hw_of(y)
            color = LEVEL_COLOR[DANGER] if d == self.args.danger else LEVEL_COLOR[WARNING] if d == self.args.warning else MARK
            pygame.draw.line(self.surf, color, (cx - hw, y), (cx + hw, y), 2)
            marks.append((f"{d}m", color, cx + hw - 8, y - 2))  # 빔 안쪽 오른쪽 끝, 선 바로 위

        side_l, side_r = ("오른쪽", "왼쪽") if self.args.mirror else ("왼쪽", "오른쪽")
        self.text(side_l, self.f_small, SUB, (view.left + 14, view.top + 10))
        self.text(side_r, self.f_small, SUB, (view.right - 14, view.top + 10), "topright")

        # 내 차 (레이더)
        me = pygame.Rect(cx - car_w // 2, top - car_h - 4, car_w, car_h)
        pygame.draw.rect(self.surf, TEXT, me, border_radius=5)
        self.surf.blit(me_label, me_label.get_rect(center=me.center))

        # 타깃 : 옆 거리(m)로 차로 위치를 정함 -> 옆 차로 차량은 거리와 상관없이 그 차로에 보임
        stale = frame_age is None or frame_age > STALE_SEC
        for t in sorted(targets, key=lambda t: -t["dist"]):
            lv, _, _ = judge([t], self.args)
            color = LEVEL_COLOR[lv] if t["dir"] == 1 and t["speed"] > 0 else RECEDING
            if stale:
                color = tuple(c // 2 for c in color)
            a = math.radians(-t["angle"] if self.args.mirror else t["angle"])
            x = cx + t["dist"] * math.sin(a) * kx
            x = min(max(x, view.left + tw), view.right - tw)  # 화면 밖이면 가장자리에
            y = y_of(t["dist"] * math.cos(a))
            r = pygame.Rect(0, 0, tw, th)
            r.center = (int(x), int(y))
            draw_car(self.surf, r, color, front_up=t["dir"] == 1)  # 다가오면 앞이 위(내 쪽)
            label = self.f_tiny.render(f"{t['dist']}m {t['speed']}km/h", True, TEXT)
            lr = label.get_rect(midtop=(r.centerx, r.bottom + 2))
            lr.clamp_ip(view)  # 화면 밖으로 안 나가게
            self.surf.blit(label, lr)

        for s, color, x, y in marks:
            self.text(s, self.f_tiny, color, (x, y), "bottomright")

    def draw_panel(self, panel, st, targets, history, frame_age):
        pygame.draw.rect(self.surf, PANEL, panel)
        x, y = panel.left + 18, panel.top + 14
        lh = self.f_small.get_linesize()

        if not self.args.no_lora:
            y = self.draw_env(panel, st, x, y)

        self.text("타깃", self.f_mid, TEXT, (x, y))
        y += self.f_mid.get_linesize() + 4
        if not targets:
            self.text("없음", self.f_small, SUB, (x, y))
            y += lh
        for t in sorted(targets, key=lambda t: t["dist"])[:5]:
            approaching = t["dir"] == 1 and t["speed"] > 0
            lv, _, _ = judge([t], self.args)
            color = LEVEL_COLOR[lv] if approaching else RECEDING
            pygame.draw.circle(self.surf, color, (x + 7, y + lh // 2), 7)
            side = "좌" if t["angle"] < 0 else "우" if t["angle"] > 0 else "정"
            self.text(f"{t['dist']:3d}m  {t['speed']:3d}km/h  {side}{abs(t['angle'])}°  {'접근' if approaching else '멀어짐'}",
                      self.f_small, TEXT, (x + 22, y))
            y += lh

        y += lh // 2
        self.text("경고 기록", self.f_mid, TEXT, (x, y))
        y += self.f_mid.get_linesize() + 4
        for ts, old, new, desc in history:
            self.text(f"{ts}  {LEVEL_TEXT[old]} → {LEVEL_TEXT[new]}  {desc}", self.f_tiny, LEVEL_COLOR[new], (x, y))
            y += self.f_tiny.get_linesize()

        # 아래쪽 상태
        count_text = f"수신 {st.rx}  손실 {st.lost}" if self.args.ble or self.args.demo else f"서비스 수신 {st.rx}"
        lines = [st.link, count_text]
        if not self.args.no_lora:
            lines.append(st.db_link or st.lora_link)
        if frame_age is not None:
            lines.append(f"마지막 프레임 {frame_age:.1f}초 전")
        lines.append("ESC 종료 · F 전체 화면")
        yb = panel.bottom - 12
        for s in reversed(lines):
            r = self.text(s, self.f_tiny, SUB, (x, yb), "bottomleft")
            yb = r.top - 2

    def draw_env(self, panel, st, x, y):
        """실내 환경 상자 (STM32 -> LoRa). 다음 내용을 그릴 y 를 돌려줌"""
        env = st.env
        age = time.monotonic() - env["time"] if env else None
        fresh = age is not None and age <= ENV_STALE_SEC
        box = pygame.Rect(panel.left + 10, y - 4, panel.width - 20, int(self.f_mid.get_linesize() * 2.4 + self.f_tiny.get_linesize()))
        pygame.draw.rect(self.surf, BG, box, border_radius=8)
        pygame.draw.rect(self.surf, ENV_EDGE if fresh else GRID, box, 2, border_radius=8)
        r = self.text("실내 환경", self.f_small, SUB, (x, y))
        self.text("LoRa · STM32", self.f_tiny, SUB, (box.right - 12, r.centery), "midright")
        y = r.bottom + 2
        if env is None:
            self.text("수신 대기", self.f_mid, OFFLINE, (x, y))
            y += self.f_mid.get_linesize()
            self.text(st.lora_link, self.f_tiny, SUB, (x, y))
        else:
            color = TEXT if fresh else OFFLINE
            r = self.text(f"{env['temp']:.1f}°C", self.f_mid, ENV_TEMP if fresh else OFFLINE, (x, y))
            r = self.text(f"습도 {env['humi']}%", self.f_mid, color, (r.right + 16, y))
            self.text(f"밝기 {env['light']}%", self.f_mid, color, (r.right + 16, y))
            y += self.f_mid.get_linesize()
            when = f"{age:.0f}초 전" if fresh else f"{age:.0f}초 동안 수신 없음"
            self.text(f"{when}  ·  RSSI {env['rssi']}dBm  SNR {env['snr']}  ·  손실 {st.lora_lost}",
                      self.f_tiny, SUB if fresh else LEVEL_COLOR[WARNING], (x, y))
        return box.bottom + 14


def main():
    p = argparse.ArgumentParser(description="LD2451 후방 감지 레이더 화면")
    p.add_argument("--name", default="LJH_RADAR", help="ESP32 BLE 이름")
    p.add_argument("--api", default=DEFAULT_API, help="Argos receiver latest endpoint")
    p.add_argument("--ble", action="store_true", help="direct BLE; stop argos-rear-radar.service first")
    p.add_argument("--danger", type=int, default=10, help="DANGER 거리(m)")
    p.add_argument("--warning", type=int, default=30, help="WARNING 거리(m)")
    p.add_argument("--danger-ttc", type=float, default=2.0, help="DANGER 도달 시간(초)")
    p.add_argument("--warning-ttc", type=float, default=4.0, help="WARNING 도달 시간(초)")
    p.add_argument("--fullscreen", action="store_true", help="전체 화면")
    p.add_argument("--size", default="1024x600", help="창 크기 (예: 800x480)")
    p.add_argument("--demo", action="store_true", help="ESP32 없이 가짜 차량으로 화면 확인")
    p.add_argument("--mirror", action="store_true", help="화면 좌우 뒤집기 (실제 왼쪽 차량이 오른쪽에 보이면)")
    p.add_argument("--shot", help="--shot-sec 초 동안 그린 뒤 이 파일(PNG)로 저장하고 종료 (화면 확인용)")
    p.add_argument("--shot-sec", type=float, default=4, help="--shot 저장 시점(초)")
    p.add_argument("--lora", dest="no_lora", action="store_false", help="LoRa 실내 환경 수신 켜기")
    p.add_argument("--no-lora", dest="no_lora", action="store_true", help="LoRa 실내 환경 수신 끄기 (기본)")
    p.add_argument("--lora-port", default="/dev/serial0", help="RYLR896 시리얼 포트")
    p.add_argument("--db", dest="no_db", action="store_false", help="LoRa 값을 iot_server 로 전달")
    p.add_argument("--no-db", dest="no_db", action="store_true", help="DB 전달 끄기 (기본)")
    p.add_argument("--server", default="127.0.0.1:5000", help="iot_server 주소:포트")
    p.add_argument("--server-id", default="LJH_ESP", help="iot_server 로그인 ID (idpasswd.txt)")
    p.add_argument("--server-pw", default=os.environ.get("ARGOS_IOT_SERVER_PASSWORD", ""), help="iot_server 로그인 비밀번호")
    p.add_argument("--sql-id", default="LJH_SQL", help="DB 에 저장하는 dht_sql_client ID")
    p.set_defaults(no_lora=True, no_db=True)
    args = p.parse_args()
    if not args.no_db and (args.no_lora or not args.server_pw):
        p.error("--db requires --lora and ARGOS_IOT_SERVER_PASSWORD (or --server-pw)")
    args.size = tuple(int(v) for v in args.size.lower().split("x"))

    state = State()
    if args.demo:
        ble = threading.Thread(target=demo_loop, args=(state, args), daemon=True)
    elif args.ble:
        ble = threading.Thread(target=lambda: asyncio.run(ble_loop(state, args)), daemon=True)
    else:
        ble = threading.Thread(target=api_loop, args=(state, args), daemon=True)
    ble.start()
    if not args.no_lora and not args.demo:
        threading.Thread(target=lora_loop, args=(state, args), daemon=True).start()

    pygame.init()
    pygame.display.set_caption("Argos 후방 레이더")
    # Ctrl+C / kill 로 꺼도 창을 닫을 때처럼 BLE 연결을 끊고 끝나도록
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: pygame.event.post(pygame.event.Event(pygame.QUIT)))
    pygame.mouse.set_visible(not args.fullscreen)
    screen = Screen(args)
    clock = pygame.time.Clock()
    start = time.monotonic()
    running = True
    while running:
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                running = False
            elif e.type == pygame.KEYDOWN and e.key in (pygame.K_ESCAPE, pygame.K_q):
                running = False
            elif e.type == pygame.KEYDOWN and e.key == pygame.K_f:
                screen.fullscreen = not screen.fullscreen
                pygame.mouse.set_visible(not screen.fullscreen)
                screen.open_window()
            elif e.type == pygame.VIDEORESIZE:
                screen.make_fonts()
        screen.draw(state)
        pygame.display.flip()
        if args.shot and time.monotonic() - start > args.shot_sec:
            pygame.image.save(screen.surf, args.shot)
            running = False
        clock.tick(30)
    pygame.quit()

    # BLE 연결을 끊고 종료 (안 끊으면 파이 블루투스에 연결이 남아 ESP32 가 광고를 멈추고, 다음 실행 때 못 찾음)
    state.stop = True
    if not args.demo:
        ble.join(timeout=3)


if __name__ == "__main__":
    main()
