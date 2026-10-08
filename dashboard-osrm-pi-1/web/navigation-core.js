(function(root) {
  'use strict';
  var EARTH = 6371000;
  var RAD = Math.PI / 180;
  function validPoint(point) {
    return !!point && Number.isFinite(point.lat) && Number.isFinite(point.lon) &&
      Math.abs(point.lat) <= 90 && Math.abs(point.lon) <= 180;
  }
  function distance(a, b) {
    var x = (b.lon - a.lon) * RAD * Math.cos((a.lat + b.lat) * RAD / 2);
    var y = (b.lat - a.lat) * RAD;
    return EARTH * Math.hypot(x, y);
  }
  function interpolate(a, b, fraction) {
    return {lat:a.lat + (b.lat-a.lat)*fraction, lon:a.lon + (b.lon-a.lon)*fraction};
  }
  function nearestOnRoute(point, coordinates) {
    var best = {distance:Infinity, along:0, remaining:0, point:null};
    var total = 0;
    for(var i=1; i<coordinates.length; i++) {
      var a=coordinates[i-1], b=coordinates[i];
      var scale = EARTH * RAD;
      var ax=(a.lon-point.lon)*scale*Math.cos(point.lat*RAD), ay=(a.lat-point.lat)*scale;
      var bx=(b.lon-point.lon)*scale*Math.cos(point.lat*RAD), by=(b.lat-point.lat)*scale;
      var dx=bx-ax, dy=by-ay, squared=dx*dx+dy*dy;
      var fraction=squared ? Math.max(0,Math.min(1,-(ax*dx+ay*dy)/squared)) : 0;
      var offset=Math.hypot(ax+fraction*dx,ay+fraction*dy);
      var length=distance(a,b);
      if(offset < best.distance) best={distance:offset,along:total+fraction*length,point:interpolate(a,b,fraction)};
      total += length;
    }
    best.remaining=Math.max(0,total-best.along);
    return best;
  }
  function pointAtDistance(coordinates, meters) {
    for(var i=1;i<coordinates.length;i++) {
      var length=distance(coordinates[i-1],coordinates[i]);
      if(length && meters<=length) return interpolate(coordinates[i-1],coordinates[i],Math.max(0,meters)/length);
      meters-=length;
    }
    return coordinates[coordinates.length-1];
  }
  function parseCoordinates(value) {
    var pieces=value.trim().split(',');
    if(pieces.length!==2 || pieces.some(function(piece) { return !piece.trim(); })) return null;
    var point={lat:Number(pieces[0]),lon:Number(pieces[1])};
    return validPoint(point) ? point : null;
  }

  function Tracker() { this.coordinates=[]; this.reset(); }
  Tracker.prototype.reset=function() {
    this.lastFix=null; this.lastTimestamp=-Infinity; this.offCount=0; this.offSince=null; this.arrivalCount=0;
  };
  Tracker.prototype.setRoute=function(coordinates) {
    this.coordinates=coordinates; this.offCount=0; this.offSince=null; this.arrivalCount=0;
  };
  Tracker.prototype.resetMotion=function() { this.lastFix=null; this.offCount=0; this.offSince=null; };
  Tracker.prototype.update=function(fix,now) {
    var reason;
    if(!validPoint(fix) || fix.fix_valid===false || !Number.isFinite(fix.timestamp)) reason='No valid GPS fix';
    else if(now-fix.timestamp>5 || fix.timestamp-now>2) reason='GPS fix is stale';
    else if(fix.timestamp<=this.lastTimestamp) return {kind:'ignored',reason:'Duplicate or out-of-order GPS fix'};
    else if(fix.accuracy!=null && (!Number.isFinite(fix.accuracy) || fix.accuracy<0 || fix.accuracy>50)) reason='GPS accuracy is too low';
    else if(this.lastFix && distance(this.lastFix,fix)>Math.max(150,(fix.timestamp-this.lastFix.timestamp)*20+2*(fix.accuracy||0))) reason='GPS jump rejected';
    if(reason) { this.offCount=0; this.offSince=null; this.arrivalCount=0; return {kind:'rejected',reason:reason}; }
    if(this.lastFix && fix.timestamp-this.lastFix.timestamp>3) { this.offCount=0; this.offSince=null; this.arrivalCount=0; }
    this.lastFix=Object.assign({},fix); this.lastTimestamp=fix.timestamp;
    var near=nearestOnRoute(fix,this.coordinates);
    var threshold=Math.max(40,2*(fix.accuracy||0));
    var endpoint=this.coordinates[this.coordinates.length-1];
    if(endpoint && distance(fix,endpoint)<25 && near.remaining<60) this.arrivalCount++;
    else this.arrivalCount=0;
    if(near.distance>threshold) {
      if(!this.offCount) this.offSince=fix.timestamp;
      this.offCount++;
    } else { this.offCount=0; this.offSince=null; }
    var kind=this.arrivalCount>=3 ? 'arrived' : this.offCount>=3 && fix.timestamp-this.offSince>=2 ? 'reroute' : this.offCount ? 'confirming' : 'on-route';
    return {kind:kind,offset:near.distance,remaining:near.remaining,along:near.along,threshold:threshold,offCount:this.offCount};
  };

  function NavigationSession(options) {
    this.requestRoute=options.requestRoute; this.onChange=options.onChange || function() {};
    this.clock=options.clock || function() { return Date.now()/1000; };
    this.canArrive=options.canArrive || function() { return true; };
    this.generation=0; this.controller=null; this.tracker=new Tracker();
    this.running=false; this.pending=false; this.route=null; this.previousRoute=null;
    this.destination=null; this.fix=null; this.measurement=null; this.reroutes=0;
    this.phase='idle'; this.message='Choose an origin and destination.'; this.lastAttempt=-Infinity;
  }
  NavigationSession.prototype.emit=function() { this.onChange(this); };
  NavigationSession.prototype.stop=function(message) {
    this.generation++; if(this.controller) this.controller.abort();
    this.controller=null; this.pending=false; this.running=false;
    this.phase=this.route ? 'stopped' : 'idle'; this.message=message || 'GPS navigation stopped.'; this.emit();
  };
  NavigationSession.prototype.plan=async function(origin,destination) {
    this.stop();
    this.route=null; this.previousRoute=null; this.destination=null; this.fix=null; this.measurement=null;
    if(!validPoint(origin) || !validPoint(destination) || distance(origin,destination)<30) {
      this.phase='route-error'; this.message='Enter two different GPS coordinates at least 30 m apart.'; this.emit(); return false;
    }
    this.destination=Object.assign({},destination);
    this.fix=null; this.measurement=null; this.reroutes=0; this.tracker.reset();
    return this.calculate(origin,false);
  };
  NavigationSession.prototype.calculate=async function(origin,reroute) {
    if(this.pending || !this.destination) return false;
    var generation=this.generation, controller=new AbortController();
    this.controller=controller; this.pending=true; this.lastAttempt=this.clock();
    this.phase=reroute ? 'rerouting' : 'planning';
    this.message=reroute ? 'Off route confirmed. Calculating a new bicycle route…' : 'Calculating bicycle route…'; this.emit();
    try {
      var route=await this.requestRoute(Object.assign({},origin),Object.assign({},this.destination),controller.signal);
      if(generation!==this.generation) return false;
      if(!route || !Array.isArray(route.coordinates) || route.coordinates.length<2 || !route.coordinates.every(validPoint)) throw new Error('OSRM returned no usable route.');
      this.previousRoute=reroute ? this.route : null;
      this.route=route; this.tracker.setRoute(route.coordinates);
      if(reroute) this.reroutes++;
      this.pending=false; this.controller=null;
      this.phase=this.running ? 'navigating' : 'ready';
      this.message=reroute ? 'New route ready. Destination unchanged.' : 'Route ready. Start GPS to begin navigation.';
      this.emit(); return true;
    } catch(error) {
      if(generation!==this.generation) return false;
      this.pending=false; this.controller=null; this.phase='route-error';
      this.message=this.route ? 'OSRM unavailable. Keeping the previous route; retrying after the cooldown.' : 'Route unavailable. Check the coordinates and local OSRM service.';
      this.emit(); return false;
    }
  };
  NavigationSession.prototype.start=function() {
    if(!this.route || this.pending) return false;
    this.tracker.reset(); this.tracker.setRoute(this.route.coordinates);
    this.running=true; this.fix=null; this.measurement=null; this.phase='awaiting-gps'; this.message='Waiting for a fresh GPS fix…'; this.emit(); return true;
  };
  NavigationSession.prototype.unavailable=function(message) {
    if(!this.running) return;
    this.tracker.offCount=0; this.tracker.offSince=null;
    this.phase='gps-lost'; this.message=message || 'GPS unavailable. Rerouting is paused.'; this.emit();
  };
  NavigationSession.prototype.ingest=function(fix) {
    if(!this.running) return {kind:'ignored'};
    var result=this.tracker.update(fix,this.clock());
    if(result.kind==='ignored') return result;
    if(result.kind==='rejected') { this.unavailable(result.reason+'. Rerouting is paused.'); return result; }
    this.fix=Object.assign({},fix); this.measurement=result;
    if(result.kind==='arrived' && this.canArrive()) {
      this.stop('Arrived at the routable destination.'); this.phase='arrived'; this.emit(); return result;
    }
    if(result.kind==='reroute' && !this.pending && this.clock()-this.lastAttempt>=8) {
      void this.calculate(this.fix,true); return result;
    }
    if(!this.pending) {
      this.phase='navigating';
      this.message=result.kind==='confirming' ? 'Possible missed turn: '+result.offCount+'/3 fixes outside the route.' :
        result.kind==='reroute' ? 'Off route. Waiting for the reroute cooldown.' : 'Following the bicycle route.';
    }
    this.emit(); return result;
  };
  NavigationSession.prototype.tick=function() {
    if(this.running && this.fix && this.clock()-this.fix.timestamp>5 && this.phase!=='gps-lost') this.unavailable('GPS updates stopped. Rerouting is paused.');
  };
  var exported={validPoint:validPoint,distance:distance,nearestOnRoute:nearestOnRoute,pointAtDistance:pointAtDistance,parseCoordinates:parseCoordinates,Tracker:Tracker,NavigationSession:NavigationSession};
  if(typeof module!=='undefined' && module.exports) module.exports=exported;
  else root.ArgosNavigationCore=exported;
})(typeof window!=='undefined' ? window : globalThis);
