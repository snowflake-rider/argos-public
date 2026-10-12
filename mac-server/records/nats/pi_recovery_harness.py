"""Historical validation harness, archived on the master only; do not deploy.
This Python harness tested the C outbox on 2026-10-10 before it was removed from
Pi deployment. Retained as a record of that test, not a runnable deployment tool.
"""
import asyncio
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import uuid


async def main():
    name='validation-'+uuid.uuid4().hex[:12]
    env=dict(os.environ)
    env.update(line.split('=',1) for line in (Path.home()/'.config/argos/jetstream.env').read_text().splitlines() if line)
    root=Path(__file__).resolve().parent
    connections=set()
    async def proxy(reader,writer):
        upstream_r,upstream_w=await asyncio.open_connection('127.0.0.1',14222)
        connections.update((writer,upstream_w))
        async def copy(r,w):
            try:
                while data:=await r.read(65536): w.write(data); await w.drain()
            except (OSError,asyncio.CancelledError): pass
            finally: w.close()
        await asyncio.gather(copy(reader,upstream_w),copy(upstream_r,writer))
        connections.discard(writer); connections.discard(upstream_w)
    server=await asyncio.start_server(proxy,'127.0.0.1',0)
    port=server.sockets[0].getsockname()[1]
    with tempfile.TemporaryDirectory(prefix='argos-js-test-') as folder:
        source=Path(folder)/'source.db'; state=Path(folder)/'outbox.db'
        with sqlite3.connect(source) as db:
            db.execute('''CREATE TABLE fix(session TEXT,ts_ms INTEGER,fix_valid INTEGER,
                latitude REAL,longitude REAL,altitude_m REAL,speed_kmh REAL,course_deg REAL,
                satellites_used INTEGER,hdop REAL,fix_quality INTEGER)''')
        async def start(url):
            env['NATS_URL']=url
            return await asyncio.create_subprocess_exec(str(root/'build/argos-gps-jetstream'),str(source),str(state),
                env=env,stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
        def checkpoint():
            if not state.exists(): return None
            try:
                with sqlite3.connect(state) as db:
                    return db.execute('SELECT last_row,pending_row,payload FROM checkpoint').fetchone()
            except sqlite3.OperationalError: return None
        async def until(predicate):
            async with asyncio.timeout(20):
                while not predicate(): await asyncio.sleep(.1)
        proc=await start(f'nats://127.0.0.1:{port}')
        try:
            await until(lambda:checkpoint() is not None and len(connections)==2)
            server.close()
            for connection in list(connections): connection.close()
            await server.wait_closed()
            with sqlite3.connect(source) as db:
                db.executemany('INSERT INTO fix VALUES(?,NULL,0,NULL,NULL,NULL,NULL,NULL,0,NULL,0)',[(name,),(name,)])
            await until(lambda:checkpoint() is not None and checkpoint()[1]==1)
            pending=checkpoint()[2]
            assert checkpoint()[0]==0
            proc.terminate(); await asyncio.wait_for(proc.wait(),12)
            assert checkpoint()[2]==pending
            proc=await start('nats://127.0.0.1:14222')
            await until(lambda:checkpoint()[0]==2)
            assert checkpoint()[1:] == (None,None)
            print(json.dumps({'session':'r1-'+name,'offline_payload_retained':True,
                'restart_resumed':True,'source_rows_acked':2}))
        finally:
            if proc.returncode is None:
                proc.terminate(); await asyncio.wait_for(proc.wait(),12)
            server.close()
            for connection in list(connections): connection.close()
            await server.wait_closed()


if __name__=='__main__': asyncio.run(main())
