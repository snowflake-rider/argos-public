const test = require('node:test');
const assert = require('node:assert/strict');
const {generateSamples,orderBikeWaypoints} = require('../web/argos-data.js');

test('48 reproducible Seoul coordinates distributed across six areas', () => {
  const points = generateSamples(805);
  assert.equal(points.length,48);
  assert.deepEqual(points,generateSamples(805));
  assert.notDeepEqual(points,generateSamples(806));
  assert.equal(new Set(points.map(p=>p.zone)).size,6);
  for(const point of points) {
    assert.ok(point.lat > 37.49 && point.lat < 37.59);
    assert.ok(point.lon > 126.90 && point.lon < 127.08);
  }
});
test('bike overview uses one actual sample from each area', () => {
  const points = generateSamples(805), waypoints = orderBikeWaypoints(points,false);
  assert.equal(waypoints.length,6);
  assert.equal(new Set(waypoints.map(p=>p.zone)).size,6);
  assert.ok(waypoints.every(p=>points.includes(p)));
});
test('full bike route visits every sample exactly once without mutating GPS data', () => {
  const points = generateSamples(805), original = JSON.stringify(points);
  const waypoints = orderBikeWaypoints(points,true);
  assert.equal(waypoints.length,48);
  assert.deepEqual(waypoints.map(p=>p.id).sort((a,b)=>a-b), points.map(p=>p.id));
  assert.equal(JSON.stringify(points),original);
  assert.ok(waypoints.slice(0,8).every(p=>p.zone==='Hongdae'));
});
