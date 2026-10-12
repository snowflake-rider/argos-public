-- This role is dedicated to the API and owns no application objects.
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
GRANT USAGE ON SCHEMA public, gps_ingest TO argos_api_reader;
GRANT SELECT ON public.users, gps_ingest.sessions, gps_ingest.points TO argos_api_reader;
-- Original protobuf payloads and their hashes are not needed by the API.
GRANT SELECT (batch_id, session_id, received_at) ON gps_ingest.batches TO argos_api_reader;
ALTER ROLE argos_api_reader SET default_transaction_read_only = on;
ALTER ROLE argos_api_reader SET statement_timeout = '5s';
ALTER ROLE argos_api_reader SET idle_in_transaction_session_timeout = '15s';
