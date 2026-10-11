#!/usr/bin/env python3
# TFT 용 한글/영문 비트맵 폰트 생성 -> Core/Src/font_kr.c
# 실행 : python tools/make_font.py <폰트.ttf> [--preview 미리보기.png]
#        (Pillow 필요 : pip install pillow)
# 폰트 : 나눔고딕 Bold (SIL Open Font License, tools/OFL.txt) 권장
#        https://github.com/google/fonts/raw/main/ofl/nanumgothic/NanumGothic-Bold.ttf
#
# 만드는 글자
#   반각 12x24 : ASCII 0x20~0x7E (95자)
#   전각 24x24 : KS X 1001 한글 2350자 + EXTRA 의 기호
# 저장 형식 : 1비트, 가로줄 단위, 왼쪽 픽셀이 MSB (반각 1줄 2바이트, 전각 1줄 3바이트)
import argparse
import os

from PIL import Image, ImageDraw, ImageFont

H = 24          # 글자 높이(px)
HALF_W = 12     # 반각(ASCII) 폭
FULL_W = 24     # 전각(한글) 폭
SIZE = 21       # 폰트 크기(px) - 24px 칸 안에 위아래가 잘리지 않는 크기
EXTRA = "°·℃→←↑↓"   # 한글 외에 넣을 전각 기호

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def ksx1001_hangul():
    out = []
    for hi in range(0xB0, 0xC9):
        for lo in range(0xA1, 0xFF):
            out.append(bytes([hi, lo]).decode("euc-kr"))
    return out


def render(font, ch, w, baseline):
    img = Image.new("1", (w, H), 0)
    d = ImageDraw.Draw(img)
    adv = font.getlength(ch)
    d.text(((w - adv) / 2, baseline), ch, font=font, fill=1, anchor="ls")
    return img


def pack(img, w):
    nb = (w + 7) // 8
    px = img.load()
    out = bytearray()
    for y in range(H):
        for b in range(nb):
            v = 0
            for bit in range(8):
                x = b * 8 + bit
                if x < w and px[x, y]:
                    v |= 0x80 >> bit
            out.append(v)
    return out


def c_bytes(data, per_line):
    lines = []
    for i in range(0, len(data), per_line):
        lines.append("\t{" + ",".join(f"0x{b:02X}" for b in data[i:i + per_line]) + "},")
    return "\n".join(lines)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("ttf")
    p.add_argument("--preview", help="미리보기 PNG 경로")
    args = p.parse_args()

    font = ImageFont.truetype(args.ttf, SIZE)
    ascent, descent = font.getmetrics()
    baseline = (H - (ascent + descent)) // 2 + ascent   # 위아래 여백을 같게

    ascii_chars = [chr(c) for c in range(0x20, 0x7F)]
    full_chars = sorted(set(ksx1001_hangul()) | set(EXTRA), key=ord)

    half = bytearray()
    for ch in ascii_chars:
        half += pack(render(font, ch, HALF_W, baseline), HALF_W)
    full = bytearray()
    for ch in full_chars:
        full += pack(render(font, ch, FULL_W, baseline), FULL_W)

    src = os.path.join(ROOT, "Core", "Src", "font_kr.c")
    with open(src, "w", encoding="utf-8", newline="\n") as f:
        f.write("// tools/make_font.py 로 자동 생성 - 직접 고치지 말 것\n")
        f.write(f"// 폰트 : {os.path.basename(args.ttf)} {SIZE}px, 반각 {HALF_W}x{H} {len(ascii_chars)}자, "
                f"전각 {FULL_W}x{H} {len(full_chars)}자\n")
        f.write('#include "font_kr.h"\n\n')
        f.write(f"const uint8_t font_half[{len(ascii_chars)}][{len(half) // len(ascii_chars)}] = {{\n")
        f.write(c_bytes(half, len(half) // len(ascii_chars)) + "\n};\n\n")
        f.write(f"const uint16_t font_full_n = {len(full_chars)};\n\n")
        f.write(f"const uint16_t font_full_code[{len(full_chars)}] = {{\n")
        codes = [ord(c) for c in full_chars]
        for i in range(0, len(codes), 16):
            f.write("\t" + ",".join(f"0x{c:04X}" for c in codes[i:i + 16]) + ",\n")
        f.write("};\n\n")
        per = len(full) // len(full_chars)
        f.write(f"const uint8_t font_full[{len(full_chars)}][{per}] = {{\n")
        f.write(c_bytes(full, per) + "\n};\n")
    print(f"{src} : 반각 {len(ascii_chars)}자, 전각 {len(full_chars)}자, {len(half) + len(full) + len(codes) * 2} bytes")

    if args.preview:
        text = ["서울특별시 중구 세종대로 110", "경기도 성남시 분당구 판교역로 166", "25.3°C 습도 61% 밝기 75%  WiFi OK"]
        img = Image.new("1", (320, H * len(text)), 0)
        for row, s in enumerate(text):
            x = 0
            for ch in s:
                w = HALF_W if ord(ch) < 0x80 else FULL_W
                if x + w > 320:
                    break
                img.paste(render(font, ch, w, baseline), (x, row * H))
                x += w
        img.convert("L").resize((640, H * len(text) * 2), Image.NEAREST).save(args.preview)


if __name__ == "__main__":
    main()
