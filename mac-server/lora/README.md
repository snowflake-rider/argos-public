# Paired LoRa GPS exchange (retired helper)

LoRa runs inside `argos-sensor-stream` (`argos-jetstream.service`) on both Pis.
See [argos-pi/docs/LORA.md](../../argos-pi/docs/LORA.md) for how it works and
[RASPI.md](../../RASPI.md) for the UARTs, addresses and radio settings.

The deployment helper `deploy.py` and its host tests were removed on
2026-10-12. They installed the separate `argos-lora.service` from `argos-pi/lora/`,
which no longer exists. There is nothing to deploy from this folder: pull
`argos-pi` `main` on the Pi, run `make -C src` and restart
`argos-jetstream.service`. The stream applies the radio settings and the key at
each start.

The private pair key stays under `~/.config/argos/lora-pair.key` on the Mac and
`~/.config/argos-lora/pair.key` on each Pi; the stream also reads
`~/.config/argos-lora/device.env`. Never print or commit the key.

## Verification

```sh
mac-server/argosctl/argosctl --host pi0805 sensors latest lora --json
mac-server/argosctl/argosctl --host pi2304 sensors latest lora --json
make -C argos-pi/src test
```

## Kept records

`validation-pi0805.json`, `validation-pi2304.json` and
`validation-host-runtime.json` are evidence from 2026-10-11, taken with the
former separate service. The 2026-10-11 release under
[paired-release-20261011](../deployments/paired-release-20261011/) is a
historical record; do not rerun it. A copy of the removed helper is in
`mac-server/backups/pi-retired-services-20261012/`.
