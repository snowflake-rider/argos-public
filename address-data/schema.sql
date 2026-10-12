-- Official Juso reference data; independent of GPS ingestion/history.
BEGIN;
SET LOCAL lock_timeout = '3s';
CREATE SCHEMA IF NOT EXISTS geo;
CREATE TABLE IF NOT EXISTS geo.address_sources (
    sha256 text PRIMARY KEY CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    source_month date NOT NULL,
    filename text NOT NULL,
    imported_at timestamptz NOT NULL DEFAULT now(),
    row_count bigint NOT NULL CHECK (row_count > 0),
    missing_coordinates bigint NOT NULL CHECK (missing_coordinates >= 0)
);
CREATE TABLE IF NOT EXISTS geo.road_addresses (
    road_code text NOT NULL CHECK (road_code ~ '^[0-9]{12}$'),
    underground text NOT NULL CHECK (underground IN ('0', '1', '2', '3')),
    building_main integer NOT NULL CHECK (building_main > 0),
    building_sub integer NOT NULL CHECK (building_sub >= 0),
    legal_code text NOT NULL CHECK (legal_code ~ '^[0-9]{10}$'),
    sigungu_code text NOT NULL CHECK (sigungu_code ~ '^[0-9]{5}$'),
    entrance_id text NOT NULL,
    road_address text NOT NULL,
    display_address text NOT NULL,
    location geography(Point,4326) NOT NULL,
    source_month date NOT NULL,
    source_sha256 text NOT NULL REFERENCES geo.address_sources(sha256),
    PRIMARY KEY (road_code, underground, building_main, building_sub, legal_code)
);
CREATE INDEX IF NOT EXISTS road_addresses_location_idx
    ON geo.road_addresses USING gist(location);

-- A nearest entrance is explicitly approximate, even at zero rounded distance.
-- Missing/invalid GPS produces SQL NULL; the API supplies no_data/no_fix state.
CREATE OR REPLACE FUNCTION geo.lookup_road_address(lat double precision, lon double precision)
RETURNS jsonb LANGUAGE sql STABLE STRICT SECURITY INVOKER
SET search_path = pg_catalog, public, geo
AS $$
    WITH point AS (
        SELECT CASE WHEN lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180
                    THEN ST_SetSRID(ST_MakePoint(lon, lat),4326)::geography END AS g
    ), nearest AS (
        SELECT a.*, ST_Distance(a.location, p.g) AS distance
        FROM geo.road_addresses a CROSS JOIN point p
        WHERE ST_DWithin(a.location, p.g, 100)
        ORDER BY ST_Distance(a.location, p.g), a.road_code, a.underground,
                 a.building_main, a.building_sub, a.legal_code
        LIMIT 1
    )
    SELECT COALESCE(
        (SELECT jsonb_build_object(
            'status', 'nearby',
            'road_address', road_address,
            'display_address', display_address,
            'match_type', 'nearest_entrance',
            'distance_m', round(distance::numeric, 1),
            'source', 'juso_position_summary',
            'source_month', to_char(source_month,'YYYY-MM'),
            'source_sha256', source_sha256
        ) FROM nearest),
        jsonb_build_object('status', CASE
            WHEN EXISTS(SELECT 1 FROM geo.road_addresses) THEN 'no_match'
            ELSE 'not_loaded' END)
    );
$$;
REVOKE ALL ON SCHEMA geo FROM PUBLIC;
REVOKE ALL ON FUNCTION geo.lookup_road_address(double precision,double precision) FROM PUBLIC;
DO $$ BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'argos_api_reader') THEN
        GRANT USAGE ON SCHEMA geo TO argos_api_reader;
        GRANT SELECT ON geo.road_addresses TO argos_api_reader;
        GRANT EXECUTE ON FUNCTION geo.lookup_road_address(double precision,double precision) TO argos_api_reader;
    END IF;
END $$;
COMMENT ON TABLE geo.road_addresses IS
    'Official Juso position summary address entrance points. Nearest entrance is not an exact building match.';
COMMIT;
