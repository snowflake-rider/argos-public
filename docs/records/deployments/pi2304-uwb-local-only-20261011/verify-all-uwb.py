import json,os
import psycopg
from psycopg.rows import dict_row
with psycopg.connect(host=os.environ['PGHOST'],dbname=os.environ['POSTGRES_DB'],user=os.environ['POSTGRES_USER'],password=os.environ['POSTGRES_PASSWORD'],row_factory=dict_row) as db:
 db.execute('SET TRANSACTION READ ONLY')
 print(json.dumps(db.execute("SELECT count(*) AS uwb_events, max(received_at) AS latest_uwb FROM messaging.events WHERE subject='argos.rider2.telemetry.uwb'").fetchone(),default=str))
