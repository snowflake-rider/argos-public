(function(root) {
  'use strict';
  var navigation=typeof module!=='undefined' && module.exports ? require('./navigation-core.js') : root.ArgosNavigationCore;
  var SPEED_KMH=20, SPEED_MPS=SPEED_KMH/3.6;

  function pathLength(coordinates) {
    var length=0;
    for(var i=1;i<coordinates.length;i++) length+=navigation.distance(coordinates[i-1],coordinates[i]);
    return length;
  }

  // Clip an existing OSRM road geometry, including an interpolated end on its last segment.
  // Distances are measured along the road polyline, never as a straight-line endpoint radius.
  function prepareRoute(route,meters) {
    if(meters!==1000 && meters!==5000) throw new Error('Choose the 1 km or 5 km scenario.');
    if(!route || !Array.isArray(route.coordinates) || route.coordinates.length<2 || !route.coordinates.every(navigation.validPoint)) throw new Error('No usable simulation route.');
    var available=pathLength(route.coordinates);
    if(available<meters) throw new Error('The bicycle route is too short for this scenario.');
    var coordinates=[Object.assign({},route.coordinates[0])], remaining=meters;
    for(var i=1;i<route.coordinates.length;i++) {
      var a=route.coordinates[i-1], b=route.coordinates[i], length=navigation.distance(a,b);
      if(!length) continue;
      if(length>=remaining) {
        var fraction=remaining/length;
        coordinates.push({lat:a.lat+(b.lat-a.lat)*fraction,lon:a.lon+(b.lon-a.lon)*fraction});
        break;
      }
      coordinates.push(Object.assign({},b)); remaining-=length;
    }
    var steps=[], traveled=0;
    (route.steps || []).some(function(step) {
      if(traveled>=meters || step.maneuver.type==='arrive') return true;
      // OSRM's per-step geometry keeps maneuver positions aligned with the clipped path.
      var geometry=step.geometry && step.geometry.coordinates;
      var length=geometry && geometry.length>1 ? pathLength(geometry.map(function(p){return {lat:p[1],lon:p[0]};})) : step.distance;
      var distance=Math.min(length,meters-traveled);
      steps.push(Object.assign({},step,{distance:distance})); traveled+=length;
      return traveled>=meters;
    });
    var end=coordinates[coordinates.length-1];
    steps.push({distance:0,duration:0,name:'',mode:'cycling',maneuver:{type:'arrive',location:[end.lon,end.lat]},intersections:[]});
    return {coordinates:coordinates,distance:meters,duration:meters/SPEED_MPS,steps:steps};
  }

  function Ride(route) {
    this.route=route; this.target=route.distance; this.duration=this.target/SPEED_MPS;
    this.elapsed=0; this.distance=0; this.state='ready'; this.startedAt=null;
  }
  Ride.prototype.start=function(now) {
    this.startedAt=now; this.elapsed=0; this.distance=0; this.state='running';
    return this.sample(now);
  };
  Ride.prototype.sample=function(now) {
    if(this.state==='running') {
      // A monotonic clock keeps speed independent of timer drift or tick frequency.
      this.elapsed=Math.min(this.duration,Math.max(this.elapsed,(now-this.startedAt)/1000));
      this.distance=Math.min(this.target,this.elapsed*SPEED_MPS);
      if(this.elapsed>=this.duration) { this.distance=this.target; this.state='complete'; }
    }
    return {point:navigation.pointAtDistance(this.route.coordinates,this.distance),distance:this.distance,
      elapsed:this.elapsed,remaining:this.target-this.distance,complete:this.state==='complete'};
  };
  Ride.prototype.stop=function() { if(this.state==='running') this.state='stopped'; };
  function formatTime(seconds) {
    seconds=Math.floor(Math.max(0,seconds));
    return String(Math.floor(seconds/60)).padStart(2,'0')+':'+String(seconds%60).padStart(2,'0');
  }
  var exported={SPEED_KMH:SPEED_KMH,SPEED_MPS:SPEED_MPS,pathLength:pathLength,prepareRoute:prepareRoute,Ride:Ride,formatTime:formatTime};
  if(typeof module!=='undefined' && module.exports) module.exports=exported;
  else root.ArgosSimulation=exported;
})(typeof window!=='undefined' ? window : globalThis);
