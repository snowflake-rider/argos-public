-- Remove unused generated geometry; retain view names, ownership and grants.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='30s';
LOCK TABLE app.gps_points IN ACCESS EXCLUSIVE MODE;
CREATE TEMP TABLE gps_geometry_before ON COMMIT DROP AS SELECT count(*) AS rows,md5(string_agg((to_jsonb(p)-'location')::text,'' ORDER BY point_id,received_at)) AS digest FROM app.gps_points p;
CREATE TEMP TABLE gps_view_metadata ON COMMIT DROP AS SELECT c.relname,pg_get_userbyid(c.relowner) AS owner,obj_description(c.oid,'pg_class') AS comment,(SELECT jsonb_agg(jsonb_build_object('grantee',CASE WHEN a.grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(a.grantee) END,'privilege',a.privilege_type,'grantable',a.is_grantable)) FROM aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) a) AS grants FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='app' AND c.relname IN ('location','matched_gps_points');
DROP VIEW app.location RESTRICT;
DROP VIEW app.matched_gps_points RESTRICT;
ALTER TABLE app.gps_points DROP COLUMN location RESTRICT;
CREATE VIEW app.location WITH (security_invoker=true) AS
SELECT point_time AS recorded_at, received_at, lat AS latitude_deg, lon AS longitude_deg,
       ground_speed_kmh AS speed_kmh, altitude_m, course_deg, satellites_used, fix_quality, hdop,
       session_id, COALESCE((details->>'legacy_batch_id')::bigint,point_id) AS batch_id,
       COALESCE((details->>'legacy_point_index')::integer,0) AS point_index,
       (details->'utc'->>0)::integer AS utc_year, (details->'utc'->>1)::integer AS utc_month,
       (details->'utc'->>2)::integer AS utc_day, (details->'utc'->>3)::integer AS utc_hour,
       (details->'utc'->>4)::integer AS utc_minute, (details->'utc'->>5)::double precision AS utc_second,
       point_id,user_id,device,source_session_id
FROM app.gps_points WHERE is_raw;
CREATE VIEW app.matched_gps_points WITH (security_invoker=true) AS
SELECT p.user_id, COALESCE(p.details->>'source_session',p.source_session_id) AS source_session,
       p.details->>'event_id' AS event_id, (p.details->>'point_index')::integer AS point_index,
       (p.details->>'ts_ms')::bigint AS ts_ms, p.point_time AS recorded_at, p.received_at,
       p.lat AS latitude_deg, p.lon AS longitude_deg,
       (p.details->>'after_row')::bigint AS after_row, (p.details->>'before_row')::bigint AS before_row,
       true AS inferred, true AS timestamps_inferred,
       p.details->>'timestamp_method' AS timestamp_method,
       (p.details->>'synthetic')::boolean AS synthetic,
       (p.details->>'confidence')::double precision AS confidence,p.point_id,p.session_id
FROM app.gps_points p WHERE NOT p.is_raw;
DO $$ DECLARE v record; g jsonb; BEGIN
 FOR v IN SELECT * FROM gps_view_metadata LOOP
  EXECUTE format('ALTER VIEW app.%I OWNER TO %I',v.relname,v.owner);
  IF v.comment IS NOT NULL THEN EXECUTE format('COMMENT ON VIEW app.%I IS %L',v.relname,v.comment); END IF;
  FOR g IN SELECT * FROM jsonb_array_elements(v.grants) LOOP
   EXECUTE format('GRANT %s ON app.%I TO %s%s',g->>'privilege',v.relname,CASE WHEN g->>'grantee'='PUBLIC' THEN 'PUBLIC' ELSE quote_ident(g->>'grantee') END,CASE WHEN (g->>'grantable')::boolean THEN ' WITH GRANT OPTION' ELSE '' END);
  END LOOP;
 END LOOP;
 IF EXISTS (SELECT FROM gps_geometry_before b WHERE b.rows<>(SELECT count(*) FROM app.gps_points) OR b.digest IS DISTINCT FROM (SELECT md5(string_agg(to_jsonb(p)::text,'' ORDER BY point_id,received_at)) FROM app.gps_points p)) THEN RAISE EXCEPTION 'GPS retained data changed'; END IF;
END $$;
COMMIT;
