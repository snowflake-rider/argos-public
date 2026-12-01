-- Read-only login for browsing the database (Beekeeper Studio; see ../../../db-viewer).
-- Applied by ../../roles.py inside a transaction, as the database owner.
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'argos_viewer') THEN
        CREATE ROLE argos_viewer LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
    END IF;
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO argos_viewer', current_database());
END $$;
ALTER ROLE argos_viewer SET default_transaction_read_only = on;
ALTER ROLE argos_viewer SET statement_timeout = '30s';
GRANT USAGE ON SCHEMA app TO argos_viewer;
GRANT SELECT ON ALL TABLES IN SCHEMA app TO argos_viewer;
-- Tables the owner creates in app later.
ALTER DEFAULT PRIVILEGES IN SCHEMA app GRANT SELECT ON TABLES TO argos_viewer;
