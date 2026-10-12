# GPIO configuration

Project wiring reference for the Raspberry Pi and ESP32-C3 SuperMini.
Keep this document up to date when wiring or pin assignments change.

## Pin numbering and serial signals

- Raspberry Pi GPIO numbers use **BCM numbering**. Physical pin numbers refer
  to positions on the Raspberry Pi header.
- ESP32-C3 GPIO numbers and printed board labels are listed separately.
- **TX** and **RX** refer to the module: TX sends data to the controller;
  RX receives data from the controller.
- Power and ground connections are listed alongside GPIO connections.

## Raspberry Pi

### GPS — u-blox NEO

| GPS module pin | Raspberry Pi connection | Physical pin |
| --- | --- | --- |
| VCC | 3.3 V | 1 |
| GND | GND | 6 |
| TX | GPIO 5 | 29 |
| RX (optional) | GPIO 4 | 7 |

### LoRa — REYAX RXYLR896

| LoRa module pin | Raspberry Pi connection | Physical pin |
| --- | --- | --- |
| VCC (VDD) | 3.3 V | 17 |
| RX | GPIO 14 | 8 |
| TX | GPIO 15 | 10 |
| GND | GND | 9 |

### UWB

The UWB module connects to the Raspberry Pi over **USB**.

## ESP32-C3 SuperMini

### LD2451

| LD2451 module pin | ESP32-C3 connection | Board label | Signal direction |
| --- | --- | --- | --- |
| VCC | 5 V | `5V` | Power |
| GND | GND | `GND` | Ground |
| TX | GPIO 4 | `4` | LD2451 → ESP32-C3 (ESP32 receives) |
| RX | GPIO 5 | `5` | ESP32-C3 → LD2451 (ESP32 transmits) |
