-- Historical verifier for migration 006 only. Current schema uses verify_gps_points.sql.
-- Run after migration 006, inside a REPEATABLE READ transaction,
-- as the migration owner.
-- Only session-local fixtures are inserted; source tables are never written.
SET LOCAL statement_timeout = '30s';
SET LOCAL TIME ZONE 'Asia/Seoul';

DO $verify$
DECLARE
    reader text;
    view_name text;
BEGIN
    IF (SELECT count(*) FROM app.location) <> (SELECT count(*) FROM app.gps_points)
       OR (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
           WHERE n.nspname='app' AND c.relkind IN ('r','p')) <> 9
    THEN
        RAISE EXCEPTION 'Expected nine application tables and complete GPS view coverage';
    END IF;

    IF EXISTS (
        SELECT 1 FROM app.location p
        LEFT JOIN app.sessions s USING (session_id)
        WHERE s.session_id IS NULL
    ) OR EXISTS (
        SELECT 1 FROM app.sessions s
        LEFT JOIN app.users u USING (user_id)
        WHERE u.user_id IS NULL
    ) THEN
        RAISE EXCEPTION 'A simplified GPS/user relationship is broken';
    END IF;

    IF EXISTS (
        SELECT 1 FROM app.location v
        JOIN app.gps_points p USING (batch_id, point_index)
        WHERE p.utc_year IS NULL AND v.recorded_at IS NOT NULL
    ) THEN
        RAISE EXCEPTION 'Missing measurement time was replaced with a timestamp';
    END IF;

    IF (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='app' AND c.relkind='v'
          AND 'security_invoker=true'=ANY(c.reloptions)) <> 2
    THEN
        RAISE EXCEPTION 'Expected two security-invoker views';
    END IF;

    FOREACH reader IN ARRAY ARRAY['argos_viewer','grafana_reader','argos_api_reader'] LOOP
        IF NOT has_schema_privilege(reader,'app','USAGE')
           OR has_schema_privilege(reader,'app','CREATE')
        THEN
            RAISE EXCEPTION 'Incorrect schema access for %', reader;
        END IF;
        FOREACH view_name IN ARRAY ARRAY['app.users','app.sessions','app.gps_points','app.telemetry'] LOOP
            IF has_table_privilege(reader,view_name,'INSERT,UPDATE,DELETE,TRUNCATE') THEN
                RAISE EXCEPTION 'Unexpected write privilege for % on %', reader, view_name;
            END IF;
            IF NOT (reader='argos_api_reader' AND view_name='app.telemetry')
               AND NOT has_table_privilege(reader,view_name,'SELECT')
            THEN
                RAISE EXCEPTION 'Missing read privilege for % on %', reader, view_name;
            END IF;
        END LOOP;
    END LOOP;

    IF has_table_privilege('argos_api_reader','app.telemetry','SELECT')
       OR has_column_privilege('argos_api_reader','app.gps_batches','payload','SELECT')
    THEN
        RAISE EXCEPTION 'API reader access was expanded beyond its existing scope';
    END IF;
END;
$verify$;

-- Exercise the deployed GPS view definition with independent expected values.
-- Make input tables in pg_temp and substitute only the source relation names.
CREATE TEMP TABLE simplified_points_fixture ON COMMIT DROP AS
SELECT p.*, NULL::timestamptz AS expected_recorded_at
FROM app.gps_points p WITH NO DATA;

CREATE TEMP TABLE simplified_batches_fixture ON COMMIT DROP AS
SELECT batch_id, session_id, received_at
FROM app.gps_batches WITH NO DATA;

INSERT INTO simplified_batches_fixture VALUES
    (1, 'view-verification', '2000-01-01 00:00:00+00');

INSERT INTO simplified_points_fixture
    (batch_id, point_index, latitude_deg, longitude_deg,
     utc_year, utc_month, utc_day, utc_hour, utc_minute, utc_second, expected_recorded_at)
VALUES
    (1, 0, 37, 127, 2026, 10, 11, 5, 6, 7.125, '2026-10-11 05:06:07.125+00'),
    (1, 1, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL),
    (1, 2, 37, 127, 2026, 2, 30, 0, 0, 0, NULL),
    (1, 3, 37, 127, 2016, 12, 31, 23, 59, 60.125, '2017-01-01 00:00:00.125+00'),
    (1, 4, 37, 127, 2026, 10, 11, 0, 0, 0.000001, '2026-10-11 00:00:00.000001+00'),
    (1, 5, 37, 127, 2026, 10, 11, 0, 0, 'Infinity'::double precision, NULL),
    (1, 6, 37, 127, 2026, 10, 11, 0, 0, 'NaN'::double precision, NULL),
    (1, 7, 37, 127, 2026, 10, 11, 24, 0, 0, NULL),
    (1, 8, 0, 0, 2026, 10, 11, 0, 0, 0, '2026-10-11 00:00:00+00'),
    (1, 9, 37, 127, NULL, 10, 11, 0, 0, 0, NULL),
    (1, 10, 37, 127, 2026, 13, 1, 0, 0, 0, NULL),
    (1, 11, 37, 127, 0, 1, 1, 0, 0, 0, NULL);

-- The active GPS hypertable stores its parent's receipt time for partitioning.
UPDATE simplified_points_fixture SET received_at='2000-01-01 00:00:00+00';

DO $fixture$
DECLARE
    definition text;
BEGIN
    definition := pg_get_viewdef('app.location'::regclass, true);
    definition := replace(definition, 'app.gps_points', 'pg_temp.simplified_points_fixture');
    definition := replace(definition, 'app.gps_batches', 'pg_temp.simplified_batches_fixture');
    EXECUTE 'CREATE TEMP VIEW simplified_gps_fixture AS ' || definition;
END;
$fixture$;

DO $assert$
BEGIN
    IF (SELECT count(*) FROM simplified_gps_fixture) <> 12 OR EXISTS (
        SELECT 1 FROM simplified_gps_fixture v
        JOIN simplified_points_fixture p USING (batch_id, point_index)
        WHERE v.recorded_at IS DISTINCT FROM p.expected_recorded_at
    ) THEN
        RAISE EXCEPTION 'UTC conversion, missing-value, invalid-date, or leap-second fixture failed';
    END IF;
    IF EXISTS (
        SELECT 1 FROM simplified_gps_fixture
        WHERE (point_index=1 AND (latitude_deg IS NOT NULL OR longitude_deg IS NOT NULL))
           OR (point_index=8 AND (latitude_deg IS DISTINCT FROM 0::double precision
                                 OR longitude_deg IS DISTINCT FROM 0::double precision))
           OR received_at IS DISTINCT FROM '2000-01-01 00:00:00+00'::timestamptz
    ) THEN
        RAISE EXCEPTION 'Coordinate validity or receipt time changed';
    END IF;
END;
$assert$;

DROP VIEW simplified_gps_fixture;
DROP TABLE simplified_points_fixture, simplified_batches_fixture;

-- Force expression evaluation as each real reader, not only as the owner.
SET LOCAL ROLE argos_viewer;
SELECT current_user AS reader, (SELECT count(*) FROM app.users) AS users,
    (SELECT count(*) FROM app.sessions) AS sessions,
    (SELECT count(recorded_at) FROM app.location) AS gps_with_recorded_at,
    (SELECT count(*) FROM app.telemetry) AS telemetry;
RESET ROLE;

SET LOCAL ROLE grafana_reader;
SELECT current_user AS reader, (SELECT count(*) FROM app.users) AS users,
    (SELECT count(*) FROM app.sessions) AS sessions,
    (SELECT count(recorded_at) FROM app.location) AS gps_with_recorded_at,
    (SELECT count(*) FROM app.telemetry) AS telemetry;
RESET ROLE;

SET LOCAL ROLE argos_api_reader;
SELECT current_user AS reader, (SELECT count(*) FROM app.users) AS users,
    (SELECT count(*) FROM app.sessions) AS sessions,
    (SELECT count(recorded_at) FROM app.location) AS gps_with_recorded_at;
RESET ROLE;

SELECT 'app.users' AS view_name,count(*) AS rows FROM app.users
UNION ALL SELECT 'app.sessions',count(*) FROM app.sessions
UNION ALL SELECT 'app.gps_points',count(*) FROM app.gps_points
UNION ALL SELECT 'app.telemetry',count(*) FROM app.telemetry;
SELECT 'Row coverage, relationships, reader permissions, and 12 timestamp/coordinate fixtures passed.' AS verification;
