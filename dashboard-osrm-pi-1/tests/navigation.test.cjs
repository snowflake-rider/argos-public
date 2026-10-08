const test=require('node:test');
const assert=require('node:assert/strict');
const {Tracker,NavigationSession,nearestOnRoute,parseCoordinates,pointAtDistance}=require('../web/navigation-core.js');
const origin={lat:37.55,lon:126.93};
const destination={lat:37.55,lon:126.96};
const path=[origin,destination];
const fix=(timestamp,lat=37.5506,lon=126.935,accuracy=5)=>({lat,lon,timestamp,accuracy,fix_valid:true});
const route=(from=origin,to=destination)=>({coordinates:[from,to],distance:2600,duration:600,steps:[]});
const flush=()=>new Promise(resolve=>setImmediate(resolve));
function tracker(){const value=new Tracker();value.setRoute(path);return value;}

test('measures distance to the road segment, not just to sparse geometry vertices',()=>{
  const result=nearestOnRoute({lat:37.5506,lon:126.945},path);
  assert.ok(result.distance>66 && result.distance<68);
  assert.ok(Math.abs(result.along-result.remaining)<1);
  assert.equal(nearestOnRoute({lat:37.55,lon:126.945},path).distance,0);
  assert.ok(pointAtDistance(path,100).lon>origin.lon);
});
test('ignores normal GPS jitter and a single outside fix',()=>{
  const value=tracker();
  assert.equal(value.update(fix(10,37.55015),10).kind,'on-route');
  assert.equal(value.update(fix(11),11).kind,'confirming');
  assert.equal(value.update(fix(12,37.5501),12).kind,'on-route');
  assert.equal(value.update(fix(13),13).offCount,1);
});
test('requires three distinct fresh fixes spanning two seconds',()=>{
  const value=tracker();
  assert.equal(value.update(fix(10),10).kind,'confirming');
  assert.equal(value.update(fix(10),10.5).kind,'ignored');
  assert.equal(value.update(fix(9),10.6).kind,'ignored');
  assert.equal(value.update(fix(11),11).kind,'confirming');
  assert.equal(value.update(fix(12),12).kind,'reroute');
});
test('rejects stale, inaccurate, future, invalid and implausible GPS fixes',()=>{
  for(const position of [fix(1),fix(10,37.55,126.94,100),fix(20),{...fix(10),lat:null},{...fix(10),fix_valid:false}]) {
    assert.equal(tracker().update(position,10).kind,'rejected');
  }
  const value=tracker();
  value.update(fix(10,37.55),10);
  assert.equal(value.update(fix(11,37.56),11).reason,'GPS jump rejected');
  assert.equal(value.update(fix(12,37.55),12).kind,'on-route');
});
test('scales threshold with accuracy and resets confirmation after gaps',()=>{
  const value=tracker();
  assert.equal(value.update(fix(10,37.5506,126.935,40),10).kind,'on-route');
  assert.equal(value.update(fix(11),11).offCount,1);
  assert.equal(value.update(fix(15),15).offCount,1);
});
test('reroutes from the latest measured GPS position to the unchanged destination',async()=>{
  let now=0;const requests=[];
  const session=new NavigationSession({clock:()=>now,requestRoute:async(a,b)=>{requests.push({a,b});return route(a,b);}});
  await session.plan(origin,destination);session.start();
  for(now=10;now<=12;now++) session.ingest(fix(now));
  await flush();
  assert.equal(requests.length,2);assert.equal(session.reroutes,1);
  assert.deepEqual(requests[1].a,fix(12));assert.deepEqual(requests[1].b,destination);
  assert.deepEqual(session.destination,destination);assert.deepEqual(session.previousRoute.coordinates,path);
});
test('cooldown and an in-flight request prevent reroute storms',async()=>{
  let now=0,requests=0,resolve;
  const session=new NavigationSession({clock:()=>now,requestRoute:async(a,b)=>{requests++;return requests===1 ? route(a,b) : new Promise(done=>{resolve=done;});}});
  await session.plan(origin,destination);session.start();
  for(now=1;now<=7;now++)session.ingest(fix(now));
  assert.equal(requests,1);
  now=8;session.ingest(fix(now));assert.equal(requests,2);
  for(now=9;now<=20;now++)session.ingest(fix(now));
  assert.equal(requests,2);resolve(route(fix(8),destination));await flush();assert.equal(session.reroutes,1);
});
test('late route responses after Stop or a new destination cannot replace the current route',async()=>{
  let now=0,resolve;const calls=[];
  const session=new NavigationSession({clock:()=>now,requestRoute:(a,b,signal)=>{
    calls.push(signal);return calls.length===1?new Promise(done=>{resolve=done;}):Promise.resolve(route(a,b));
  }});
  const old=session.plan(origin,destination);session.stop();assert.equal(calls[0].aborted,true);
  const newDestination={lat:37.56,lon:126.95};await session.plan(origin,newDestination);
  resolve(route());await old;assert.deepEqual(session.destination,newDestination);
  assert.deepEqual(session.route.coordinates[1],newDestination);assert.equal(session.running,false);
});
test('failed reroute preserves the last valid path and retries after the cooldown',async()=>{
  let now=0,calls=0;
  const session=new NavigationSession({clock:()=>now,requestRoute:async(a,b)=>{calls++;if(calls===2)throw new Error('offline');return route(a,b);}});
  await session.plan(origin,destination);session.start();
  for(now=10;now<=12;now++)session.ingest(fix(now));await flush();
  assert.equal(session.phase,'route-error');assert.deepEqual(session.route.coordinates,path);assert.equal(session.reroutes,0);
  for(now=13;now<20;now++)session.ingest(fix(now));assert.equal(calls,2);
  now=20;session.ingest(fix(now));await flush();assert.equal(calls,3);assert.equal(session.reroutes,1);
});
test('stopped GPS is visibly stale and cannot trigger new routes',async()=>{
  let now=0,calls=0;
  const session=new NavigationSession({clock:()=>now,requestRoute:async()=>{calls++;return route();}});
  await session.plan(origin,destination);session.start();now=10;session.ingest(fix(now,37.55));
  now=16;session.tick();assert.equal(session.phase,'gps-lost');assert.equal(calls,1);
  session.stop();session.ingest(fix(17));assert.equal(session.running,false);assert.equal(calls,1);
  session.start();assert.equal(session.fix,null);assert.equal(session.measurement,null);
});
test('arrival requires sustained GPS near the routable endpoint and stops navigation',async()=>{
  let now=0;const session=new NavigationSession({clock:()=>now,requestRoute:async()=>route()});
  await session.plan(origin,destination);session.start();
  for(now=10;now<=12;now++)session.ingest(fix(now,37.55,126.9599));
  assert.equal(session.phase,'arrived');assert.equal(session.running,false);
});
test('invalid endpoint edits cannot keep an earlier route active',async()=>{
  const session=new NavigationSession({requestRoute:async()=>route()});
  await session.plan(origin,destination);await session.plan(origin,origin);
  assert.equal(session.route,null);assert.equal(session.start(),false);
  assert.equal(parseCoordinates('37.55, 126.94').lat,37.55);
  for(const text of ['','37.55,','a,b','91,126','37,200','1,2,3'])assert.equal(parseCoordinates(text),null);
});
