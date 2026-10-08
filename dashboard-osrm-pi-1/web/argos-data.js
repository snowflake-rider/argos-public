(function(root) {
  'use strict';
  var zones = [
    ['Hongdae', 37.5563, 126.9236], ['City Hall', 37.5663, 126.9779],
    ['Jongno', 37.5740, 126.9900], ['Yongsan', 37.5326, 126.9902],
    ['Gangnam', 37.5050, 127.0255], ['Seongsu', 37.5445, 127.0560]
  ];
  function generateSamples(seed) {
    var state = (seed >>> 0) || 805;
    function random() {
      state ^= state << 13; state ^= state >>> 17; state ^= state << 5;
      return (state >>> 0) / 4294967295;
    }
    return Array.from({length: 48}, function(_, index) {
      var zone = zones[index % zones.length];
      var angle = random() * Math.PI * 2;
      var radius = Math.sqrt(random());
      return {
        id: index + 1, zone: zone[0],
        lat: zone[1] + Math.sin(angle) * radius * .009,
        lon: zone[2] + Math.cos(angle) * radius * .012,
        status: index % 8 < 5 ? 'Active' : (index % 8 < 7 ? 'Idle' : 'Review')
      };
    });
  }
  function orderBikeWaypoints(points, allPoints) {
    if(!allPoints) return zones.map(function(zone) { return points.find(function(point) { return point.zone === zone[0]; }); }).filter(Boolean);
    var result = [];
    zones.forEach(function(zone) {
      var remaining = points.filter(function(point) { return point.zone === zone[0]; }).slice();
      while(remaining.length) {
        var previous = result.length ? result[result.length - 1] : {lat:zone[1],lon:zone[2]};
        remaining.sort(function(a,b) {
          function distance(p) { return Math.pow(p.lat-previous.lat,2)+Math.pow((p.lon-previous.lon)*.793,2); }
          return distance(a)-distance(b);
        });
        result.push(remaining.shift());
      }
    });
    return result;
  }
  var exported = {generateSamples: generateSamples,orderBikeWaypoints:orderBikeWaypoints};
  if(typeof module !== 'undefined' && module.exports) module.exports = exported;
  else root.ArgosData = exported;
})(typeof window !== 'undefined' ? window : globalThis);
