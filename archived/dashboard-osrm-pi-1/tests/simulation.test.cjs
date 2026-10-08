const test=require('node:test');
const assert=require('node:assert/strict');
const core=require('../web/navigation-core');
const simulation=require('../web/simulation-core');
const original={coordinates:[{lat:37.55,lon:126.92},{lat:37.55,lon:126.94},{lat:37.56,lon:126.96},{lat:37.56,lon:127.03}],distance:11000,duration:3000,steps:[
  {name:'First road',distance:2000,maneuver:{type:'depart'},geometry:{coordinates:[[126.92,37.55],[126.94,37.55]]}},
  {name:'Second road',distance:3000,maneuver:{type:'turn',modifier:'left'},geometry:{coordinates:[[126.94,37.55],[126.96,37.56]]}},
  {name:'Third road',distance:6000,maneuver:{type:'turn',modifier:'right'},geometry:{coordinates:[[126.96,37.56],[127.03,37.56]]}},
  {name:'',distance:0,maneuver:{type:'arrive'}}
]};
for(const meters of [1000,5000]) {
  test(`${meters/1000} km follows clipped road geometry and finishes exactly at 20 km/h`,()=>{
    const snapshot=JSON.stringify(original), route=simulation.prepareRoute(original,meters);
    assert.ok(Math.abs(simulation.pathLength(route.coordinates)-meters)<0.02);
    assert.equal(route.distance,meters);assert.equal(route.duration,meters===1000 ? 180 : 900);
    assert.equal(route.steps.at(-1).maneuver.type,'arrive');
    assert.ok(Math.abs(route.steps.reduce((sum,step)=>sum+step.distance,0)-meters)<0.02);
    assert.equal(JSON.stringify(original),snapshot,'must not mutate the source route');
    const ride=new simulation.Ride(route);const start=10000;ride.start(start);
    assert.equal(ride.distance,0);
    for(let seconds=1;seconds<ride.duration;seconds++) {
      const value=ride.sample(start+seconds*1000);
      assert.ok(Math.abs(value.distance-seconds*20/3.6)<1e-8);
      assert.equal(value.complete,false);assert.ok(core.nearestOnRoute(value.point,route.coordinates).distance<.01);
    }
    const final=ride.sample(start+ride.duration*1000);
    assert.equal(final.distance,meters);assert.equal(final.remaining,0);assert.equal(final.complete,true);
    assert.ok(core.distance(final.point,route.coordinates.at(-1))<.02);
    assert.deepEqual(ride.sample(start+10000000),final,'must never overshoot or keep advancing');
  });
}
test('elapsed clock handles irregular intervals, skipped ticks, stop and restart',()=>{
  const ride=new simulation.Ride(simulation.prepareRoute(original,1000));ride.start(1000);
  assert.ok(Math.abs(ride.sample(1125).distance-0.125*20/3.6)<1e-10);
  assert.ok(Math.abs(ride.sample(61500).distance-60.5*20/3.6)<1e-10);
  const before=ride.sample(61500);assert.deepEqual(ride.sample(61000),before,'clock regression does not reverse the ride');
  ride.stop();assert.deepEqual(ride.sample(200000),before);
  assert.equal(ride.start(250000).distance,0);assert.equal(ride.state,'running');
  assert.equal(simulation.formatTime(180),'03:00');assert.equal(simulation.formatTime(900),'15:00');
});
test('refuses invalid scenarios and routes shorter than the requested road distance',()=>{
  assert.throws(()=>simulation.prepareRoute(original,2000),/Choose/);
  assert.throws(()=>simulation.prepareRoute(null,1000),/No usable/);
  assert.throws(()=>simulation.prepareRoute({...original,coordinates:original.coordinates.slice(0,2)},5000),/too short/);
});
test('preset rides do not finish early at the normal GPS arrival radius',()=>{
  const route=simulation.prepareRoute(original,1000);
  let now=175;const session=new core.NavigationSession({requestRoute:()=>{},clock:()=>now,canArrive:()=>false});
  session.route=route;session.destination=route.coordinates.at(-1);session.start();
  for(let distance=980;distance<=1000;distance+=5) {
    session.ingest({...core.pointAtDistance(route.coordinates,distance),timestamp:now,accuracy:5});now++;
    assert.equal(session.running,true,'distance controller owns the exact finish');
  }
});
