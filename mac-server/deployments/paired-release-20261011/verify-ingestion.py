"""Read-only downstream proof; run inside an existing Mac GPS ingest container."""
import json
import os
from datetime import datetime, timezone
import psycopg
from psycopg.rows import dict_row

with psycopg.connect(host=os.environ['PGHOST'], dbname=os.environ['POSTGRES_DB'],
                     user=os.environ['POSTGRES_USER'], password=os.environ['POSTGRES_PASSWORD'],
                     row_factory=dict_row) as db:
    db.execute('SET TRANSACTION READ ONLY')
    db.execute("SET LOCAL statement_timeout='8s'")
    result = db.execute('''SELECT s.user_id, count(*) AS recent_batches,
        max(b.batch_id) AS last_batch_id, max(b.received_at) AS last_received_at
        FROM gps_ingest.batches b JOIN gps_ingest.sessions s USING(session_id)
        WHERE b.received_at > now() - interval '2 minutes' AND s.user_id IN (1,2)
        GROUP BY s.user_id ORDER BY s.user_id''').fetchall()
    print(json.dumps({'checked_at': datetime.now(timezone.utc).isoformat(),
                      'riders': result}, indent=2, default=str))
