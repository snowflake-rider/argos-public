-- Administrative-dong boundaries are separate from road-name addresses.
BEGIN;
SET LOCAL lock_timeout = '3s';
CREATE SCHEMA IF NOT EXISTS geo;
CREATE TABLE IF NOT EXISTS geo.administrative_sources (
    sha256 text PRIMARY KEY CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    source_date date NOT NULL,
    source_commit text NOT NULL CHECK (source_commit ~ '^[0-9a-f]{40}$'),
    source_url text NOT NULL,
    attribution text NOT NULL,
    license text NOT NULL,
    imported_at timestamptz NOT NULL DEFAULT now(),
    row_count integer NOT NULL CHECK (row_count > 0),
    repaired_geometries integer NOT NULL CHECK (repaired_geometries >= 0)
);
CREATE TABLE IF NOT EXISTS geo.administrative_areas (
    source_sha256 text NOT NULL REFERENCES geo.administrative_sources(sha256),
    adm_cd text NOT NULL CHECK (adm_cd ~ '^[0-9]{8}$'),
    adm_cd2 text NOT NULL CHECK (adm_cd2 ~ '^[0-9]{10}$'),
    name text NOT NULL,
    sido text NOT NULL,
    sigungu text NOT NULL,
    dong text NOT NULL,
    geom geometry(MultiPolygon,4326) NOT NULL,
    geometry_repaired boolean NOT NULL,
    PRIMARY KEY (source_sha256, adm_cd),
    CHECK (ST_IsValid(geom) AND NOT ST_IsEmpty(geom))
);
CREATE INDEX IF NOT EXISTS administrative_areas_geom_idx
    ON geo.administrative_areas USING gist(geom);
CREATE TABLE IF NOT EXISTS geo.administrative_active_source (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    source_sha256 text NOT NULL REFERENCES geo.administrative_sources(sha256)
);

-- Coordinates are longitude,latitude in the source. Keep latitude first in
-- this API to match the GPS columns and the existing road-address function.
-- Shared edges/overlaps are ambiguous; never choose an arbitrary nearest dong.
CREATE OR REPLACE FUNCTION geo.lookup_administrative_area(lat double precision, lon double precision)
RETURNS jsonb LANGUAGE sql STABLE STRICT SECURITY INVOKER
SET search_path = pg_catalog, public, geo
AS $$
    WITH point AS (
        SELECT CASE WHEN lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180
                    THEN ST_SetSRID(ST_MakePoint(lon,lat),4326) END AS g
    ), matches AS MATERIALIZED (
        SELECT a.*, ST_Contains(a.geom,p.g) AS interior
        FROM geo.administrative_areas a
        JOIN geo.administrative_active_source active ON active.source_sha256=a.source_sha256
        CROSS JOIN point p
        WHERE ST_Covers(a.geom,p.g)
    ), counts AS (SELECT count(*) AS n FROM matches)
    SELECT CASE WHEN n=1 THEN (
        SELECT jsonb_build_object(
            'status','matched', 'level','administrative_dong',
            'name',a.name, 'sido',a.sido, 'sigungu',a.sigungu, 'dong',a.dong,
            'adm_cd',a.adm_cd, 'adm_cd2',a.adm_cd2,
            'match_type','polygon_covers', 'on_boundary',NOT a.interior,
            'source','vuski/admdongkor',
            'source_date',to_char(s.source_date,'YYYY-MM-DD'),
            'source_sha256',s.sha256, 'source_url',s.source_url
        ) FROM matches a JOIN geo.administrative_sources s ON s.sha256=a.source_sha256
    ) WHEN n>1 THEN jsonb_build_object('status','ambiguous','candidate_count',n)
      ELSE jsonb_build_object('status',CASE
          WHEN EXISTS(SELECT 1 FROM geo.administrative_active_source) THEN 'no_match'
          ELSE 'not_loaded' END)
    END FROM counts;
$$;
REVOKE ALL ON SCHEMA geo FROM PUBLIC;
REVOKE ALL ON FUNCTION geo.lookup_administrative_area(double precision,double precision) FROM PUBLIC;
DO $$ BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname='argos_api_reader') THEN
        GRANT USAGE ON SCHEMA geo TO argos_api_reader;
        GRANT SELECT ON geo.administrative_sources, geo.administrative_areas,
                        geo.administrative_active_source TO argos_api_reader;
        GRANT EXECUTE ON FUNCTION geo.lookup_administrative_area(double precision,double precision)
            TO argos_api_reader;
    END IF;
END $$;
COMMENT ON TABLE geo.administrative_areas IS
    'Administrative-dong polygons from SGIS, modified by vuski/admdongkor. KOGL Type 1 and CC BY 4.0; attribution in administrative_sources. Not road-name or legal-dong addresses.';
COMMIT;
