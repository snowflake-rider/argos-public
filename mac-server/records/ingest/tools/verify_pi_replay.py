"""Check retained simulator coordinates through the current read view; read-only.

Wire-envelope/hash checks belong to the pre-consolidation recovery archives.
This tool does not open Pi databases or change live broker state.
"""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import psycopg

ROOT=Path(__file__).resolve().parents[1]


def main():
    snapshot=json.loads((ROOT/'reports/pi-replay-input.json').read_text())
    env=dict(line.split('=',1) for line in (ROOT.parent/'postgres/postgres.env').read_text().splitlines()
             if line and not line.startswith('#'))
    with psycopg.connect(host='127.0.0.1',port=5432,dbname='argos',
                         user=env['POSTGRES_USER'],password=env['POSTGRES_PASSWORD']) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        rows=conn.execute('''SELECT latitude_deg,longitude_deg,utc_year,utc_month,utc_day,
            utc_hour,utc_minute,utc_second,satellites_used,fix_quality,altitude_m,speed_kmh,
            course_deg,hdop,ST_X(location),ST_Y(location)
            FROM app.location WHERE session_id=%s ORDER BY batch_id,point_index''',
            (snapshot['session_id'],)).fetchall()
    assert len(rows)==len(snapshot['rows']),(len(rows),len(snapshot['rows']))
    for i,(row,source) in enumerate(zip(rows,snapshot['rows'])):
        assert list(row[:2])==source,('coordinate mismatch',i)
        dt=datetime(2026,10,8,tzinfo=timezone.utc)+timedelta(seconds=i)
        assert row[2:8]==(dt.year,dt.month,dt.day,dt.hour,dt.minute,dt.second+.125),('UTC mismatch',i)
        assert row[8:14]==(8,1,None,None,None,None),('missing-value mismatch',i)
        assert row[14:]==(source[1],source[0]),('PostGIS mismatch',i)
    print(json.dumps({'session_id':snapshot['session_id'],'points_verified':len(rows),
                      'coordinates_utc_and_optional_values_preserved':True}))


if __name__=='__main__':main()
