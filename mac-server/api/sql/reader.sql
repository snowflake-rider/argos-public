-- The API's database login. It is named "reader" for historical reasons but also writes
-- (ride sessions, iPhone GPS points); the name is kept so existing credentials keep working.
-- Run as the database owner (POSTGRES_USER) inside the caller's transaction: setup.py and
-- sim-stack/simctl prepend BEGIN and append the password statement and COMMIT.
-- Prototype setting: full rights on the application schema, nothing outside it.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'argos_api_reader') THEN
        CREATE ROLE argos_api_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'argos_api_reader'
               AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls))
       OR EXISTS (SELECT FROM pg_auth_members WHERE member = 'argos_api_reader'::regrole) THEN
        RAISE EXCEPTION 'argos_api_reader must be an unprivileged dedicated role';
    END IF;
END $$;
GRANT CONNECT ON DATABASE argos TO argos_api_reader;
GRANT USAGE ON SCHEMA app, public TO argos_api_reader;
GRANT ALL ON ALL TABLES IN SCHEMA app TO argos_api_reader;      -- tables, hypertables and views
GRANT ALL ON ALL SEQUENCES IN SCHEMA app TO argos_api_reader;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA app TO argos_api_reader;
-- Objects the owner (the role running this file) creates in app later.
ALTER DEFAULT PRIVILEGES IN SCHEMA app GRANT ALL ON TABLES TO argos_api_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA app GRANT ALL ON SEQUENCES TO argos_api_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA app GRANT EXECUTE ON FUNCTIONS TO argos_api_reader;
-- Sessions are read-only unless the API opens a write transaction (store.connection(write=True)).
ALTER ROLE argos_api_reader SET default_transaction_read_only = on;
ALTER ROLE argos_api_reader SET statement_timeout = '5s';
ALTER ROLE argos_api_reader SET idle_in_transaction_session_timeout = '15s';
