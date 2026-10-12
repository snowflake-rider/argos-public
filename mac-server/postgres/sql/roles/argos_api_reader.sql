-- The API's database login (see ../../../api). It is named "reader" for historical
-- reasons but also writes ride sessions and iPhone GPS points; the name is kept so
-- existing credentials keep working. It gets only what the API uses.
-- Applied by ../../roles.py inside a transaction, as the database owner.
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'argos_api_reader') THEN
        CREATE ROLE argos_api_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'argos_api_reader'
               AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls))
       OR EXISTS (SELECT FROM pg_auth_members WHERE member = 'argos_api_reader'::regrole) THEN
        RAISE EXCEPTION 'argos_api_reader must be an unprivileged dedicated role';
    END IF;
    -- New GPS points take their point_id from this sequence.
    EXECUTE format('GRANT USAGE ON SEQUENCE %s TO argos_api_reader',
                   pg_get_serial_sequence('app.gps_points', 'point_id'));
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO argos_api_reader', current_database());
END $$;
-- Sessions are read-only unless the API opens a write transaction (store.connection(write=True)).
ALTER ROLE argos_api_reader SET default_transaction_read_only = on;
ALTER ROLE argos_api_reader SET statement_timeout = '5s';
ALTER ROLE argos_api_reader SET idle_in_transaction_session_timeout = '15s';
GRANT USAGE ON SCHEMA app TO argos_api_reader;
GRANT SELECT ON app.users, app.gps_points, app.telemetry, app.environment TO argos_api_reader;
GRANT SELECT, INSERT, UPDATE ON app.sessions TO argos_api_reader;      -- Start, Pause, Resume, Finish
GRANT INSERT ON app.gps_points TO argos_api_reader;                    -- iPhone GPS, in a ride or not
-- Re-linking a rider's rows to the ride that contains their time.
GRANT UPDATE (session_id) ON app.gps_points, app.telemetry TO argos_api_reader;
