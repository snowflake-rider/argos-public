# Argos Pi 5 LoRa

RYLR896 on `/dev/ttyAMA0`, UART 115200 baud / 8N1. Install `python3-serial` if needed (already present on pi0805).

The script checks these settings at startup and changes only mismatches:

| Setting | Pi 5 | STM32 peer |
| --- | --- | --- |
| Address | 2 | 1 |
| Network ID | 6 | 6 |
| Band | 920900000 Hz | 920900000 Hz |
| Parameters | 9,7,1,4 | 9,7,1,4 |
| Mode | 0 (send and receive) | 0 (send and receive) |

Encryption is not changed by the script. Both modules must use compatible encryption settings. Radio frequency/power operation must follow the rules applicable to the deployment.

## Receive

```bash
cd /home/pi/argos-pi/lora
python3 lora_uart.py
```

Use `--duration 30` for a 30-second receive window. Stop with Ctrl+C. Do not run multiple programs on this UART simultaneously.

`D,sequence,temperature,humidity,brightness` sensor messages are printed as JSON with sender address, RSSI, SNR and UTC reception time. `snr_reported` preserves the module's reported integer without assuming its unit scaling. Other messages retain their raw payload. Payload byte length is respected, including embedded commas.

## Send to STM32 address 1

```bash
python3 lora_uart.py --send 'HELLO' --to 1 --duration 10
```

The script calculates the byte length automatically, sends once, then listens. Replace HELLO with a message supported by the STM32 firmware. A module `+OK` confirms local command completion, not delivery to the STM32. Application acknowledgment/retry behavior requires a protocol implemented at both ends.

`--no-config` skips configuration checks. UART baud rates are local host-to-module settings and need not match across the radio link.
