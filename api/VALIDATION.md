# Latest GPS endpoint — 2026-10-11 (Asia/Seoul)

- Restored the original API source into this workspace, confirming the starting
  runtime files matched the running image, then added `/v1/gps/latest?user_id=N`.
- All 17 tests passed: ten HTTP boundary tests and seven integration tests in a
  disposable database using the real schemas, app views, and Timescale migration.
  Test databases were removed afterwards.
- Verified actual `argos_api_reader` reads for both users. User 1 returned the
  last demo point in `session1`, batch `84851`, recorded at
  `2026-10-09T20:30:00Z`, correctly stale. User 2 returned `point: null`.
- Built and deployed the API and Tailscale overlay from the restored workspace.
  Docker health checks passed. The previous image remains available as
  `argos-api-api:before-latest-20261011`.
- Both authenticated public HTTPS URLs returned HTTP 200 through the public
  ingress, with certificate verification enabled. The first check just after
  the Tailscale restart timed out; the subsequent direct public-ingress check
  succeeded for both users. Unauthenticated requests still return 401.
- At this validation, the connected STM32 consumed these results via the local
  TCP bridge. That bridge was subsequently retired; its hardware captures are
  preserved in the recovery archive listed in [STM32 operations](../../STM32.md).
- No production GPS data or database schema was changed by the endpoint work.

# Historical validation — 2026-10-08 (Asia/Seoul)

- Nine automated tests passed, including five PostgreSQL integration tests in
  a uniquely named disposable database using the real setup/ingestion schemas.
  The disposable database was removed afterward.
- Covered authentication, read-only HTTP methods, query/cursor validation,
  session filters, pagination across null fixes and fractional/leap seconds,
  newly inserted batches after a cursor, unknown sessions, SQL injection input,
  sanitized database failures, and rollback/reuse after a rejected write.
- The actual reader login was denied DELETE, UPDATE, CREATE TABLE, and reading
  raw batch payloads even after disabling default transaction read-only mode.
  Permission checks used no-op statements; existing application data was unchanged.
- Docker service `argos-api-api-1` started and reported healthy, bound to
  `127.0.0.1:8767`. An unauthenticated HTTP data request returned 401.
- Authenticated HTTP reads returned two users and one GPS session. Five pages
  returned all 432 stored points; their ordered identities exactly matched SQL,
  without missing or repeated identities.
- Credentials are outside the workspace in `~/.config/argos/api/api.env` with
  mode 0600. No credentials were included in this report.

LAN/device access is configurable but was not enabled or tested. No load test,
Mac sleep/reboot test, iPhone migration, or browser integration was performed.

## Official address integration, 2026-10-11

At this validation, the canonical deployed source was `argos-stm32/api`.
Nineteen API tests, eight bridge tests and eight address import/spatial tests
passed. The bridge source and tests were subsequently archived and removed.
Real PostGIS tests used disposable databases and covered transformation from EPSG:5179,
100-meter matching limits, rollback, provenance and read-only permissions.
The production address schema is empty until the official nationwide data
is obtained; no synthetic addresses were inserted in production.
