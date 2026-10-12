# Database prerequisites

These SQL files preserve the existing Argos PostgreSQL/GPS schema used by the
API integration tests. The running database is already provisioned. Do not run
initial setup scripts again against an existing production database.

The address reference schema is independent and lives in
[../address-data/schema.sql](../address-data/schema.sql). See its README for
safe initialization and official dataset import. The API keeps using the
existing read-only `app` views for GPS and the new `geo` lookup for addresses.
