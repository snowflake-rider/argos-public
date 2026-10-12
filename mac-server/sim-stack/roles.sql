-- Login roles that schema.sql grants to when they exist. simctl sets their passwords.
CREATE ROLE argos_api_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE argos_matched_ingest LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
