#!/usr/bin/env python3
"""Install Noto Sans KR for the current Linux user; no root or webfont request."""
from hashlib import sha256
from pathlib import Path
import subprocess
from urllib.request import urlopen

EXPECTED = '194018e6b2b293a7964f037b25c0249ce1418bc9ab3c971060a03aa57861e252'
BASE = 'https://raw.githubusercontent.com/google/fonts/main/ofl/notosanskr/'
font_dir = Path.home() / '.local/share/fonts/argos'
with urlopen(BASE + 'NotoSansKR%5Bwght%5D.ttf', timeout=60) as response:
    font = response.read()
if sha256(font).hexdigest() != EXPECTED:
    raise SystemExit('Upstream font changed. Review the new version before updating the checksum.')
with urlopen(BASE + 'OFL.txt', timeout=30) as response:
    license_text = response.read()
font_dir.mkdir(parents=True, exist_ok=True)
(font_dir / 'NotoSansKR[wght].ttf').write_bytes(font)
(font_dir / 'OFL.txt').write_bytes(license_text)
subprocess.run(['fc-cache', '-f', str(font_dir)], check=True)
subprocess.run(['fc-match', ':lang=ko'], check=True)
