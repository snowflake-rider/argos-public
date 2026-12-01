# Deployments

[한국어](README.md) · **English**

Only the current record is kept here:

- [pi2305-20261012](pi2305-20261012/README.en.md): the initial Pi 5 preparation with no
  sensors or rider.

The 2026-10-11 deployment records moved to
[../../docs/records/deployments/](../../docs/records/deployments/README.en.md); they are history
and their scripts must not be rerun. Their recovery archives are in
[../backups/](../backups/README.md).

To deploy a Pi today: pull `argos-pi` `main` on the Pi, run `make -C src`, and
restart `argos-jetstream.service`. See [AGENTS.md](../../AGENTS.md) and
[RASPI.md](../../docs/hardware/RASPI.en.md).

Rider 2 replacement and activation later on 2026-10-12:
[pi2305 replacement record](../../docs/records/deployments/pi2305-rider2-20261012/).
