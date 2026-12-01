#!/bin/sh
# Bootstrap only an empty database; populated databases are changed deliberately (see README.md).
set -eu
cd "$(dirname "$0")"
existing=$(docker compose exec -T postgres sh -c 'exec psql -X -At -U "$POSTGRES_USER" -d argos' <<'SQL'
SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE c.relkind IN ('r','p') AND n.nspname NOT LIKE 'pg_%'
 AND n.nspname NOT LIKE '_timescaledb%' AND n.nspname NOT IN ('information_schema','timescaledb_information','timescaledb_experimental')
 AND NOT EXISTS(SELECT FROM pg_depend d WHERE d.classid='pg_class'::regclass AND d.objid=c.oid AND d.deptype='e');
SQL
)
if [ "$existing" != "0" ]; then
  echo "Existing application tables detected; this bootstrap is for an empty database only." >&2
  exit 1
fi
docker compose exec -T postgres sh -c 'exec psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d argos' < sql/schema.sql
