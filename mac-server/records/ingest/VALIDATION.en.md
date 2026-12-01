# Validation — 2026-10-08 (Asia/Seoul)

[한국어](VALIDATION.md) · **English**

- All 13 unittest cases passed, including the PostgreSQL and JetStream tests
  (no skipped cases in the full run; 7.492 seconds).
- Tests used a unique temporary PostgreSQL database in the existing container
  and an isolated NATS 2.12 JetStream broker on loopback port 14222.
- Verified missing versus explicit-zero fields, original payload retention,
  double-precision UTC seconds, PostGIS null/zero-coordinate handling,
  malformed wire input, nested proto2 required fields, and invalid floats.
- Verified concurrent duplicate inserts, session ownership conflicts,
  unregistered users, and full transaction rollback on an injected SQL error.
- Verified delayed JetStream redelivery after an injected database outage,
  terminal handling of malformed data, and durable offline resume.
- Applied setup.sql and gps_ingest.sql to the existing `argos` database and
  started the Docker Compose broker and receiver. PostgreSQL connectivity was
  checked from the receiver container.
- Published the same synthetic protobuf twice through the deployed broker:
  both deliveries were acknowledged, exactly one point was stored, and absent
  position/time stayed NULL. Removed only those synthetic database records and
  the two test stream messages afterward.
- Temporary test databases and the isolated test broker were removed.

The actual source device has not yet published to this receiver. The source's
LAN connection, subject, schema_version value, and real nanopb-produced payload
remain to be verified together. Current defaults are documented in README.md.
