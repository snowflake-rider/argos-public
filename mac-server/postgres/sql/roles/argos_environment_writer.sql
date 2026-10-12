-- Insert-only login of the STM32 feed service for room readings (see ../../../reverse-geocoding).
-- Applied by ../../roles.py inside a transaction, as the database owner.
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'argos_environment_writer') THEN
        CREATE ROLE argos_environment_writer LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
    END IF;
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO argos_environment_writer', current_database());
END $$;
GRANT USAGE ON SCHEMA app TO argos_environment_writer;
GRANT INSERT ON app.environment TO argos_environment_writer;
