# GPS wiring options — pi0805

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
