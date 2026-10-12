"""Verify broker isolation: a rider credential can publish only its own GPS."""
import asyncio
import json
from pathlib import Path
import uuid

import nats

PRIVATE=Path.home()/'.config/argos/jetstream'


async def connect(role, **kw):
    return await nats.connect('nats://127.0.0.1:4222',
        **json.loads((PRIVATE/(role+'.json')).read_text()),inbox_prefix='_INBOX.'+role,**kw)


async def main():
    prefix='validation-'+uuid.uuid4().hex[:12]
    admin=await connect('admin')
    js=admin.jetstream()
    report={'run':prefix}
    errors=[]
    async def error_cb(error): errors.append(str(error))
    rider=await connect('rider1',error_cb=error_cb)
    try:
        await rider.publish('argos.rider2.gps.batch',b'forbidden-validation')
        # Retired on 2026-10-12: the Pis send only GPS.
        await rider.publish('argos.rider1.telemetry.validation',b'forbidden-validation')
        denied=await rider.subscribe('_INBOX.rider2.>')
        await rider.flush()
        async with asyncio.timeout(5):
            while len(errors)<3: await asyncio.sleep(.05)
        assert all('permissions violation' in err.lower() for err in errors),errors
        report['rider_cross_publish_telemetry_and_inbox_snooping_denied']=True
        await denied.unsubscribe()
    finally: await rider.close()
    try:
        anonymous=await nats.connect('nats://127.0.0.1:4222',allow_reconnect=False,
            max_reconnect_attempts=0,error_cb=error_cb)
    except nats.errors.Error:
        report['anonymous_login_denied']=True
    else:
        await anonymous.close()
        raise AssertionError('anonymous connection accepted')

    events=await js.stream_info('ARGOS_EVENTS')
    report['events_subjects']=events.config.subjects
    info=await js.stream_info('ARGOS_RIDER1_GPS')
    consumer=await js.consumer_info('ARGOS_RIDER1_GPS','rider1-postgres')
    report['live_gps']={'messages':info.state.messages,'pending':consumer.num_pending,'unacknowledged':consumer.num_ack_pending}
    await admin.close()
    (Path(__file__).parent/'validation.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__': asyncio.run(main())
