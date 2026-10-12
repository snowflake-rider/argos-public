-- Retired bootstrap entry point. Use schema.sql for a new empty database.
-- Existing databases use migrations/20261011_006_one_schema.sql.
DO $$ BEGIN RAISE EXCEPTION 'Retired bootstrap: use postgres/sql/schema.sql on a new empty database'; END $$;
