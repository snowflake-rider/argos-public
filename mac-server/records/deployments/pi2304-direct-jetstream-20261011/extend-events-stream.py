import asyncio,json,os
from pathlib import Path
import nats
async def main():
    nc=await nats.connect(os.environ['NATS_URL'],**json.loads(Path(os.environ['NATS_AUTH_FILE']).read_text()))
    js=nc.jetstream()
    before=await js.stream_info('ARGOS_EVENTS')
    config=before.config
    old=config.as_dict()
    subjects=list(config.subjects)
    if 'argos.rider2.telemetry.>' not in subjects: subjects.append('argos.rider2.telemetry.>')
    config.subjects=subjects
    after=await js.update_stream(config=config)
    print(json.dumps({'before':old,'after':after.config.as_dict(),'messages_retained':after.state.messages},indent=2))
    await nc.close()
asyncio.run(main())
