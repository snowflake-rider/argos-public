(function() {
  'use strict';
  var i18n=window.ArgosI18n, t=i18n.t;
  window.ArgosNavigation={create:function(L,map,getPoints) {
    var core=window.ArgosNavigationCore, simulation=window.ArgosSimulation;
    var scenarioRide=null, preparingScenario=0;
    var simulationDialog=document.getElementById('simulation-dialog');
    var panel=document.getElementById('navigation-panel');
    var origin=document.getElementById('navigation-origin');
    var destination=document.getElementById('navigation-destination');
    var source=document.getElementById('navigation-source');
    var startButton=document.getElementById('navigation-start');
    var stopButton=document.getElementById('navigation-stop');
    var missButton=document.getElementById('navigation-miss');
    var planButton=document.getElementById('navigation-plan');
    var routeLayer=null, previousLayer=null, marker=null, destinationMarker=null;
    var plottedRoute=null, lastTrailTime=null, trail=null, trailPoints=[], markerPosition=null, markerColor=null;
    var activeSource=null, lastSource=null, liveToken='', feedGeneration=0, feedController=null;
    var feedBusy=false, missBusy=false, simDistance=0, simHold=null, visible=false;
    var pane=map.createPane('argos-navigation'); pane.style.zIndex='450';
    var layers=L.layerGroup(), sampleLayer=L.layerGroup().addTo(layers);
    var tracker=new core.NavigationSession({requestRoute:requestRoute,onChange:render,
      canArrive:function() { return !scenarioRide; }});
    function label(id,value) { i18n.text(document.getElementById(id),value); }
    function latLng(point) { return [point.lat,point.lon]; }
    function format(point) { return point.lat.toFixed(6)+', '+point.lon.toFixed(6); }
    function newLine(coordinates,options) {
      return L.polyline(coordinates.map(latLng),Object.assign({pane:'argos-navigation',interactive:false},options)).addTo(layers);
    }
    async function requestJSON(url,signal,headers) {
      var response=await fetch(url,{signal:signal,headers:headers || {},cache:'no-store'});
      if(!response.ok) throw new Error(response.status===401 ? 'GPS API token required or incorrect.' : 'Service unavailable ('+response.status+').');
      return response.json();
    }
    async function requestRoute(from,to,signal) {
      var url='/osrm/route/v1/bike/'+from.lon+','+from.lat+';'+to.lon+','+to.lat+'?overview=full&geometries=geojson&steps=true&alternatives=false&radiuses=500;500';
      var response=await requestJSON(url,AbortSignal.any([signal,AbortSignal.timeout(15000)]));
      if(response.code!=='Ok' || !response.routes || !response.routes.length) throw new Error('No bicycle route.');
      var route=response.routes[0];
      return {coordinates:route.geometry.coordinates.map(function(point) { return {lat:point[1],lon:point[0]}; }),
        distance:route.distance,duration:route.duration,
        steps:route.legs.reduce(function(steps,leg) { return steps.concat(leg.steps); },[])};
    }
    function stopFeed() {
      feedGeneration++; if(feedController) feedController.abort(); feedController=null;
      feedBusy=false; activeSource=null; liveToken=''; document.getElementById('navigation-token').value='';
      simHold=null; missBusy=false; preparingScenario=0;
      if(scenarioRide) scenarioRide.stop();
    }
    function stop(message) { stopFeed(); tracker.stop(message); }
    function clearTrail() {
      if(trail) layers.removeLayer(trail);
      trail=null; trailPoints=[]; lastTrailTime=null;
    }
    function fitRoute(route) {
      var left=map.getSize().x>760 ? panel.offsetWidth+35 : 25;
      map.stop(); map.fitBounds(L.latLngBounds(route.coordinates.map(latLng)),{paddingTopLeft:[left,30],paddingBottomRight:[35,30],maxZoom:15,animate:false});
    }
    function render() {
      var state=tracker, routeChanged=state.route!==plottedRoute;
      label('navigation-status',state.message);
      if(panel.dataset.state!==state.phase) panel.dataset.state=state.phase;
      label('navigation-reroutes',String(state.reroutes));
      label('navigation-offset',state.measurement ? Math.round(state.measurement.offset)+' m' : '—');
      label('navigation-position',state.fix ? format(state.fix)+(state.phase==='gps-lost' ? ' (stale)' : '') : 'Waiting for GPS');
      label('navigation-target',state.destination ? format(state.destination) : 'Not set');
      label('navigation-remaining',state.measurement ? (state.measurement.remaining/1000).toFixed(2)+' km' : '—');
      var displayedSource=activeSource || lastSource;
      renderScenario();
      if(scenarioRide) label('navigation-mode','SIMULATION / 20 KM/H / '+(scenarioRide.state==='complete' ? 'COMPLETE' : state.running ? 'RIDING' : 'STOPPED'));
      else label('navigation-mode',displayedSource==='live' ? 'LIVE PI GPS'+(state.running ? '' : ' / STOPPED') : displayedSource==='simulation' ? 'SIMULATION / SYNTHETIC GPS'+(state.running ? ' / 6× SPEED' : ' / STOPPED') : 'BICYCLE NAVIGATION');
      startButton.disabled=!state.route || state.pending || state.running;
      stopButton.disabled=!state.running && !state.pending;
      missButton.disabled=activeSource!=='simulation' || !state.running || state.pending || missBusy || !!simHold;
      planButton.disabled=state.running || state.pending;
      origin.disabled=destination.disabled=source.disabled=state.running || state.pending;
      document.getElementById('navigation-token').disabled=state.running || state.pending;
      if(state.route && state.route!==plottedRoute) {
        if(previousLayer) layers.removeLayer(previousLayer);
        if(routeLayer) layers.removeLayer(routeLayer);
        if(state.previousRoute) previousLayer=newLine(state.previousRoute.coordinates,{color:'#72869d',weight:4,opacity:.7,dashArray:'7 7'});
        routeLayer=newLine(state.route.coordinates,{color:'#2679e8',weight:7,opacity:.95});
        plottedRoute=state.route; simDistance=0; simHold=null;
        label('navigation-summary',(state.route.distance/1000).toFixed(2)+' km · '+Math.ceil(state.route.duration/60)+' min · bicycle');
        if(destinationMarker) layers.removeLayer(destinationMarker);
        destinationMarker=L.circleMarker(latLng(state.destination),{pane:'argos-navigation',radius:10,color:'#152234',weight:3,fillColor:'#ff9d42',fillOpacity:1}).addTo(layers).bindTooltip(t('Destination (unchanged)'),{direction:'top'});
        if(visible) fitRoute(state.route);
      } else if(!state.route && plottedRoute) {
        if(routeLayer) layers.removeLayer(routeLayer);
        if(previousLayer) layers.removeLayer(previousLayer);
        if(destinationMarker) layers.removeLayer(destinationMarker);
        routeLayer=previousLayer=destinationMarker=plottedRoute=null;
        label('navigation-summary','No route planned');
      }
      if(state.fix) {
        if(!marker) marker=L.circleMarker(latLng(state.fix),{pane:'argos-navigation',radius:10,color:'#fff',weight:3,fillColor:'#00a58b',fillOpacity:1}).addTo(layers).bindTooltip(t('Current GPS'),{direction:'top'});
        // Rerenders caused by status or locale changes do not move the GPS marker.
        var position=format(state.fix), color=state.phase==='gps-lost' ? '#8491a2' : '#00a58b';
        if(position!==markerPosition || routeChanged) { marker.setLatLng(latLng(state.fix)).bringToFront(); markerPosition=position; }
        if(color!==markerColor) { marker.setStyle({fillColor:color}); markerColor=color; }
        if(state.fix.timestamp!==lastTrailTime) {
          // A gap starts a new visible trail; never invent a line across missing fixes.
          if(lastTrailTime && state.fix.timestamp-lastTrailTime>5) clearTrail();
          var previous=trailPoints[trailPoints.length-1], next=latLng(state.fix);
          // Identical fresh fixes still reach the reroute/arrival detector, but add no pixels.
          if(!previous || previous[0]!==next[0] || previous[1]!==next[1]) {
            trailPoints.push(next);
            if(!trail) trail=L.polyline(trailPoints,{pane:'argos-navigation',color:'#eab437',weight:3,opacity:.9,interactive:false}).addTo(layers);
            else if(trailPoints.length>2000) { trailPoints.splice(0,250); trail.setLatLngs(trailPoints); }
            else trail.addLatLng(next);
          }
          lastTrailTime=state.fix.timestamp;
        }
        updateInstruction();
      }
      if(scenarioRide && scenarioRide.state==='complete') label('navigation-instruction','Ride complete. Choose another scenario or restart.');
      if(state.phase==='arrived') { stopFeed(); label('navigation-instruction','Arrived at the routable destination.'); }
    }
    function updateInstruction() {
      if(!tracker.route || !tracker.fix) return;
      var traveled=tracker.measurement ? tracker.measurement.along : 0;
      var cumulative=0, selected=null;
      // OSRM steps mark maneuver starts. Show the next maneuver along the route.
      tracker.route.steps.some(function(step,index) {
        if(index && cumulative>traveled+5) { selected={step:step,meters:cumulative-traveled}; return true; }
        cumulative+=step.distance; return false;
      });
      if(!selected) { label('navigation-instruction','Continue to the destination.'); return; }
      var action;
      try { action=window.argosFormatInstruction(selected.step); }
      catch(_) { action=t('Continue to the destination.'); }
      label('navigation-instruction','In '+Math.round(selected.meters)+' m: '+action);

    }
    function updateSamples() {
      var points=getPoints();
      document.getElementById('simulation-1km').disabled=document.getElementById('simulation-5km').disabled=points.length<2;
      var list=document.getElementById('navigation-samples'); list.replaceChildren(); sampleLayer.clearLayers();
      points.forEach(function(point) {
        var option=document.createElement('option'); option.value=format(point); option.label=t('Sample '+point.id)+' · '+t(point.zone); list.appendChild(option);
        var popup=document.createElement('div'); popup.className='sample-popup';
        var title=document.createElement('strong'); title.textContent=t('Sample '+point.id)+' / '+t(point.zone); popup.appendChild(title);
        var coordinates=document.createElement('p'); coordinates.textContent=format(point); popup.appendChild(coordinates);
        ['origin','destination'].forEach(function(endpoint) {
          var button=document.createElement('button'); button.textContent=t('Set '+endpoint);
          button.addEventListener('click',function() {
            stop('Endpoint changed. Plan a new route.'); scenarioRide=null; lastSource=null; tracker.route=null; tracker.destination=null; tracker.previousRoute=null;
            document.getElementById('navigation-'+endpoint).value=format(point); render(); map.closePopup();
          });
          popup.appendChild(button);
        });
        L.circleMarker(latLng(point),{pane:'argos-navigation',radius:5,color:'#fff',weight:1,fillColor:'#786ce7',fillOpacity:.8}).addTo(sampleLayer).bindPopup(popup);
      });
      if(!origin.value && points.length) origin.value=format(points[0]);
      if(!destination.value && points.length>1) destination.value=format(points[points.length-1]);
    }
    window.addEventListener('argos-language-changed',function() {
      updateSamples(); render();
      if(marker) marker.setTooltipContent(t('Current GPS'));
      if(destinationMarker) destinationMarker.setTooltipContent(t('Destination (unchanged)'));
    });
    function show() {
      window.argosNavigationActive=true; map.closePopup();
      visible=true; panel.hidden=false; document.body.classList.add('navigation-open');
      document.getElementById('navigation-button').setAttribute('aria-expanded','true'); layers.addTo(map); updateSamples();
      if(tracker.route) fitRoute(tracker.route);
      render();
    }
    function close() {
      window.argosNavigationActive=false;
      stop(); scenarioRide=null; lastSource=null; visible=false; panel.hidden=true; document.body.classList.remove('navigation-open');
      document.getElementById('navigation-button').setAttribute('aria-expanded','false'); map.removeLayer(layers);
    }
    async function plan() {
      scenarioRide=null; lastSource=null;
      var enteredToken=document.getElementById('navigation-token').value;
      stopFeed(); document.getElementById('navigation-token').value=enteredToken;
      clearTrail(); if(marker) layers.removeLayer(marker); marker=null; markerPosition=markerColor=null;
      var from=core.parseCoordinates(origin.value), to=core.parseCoordinates(destination.value);
      // The deployed bicycle graph covers Seoul; do not silently snap far-away inputs.
      function inSeoul(point) { return point && point.lat>=37.3 && point.lat<=37.8 && point.lon>=126.5 && point.lon<=127.4; }
      if(!inSeoul(from) || !inSeoul(to)) {
        tracker.stop('Enter Seoul coordinates as latitude, longitude.'); tracker.route=null; tracker.destination=null; tracker.previousRoute=null; render(); return;
      }
      await tracker.plan(from,to);
    }
    async function pollLive(generation) {
      if(feedBusy || !tracker.running || activeSource!=='live') return;
      feedBusy=true; var controller=new AbortController(); feedController=controller;
      try {
        var data=await requestJSON('/api/gps',AbortSignal.any([controller.signal,AbortSignal.timeout(4000)]),{Authorization:'Bearer '+liveToken});
        if(generation!==feedGeneration || !tracker.running) return;
        if(data.mode!=='GPS') { tracker.unavailable('The Pi feed is a replay, not live GPS.'); return; }
        if(data.stale || !data.fix_valid || !data.position) { tracker.unavailable('Pi GPS has no fresh valid fix. Waiting for the receiver…'); return; }
        var fix=data.position;
        if(fix.lat<37.3 || fix.lat>37.8 || fix.lon<126.5 || fix.lon>127.4) { tracker.unavailable('GPS is outside this Seoul bicycle graph.'); return; }
        tracker.ingest(fix);
      } catch(error) {
        if(generation===feedGeneration && tracker.running) tracker.unavailable(error.message);
      } finally { if(generation===feedGeneration) { feedBusy=false; feedController=null; } }
    }
    function simulate() {
      if(!tracker.running || activeSource!=='simulation' || !tracker.route) return;
      var point;
      if(simHold) point=simHold;
      else {
        if(!tracker.pending) simDistance+=30;
        point=core.pointAtDistance(tracker.route.coordinates,simDistance);
      }
      tracker.ingest({lat:point.lat,lon:point.lon,timestamp:Date.now()/1000,accuracy:5,fix_valid:true});
    }
    async function missTurn() {
      if(activeSource!=='simulation' || !tracker.running || tracker.pending || missBusy) return;
      missBusy=true; render(); label('navigation-status','Finding a nearby road for the simulated missed turn…');
      var generation=feedGeneration, current=tracker.fix || tracker.route.coordinates[0];
      try {
        var attempts=[[.0022,0],[-.0022,0],[0,.0032],[0,-.0032]];
        var candidate=null;
        for(var i=0;i<attempts.length;i++) {
          if(generation!==feedGeneration || !tracker.running) return;
          var nearby={lat:current.lat+attempts[i][0],lon:current.lon+attempts[i][1]};
          var data=await requestJSON('/osrm/nearest/v1/bike/'+nearby.lon+','+nearby.lat+'?number=1',AbortSignal.timeout(4000));
          if(generation!==feedGeneration || !tracker.running) return;
          if(data.code==='Ok' && data.waypoints.length) {
            var location=data.waypoints[0].location;
            var point={lat:location[1],lon:location[0]};
            var offset=core.nearestOnRoute(point,tracker.route.coordinates).distance;
            if(offset>90 && core.distance(point,current)<600) { candidate=point; break; }
          }
        }
        if(!candidate) { label('navigation-status','No suitable nearby road found. Ride a little further and try again.'); return; }
        simHold=candidate;
        // This explicit demo relocation bypasses only the motion-jump filter.
        // The normal three-fix deviation detector still has to trigger rerouting.
        tracker.tracker.resetMotion(); clearTrail(); simulate();
      } catch(error) { if(generation===feedGeneration) label('navigation-status','Could not prepare the missed-turn demo: '+error.message); }
      finally { if(generation===feedGeneration) { missBusy=false; missButton.disabled=!tracker.running || tracker.pending || !!simHold; } }
    }
    function start() {
      if(scenarioRide) { startScenario(); return; }
      if(!tracker.route || tracker.pending) return;
      var token=document.getElementById('navigation-token').value.trim();
      if(source.value==='live' && !token) { label('navigation-status','Enter the existing Pi GPS API token to use the live receiver.'); return; }
      stopFeed(); clearTrail(); simDistance=0;
      if(marker) layers.removeLayer(marker); marker=null; markerPosition=markerColor=null;
      activeSource=source.value; lastSource=activeSource; liveToken=token;
      document.getElementById('navigation-settings').open=false; panel.scrollTop=0;
      label('navigation-instruction','Waiting for a fresh GPS fix…'); tracker.start();
      if(activeSource==='simulation') simulate(); else void pollLive(feedGeneration);
    }
    function renderScenario() {
      var isScenario=!!scenarioRide || !!preparingScenario;
      label('navigation-title',isScenario ? 'Ride simulation' : 'GPS rerouting');
      document.getElementById('simulation-progress').hidden=!scenarioRide;
      document.getElementById('navigation-settings').hidden=isScenario;
      planButton.hidden=missButton.hidden=isScenario;
      document.getElementById('navigation-miss-help').hidden=isScenario;
      document.getElementById('navigation-reroute-help').hidden=isScenario;
      document.querySelector('.navigation-metrics').hidden=isScenario;
      label('navigation-start',scenarioRide ? 'Restart simulation' : 'Start GPS');
      if(!scenarioRide) return;
      label('simulation-distance',(scenarioRide.distance/1000).toFixed(2)+' / '+(scenarioRide.target/1000).toFixed(2)+' km');
      label('simulation-elapsed',simulation.formatTime(scenarioRide.elapsed));
      label('simulation-time-left',simulation.formatTime(Math.ceil(scenarioRide.duration-scenarioRide.elapsed)));
      var progress=document.getElementById('simulation-progress-bar');
      progress.max=scenarioRide.target; progress.value=scenarioRide.distance;
    }
    async function launchScenario(meters) {
      var points=getPoints(); if(points.length<2) return;
      simulationDialog.close(); stop(); scenarioRide=null; lastSource=null;
      clearTrail(); if(marker) layers.removeLayer(marker); marker=null; markerPosition=markerColor=null;
      tracker.route=null; tracker.previousRoute=null; tracker.destination=null; tracker.fix=null; tracker.measurement=null;
      tracker.reroutes=0; tracker.pending=true; tracker.phase='planning'; preparingScenario=meters;
      tracker.message='Preparing the '+(meters/1000)+' km ride…';
      label('navigation-instruction','Calculating bicycle route…'); show();
      var from=points[0];
      var farthest=points.reduce(function(best,point) { return core.distance(from,point)>core.distance(from,best) ? point : best; },points[1]);
      var generation=feedGeneration, controller=new AbortController(); feedController=controller;
      try {
        var fullRoute=await requestRoute(from,farthest,controller.signal);
        if(generation!==feedGeneration) return;
        var route=simulation.prepareRoute(fullRoute,meters);
        scenarioRide=new simulation.Ride(route); preparingScenario=0;
        tracker.route=route; tracker.destination=Object.assign({},route.coordinates[route.coordinates.length-1]);
        tracker.tracker.reset(); tracker.tracker.setRoute(route.coordinates);
        tracker.pending=false; tracker.phase='ready'; feedController=null;
        origin.value=format(route.coordinates[0]); destination.value=format(tracker.destination);
        render(); startScenario();
      } catch(error) {
        if(generation!==feedGeneration) return;
        preparingScenario=0; tracker.pending=false; feedController=null; tracker.phase='route-error';
        tracker.message='Could not start simulation: '+error.message; render();
      }
    }
    function startScenario() {
      if(!scenarioRide || !tracker.route || tracker.pending) return;
      stopFeed(); clearTrail();
      if(marker) layers.removeLayer(marker); marker=null; markerPosition=markerColor=null;
      scenarioRide.start(performance.now()); activeSource='ride'; lastSource='ride';
      tracker.start(); panel.scrollTop=0; simulateScenario();
    }
    function simulateScenario() {
      if(!scenarioRide || !tracker.running || activeSource!=='ride') return;
      var sample=scenarioRide.sample(performance.now());
      tracker.ingest({lat:sample.point.lat,lon:sample.point.lon,timestamp:Date.now()/1000,accuracy:5,fix_valid:true,speed_kmh:20});
      if(sample.complete) {
        stop('Simulation complete: '+(scenarioRide.target/1000)+' km at 20 km/h.');
        label('navigation-instruction','Ride complete. Choose another scenario or restart.');
      }
    }
    document.getElementById('simulation-button').addEventListener('click',function() { simulationDialog.showModal(); });
    document.getElementById('simulation-close').addEventListener('click',function() { simulationDialog.close(); });
    document.getElementById('simulation-1km').addEventListener('click',function() { void launchScenario(1000); });
    document.getElementById('simulation-5km').addEventListener('click',function() { void launchScenario(5000); });
    document.getElementById('navigation-button').addEventListener('click',function() {
      if(scenarioRide || preparingScenario) { stop(); scenarioRide=null; lastSource=null; show(); }
      else if(visible) close(); else show();
    });
    document.getElementById('navigation-close').addEventListener('click',close);
    planButton.addEventListener('click',plan); startButton.addEventListener('click',start);
    stopButton.addEventListener('click',function() { stop('GPS navigation stopped.'); });
    missButton.addEventListener('click',missTurn);
    source.addEventListener('change',function() { document.getElementById('navigation-token-label').hidden=source.value!=='live'; });
    [origin,destination].forEach(function(input) { input.addEventListener('input',function() {
      stopFeed(); tracker.stop('Endpoint changed. Plan a new route.');
      tracker.route=null; tracker.destination=null; tracker.previousRoute=null; render();
    }); });
    setInterval(function() {
      tracker.tick();
      if(activeSource==='ride') simulateScenario();
      else if(activeSource==='simulation') simulate();
      else if(activeSource==='live') void pollLive(feedGeneration);
    },1000);
    return {show:show,close:close,updateSamples:updateSamples,setSamplesVisible:function(showSamples) {
      if(showSamples) sampleLayer.addTo(layers); else layers.removeLayer(sampleLayer);
    }};
  }};
})();
