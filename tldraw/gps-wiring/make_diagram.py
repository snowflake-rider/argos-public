from pathlib import Path
from html import escape as E

out=Path(__file__).parent
s=[]
def rect(x,y,w,h,fill='#ffffff',stroke='#d6dce5',r=18):
    s.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{stroke}" stroke-width="2"/>')
def text(x,y,t,size=24,weight=400,color='#263345'):
    s.append(f'<text x="{x}" y="{y}" font-family="Arial, Helvetica, sans-serif" font-size="{size}" font-weight="{weight}" fill="{color}">{E(t)}</text>')
def lines(x,y,ts,size=23,gap=32,**kw):
    for i,t in enumerate(ts):text(x,y+i*gap,t,size,**kw)
def wire(y,color,reverse=False,dashed=False):
    x1,x2=(940,710) if reverse else (710,940)
    dash='stroke-dasharray="10 8"' if dashed else ''
    marker=f'marker-end="url(#{"blue" if reverse else "green"})"'
    s.append(f'<line x1="{x1}" y1="{y}" x2="{x2}" y2="{y}" stroke="{color}" stroke-width="4" {dash} {marker}/>')
def card(y,letter,title,subtitle,destination,rx,tx,note1,note2,chip,active=False):
    rect(44,y,1512,328,'#f1faf5' if active else '#ffffff','#6bb58c' if active else '#d6dce5')
    rect(68,y+24,72,48,'#176442' if active else '#e9eef5','none',12)
    text(89,y+58,letter,28,700,'#ffffff' if active else '#263345')
    text(160,y+58,title,30,700)
    text(70,y+108,subtitle,22,400,'#556575')
    rect(70,y+137,362,54,'#dff2e6' if active else '#edf1f7','none',10)
    text(86,y+173,chip,22,700,'#176442' if active else '#45566c')
    text(480,y+47,'GPS BOARD',21,700,'#556575')
    text(972,y+47,destination,21,700,'#556575')
    text(480,y+97,'TX / TXD',26,700);text(972,y+97,rx,25,700);wire(y+90,'#25804f')
    text(480,y+155,'RX / RXD',26,700);text(972,y+155,tx,25,700);wire(y+148,'#486bc8',True,True)
    text(752,y+176,'optional',17,400,'#486bc8')
    text(480,y+216,'GND',26,700);text(972,y+216,'GND • common ground',25,700)
    s.append(f'<line x1="710" y1="{y+208}" x2="940" y2="{y+208}" stroke="#263345" stroke-width="4"/>')
    text(70,y+269,note1,22)
    text(70,y+303,note2,22)

s.append('<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="1810" viewBox="0 0 1600 1810">')
s.append('<title>GPS wiring options for rider1 Raspberry Pi 5</title>')
s.append('<desc>Proposed wiring options. A: GPS UART2 TX to Pi GPIO5 RX2 physical pin 29; optional Pi GPIO4 TX2 physical pin 7 to GPS RX; GPS ground to Pi physical pin 6. Keep existing LoRa UART0. B: GPS UART0 TX to Pi GPIO15 RX0 physical pin 10; optional Pi GPIO14 TX0 physical pin 8 to GPS RX; common ground. First move or disconnect LoRa. C: GPS TX to 3.3 volt USB UART adapter RX; optional adapter TX to GPS RX; common ground. GPS power supply and header order must be verified. PPS optional. Diagram only; no Pi configuration changed.</desc>')
s.append('<defs><marker id="green" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto"><path d="M0 0 L10 5 L0 10 Z" fill="#25804f"/></marker><marker id="blue" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto"><path d="M0 0 L10 5 L0 10 Z" fill="#486bc8"/></marker></defs>')
s.append('<rect width="1600" height="1810" fill="#f5f7fb"/>')
text(44,65,'GPS wiring options',46,700)
text(44,108,'Rider1 / pi0805 • Raspberry Pi 5 • u-blox GPS • GPSD',26,400,'#556575')
rect(44,136,1512,90,'#eaf0fb','#c2cee4',12)
text(66,170,'OBSERVED ON PI0805 · 10 OCT 2026',19,700,'#345784')
text(66,204,'LoRa owns UART0 (GPIO14/15). GPIO4/5 have no active function. GPS USB is not detected.',24)

card(246,'A','Dedicated UART2','Preserve the current LoRa UART.','RASPBERRY PI 5','GPIO5 / RX2 • pin 29','GPIO4 / TX2 • pin 7',
     'Ground: GPS GND → Pi physical pin 6. Enable dtoverlay=uart2-pi5 before using these pins.',
     'Expected serial device: /dev/ttyAMA2; verify after reboot. GPIO4/5 physical wiring must be checked.',
     'Recommended GPIO option',True)
card(594,'B','Reassign UART0','Matches the earlier GPS + LoRa plan.','RASPBERRY PI 5','GPIO15 / RX0 • pin 10','GPIO14 / TX0 • pin 8',
     'Ground: GPS GND → Pi physical pin 6. UART0 is enabled, but LoRa currently owns /dev/ttyAMA0.',
     'Move LoRa to UART2 (Pi pin 7 TX2 → LoRa RX; LoRa TX → Pi pin 29 RX2), or disconnect it first.',
     'Requires LoRa migration')
card(942,'C','USB UART bridge','Use the GPS board’s UART pins.','3.3 V TTL USB ADAPTER','RX / RXD','TX / TXD',
     'Adapter USB → Pi USB-A. Choose 3.3 V TTL logic; do not use an RS-232 or 5 V logic adapter.',
     'GPSD uses the adapter’s verified /dev/serial/by-id/ path. Existing Pi GPIO UART wiring stays in place.',
     'Requires extra hardware')

rect(44,1290,1512,214,'#fff8e7','#dcc790',14)
text(66,1330,'POWER, SIGNALS & PPS',25,700,'#6a4d14')
lines(66,1368,[
    'Power off before changing wiring. Follow the GPS PCB’s signal labels; header order is not verified.',
    'GPS supply voltage depends on the breakout board. With GPS powered by USB, leave GPS VCC open.',
    'For option C, also leave adapter VCC open when USB already powers the GPS. Always share ground.',
    'Pi RX/TX use 3.3 V logic. PPS is optional for position data; leave PPS open for these options.'
],22,32)
rect(44,1526,1512,186,'#eaf3f7','#c4d9e2',14)
text(66,1567,'GPSD CONFIGURATION PLAN',25,700,'#254f63')
lines(66,1607,[
    'GPS UART → verified serial device → GPSD on 127.0.0.1:2947 → Argos recorder.',
    'Set the GPSD input path and Argos --gpsd-device filter to the same device; match the receiver baud rate.',
    'Use one reader per port, keep GPSD read-only (-b), and keep serial login disabled on the selected UART.'
],22,32)
text(44,1750,'Native USB remains an option with a working data cable. These UART plans require physical rewiring.',20,700)
text(44,1784,'Proposed, not hardware-tested • Diagram only; Pi configuration unchanged • All “pin” numbers are physical header positions.',18,400,'#556575')
s.append('</svg>')
(out/'gps-wiring-options.svg').write_text('\n'.join(s))
(out/'README.md').write_text('''# GPS wiring options — pi0805

Added to the existing GPIO tldraw board on 2026-10-10.

- **A: UART2** — GPS TX → GPIO5 / physical pin 29; optional GPS RX ← GPIO4 / physical pin 7; GPS GND → physical pin 6. `dtoverlay=uart2-pi5`; expected `/dev/ttyAMA2`, verify after reboot. Preserves current LoRa UART0. GPIO4/5 were unconfigured in the live Pi inspection; physical wiring remains unverified.
- **B: UART0** — GPS TX → GPIO15 / physical pin 10; optional GPS RX ← GPIO14 / physical pin 8; common GND. Current UART0 belongs to LoRa. Move LoRa to UART2 and update its service, or disconnect it before GPSD owns UART0.
- **C: USB-to-UART** — GPS TX → adapter RX; optional GPS RX ← adapter TX; common GND; adapter USB → Pi. Use a 3.3 V TTL adapter, not RS-232/5 V signaling. Discover its persistent `/dev/serial/by-id/` path.

GPS module header order and breakout supply voltage are unverified. Use printed signal labels. Power off before rewiring. If USB powers the GPS, leave GPS VCC and adapter VCC disconnected. PPS is optional for position data. All options remain proposed and untested; no Pi configuration was changed.

For GPSD, change the daemon input and recorder `--gpsd-device` filter, verify baud/device path and keep one reader per port. Preserve read-only mode. Native GPS USB is still possible with a working data connection.

## Sources

- [Raspberry Pi firmware overlay definitions](https://github.com/raspberrypi/firmware/blob/master/boot/overlays/README): uart0-pi5 and uart2-pi5; also verified from `/boot/firmware/overlays/README` on pi0805.
- [Raspberry Pi GPIO hardware](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html)
- [u-blox NEO-8Q / NEO-M8 integration manual](https://content.u-blox.com/sites/default/files/NEO-8Q-NEO-M8-FW3_HIM_UBX-15029985.pdf)
- [GPSD manual](https://gpsd.io/gpsd.html)

Regenerate the SVG with `python3 make_diagram.py` from this directory or any working directory.
''')
print(out/'gps-wiring-options.svg')
