-- The one database login of the argos-ingest container (see ../../../ingest): full
-- rights on the application schema, nothing outside it.
-- Applied by ../../roles.py inside a transaction, as the database owner.
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'argos_matched_ingest') THEN
        CREATE ROLE argos_matched_ingest LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
    END IF;
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO argos_matched_ingest', current_database());
END $$;
GRANT USAGE ON SCHEMA app TO argos_matched_ingest;
GRANT ALL ON ALL TABLES IN SCHEMA app TO argos_matched_ingest;
GRANT ALL ON ALL SEQUENCES IN SCHEMA app TO argos_matched_ingest;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA app TO argos_matched_ingest;
