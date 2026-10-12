# Deployments

Only the current record is kept here:

- [pi2305-20261012](pi2305-20261012/README.md): the prepared Pi 5 with no
  sensors or rider.

The 2026-10-11 deployment records moved to
[../records/deployments/](../records/deployments/README.md); they are history
and their scripts must not be rerun. Their recovery archives are in
[../backups/](../backups/README.md).

To deploy a Pi today: pull `argos-pi` `main` on the Pi, run `make -C src`, and
restart `argos-jetstream.service`. See [AGENTS.md](../../AGENTS.md) and
[RASPI.md](../../RASPI.md).
