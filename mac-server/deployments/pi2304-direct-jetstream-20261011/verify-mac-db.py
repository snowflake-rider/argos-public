import json,os,sys
from datetime import datetime,timezone
import psycopg
from psycopg.rows import dict_row
from argos_ingest.decoder import decode
session=sys.argv[1]
with psycopg.connect(host=os.environ['PGHOST'],dbname=os.environ['POSTGRES_DB'],user=os.environ['POSTGRES_USER'],password=os.environ['POSTGRES_PASSWORD'],row_factory=dict_row) as db:
    db.execute('SET TRANSACTION READ ONLY')
    db.execute("SET LOCAL statement_timeout='8s'")
    batches=db.execute('SELECT batch_id,session_id,received_at,payload FROM gps_ingest.batches WHERE session_id=%s ORDER BY batch_id',('r2-'+session,)).fetchall()
    seq=[]
    for b in batches:
        payload=decode(bytes(b.pop('payload')))
        assert payload.user_id==2 and payload.session_id=='r2-'+session
        seq.append(int(payload.source_row_id))
    rows=db.execute('SELECT count(*) AS points,count(p.latitude_deg) AS coordinates FROM gps_ingest.points p JOIN gps_ingest.batches b USING(batch_id) WHERE b.session_id=%s',('r2-'+session,)).fetchone()
    events=db.execute("SELECT sequence,event_id,received_at,payload,error FROM messaging.events WHERE subject='argos.rider2.telemetry.uwb' AND payload->>'session'=%s ORDER BY sequence",(session,)).fetchall()
    assert all(e['error'] is None and e['payload']['synthetic'] is False for e in events)
    uwbseq=[int(e['payload']['sequence']) for e in events]
    matched=db.execute('SELECT event_id,status,confidence,received_at FROM gps_ingest.matched_events WHERE user_id=2 AND source_session=%s ORDER BY received_at',(session,)).fetchall()
    print(json.dumps(dict(checked_at=datetime.now(timezone.utc).isoformat(),session=session,gps_batches=len(batches),gps_points=rows['points'],valid_coordinates=rows['coordinates'],gps_first_sequence=min(seq) if seq else None,gps_last_sequence=max(seq) if seq else None,gps_contiguous=bool(seq) and seq==list(range(1,len(seq)+1)),latest_gps=batches[-1] if batches else None,uwb_events=len(events),uwb_first_sequence=min(uwbseq) if uwbseq else None,uwb_last_sequence=max(uwbseq) if uwbseq else None,uwb_contiguous=bool(uwbseq) and uwbseq==list(range(1,len(uwbseq)+1)),latest_uwb=events[-1] if events else None,matched_events=matched),indent=2,default=str))
