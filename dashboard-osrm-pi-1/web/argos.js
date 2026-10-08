(function() {
  'use strict';
  var i18n=window.ArgosI18n, t=i18n.t;
  function label(element,value) { i18n.text(element,value); }
  var dialog = document.getElementById('resources-dialog');
  var resourcesButton = document.getElementById('resources-button');
  var resourceCards = {};
  var resourceDefinitions = [
    ['cpu','CPU usage'],['ram','RAM used'],['temp','CPU temperature'],['power','Board power'],
    ['wifi_rx','Wi-Fi in'],['wifi_tx','Wi-Fi out'],['link','Wi-Fi link rate'],['signal','Wi-Fi signal'],
    ['disk','Disk usage'],['app','Pi browser RAM (PSS)'],['ethernet','Ethernet in + out'],['uptime','Uptime'],
    ['osrm','OSRM engine RAM'],['server','Web server RAM']
  ];
  function createElement(tag, content, parent) {
    var element = document.createElement(tag);
    if(content) label(element,content);
    if(parent) parent.appendChild(element);
    return element;
  }
  resourceDefinitions.forEach(function(item) {
    var card = createElement('article','',document.getElementById('resource-grid'));
    card.className = 'metric-card';
    createElement('h3',item[1],card);
    resourceCards[item[0]] = [createElement('strong','Loading…',card), createElement('p','',card), createElement('p','',card)];
  });
  async function refreshResources() {
    if(!dialog.open || document.hidden) return;
    var state = document.getElementById('resource-state');
    try {
      var response = await fetch('/api/resources',{signal:AbortSignal.timeout(4000)});
      if(!response.ok) throw new Error('Resource collector unavailable');
      var frame = await response.json();
      if(frame.age_seconds > 4) throw new Error('Resource data is stale');
      Object.keys(resourceCards).forEach(function(key) {
        var value = frame.cards[key] || {value:'Unavailable',detail:'Sensor is not exposed',extra:''};
        label(resourceCards[key][0],value.value);
        if(key==='signal' && value.detail!=='SSID unavailable' && value.detail!=='No associated access point') {
          delete resourceCards[key][1].dataset.i18n;
          if(resourceCards[key][1].textContent!==value.detail) resourceCards[key][1].textContent=value.detail;
        } else label(resourceCards[key][1],value.detail);
        label(resourceCards[key][2],value.extra);
      });
      label(state,'LIVE / 1s collection / updated ' + frame.age_seconds.toFixed(0) + 's ago');
      state.classList.remove('is-error');
      label(document.getElementById('resource-health'),frame.health);
    } catch(error) {
      label(state,error.message);
      state.classList.add('is-error');
      Object.values(resourceCards).forEach(function(labels) { label(labels[0],'Unavailable'); label(labels[1],'Waiting for fresh readings'); label(labels[2],''); });
    }
  }
  resourcesButton.addEventListener('click',function() { dialog.showModal(); refreshResources(); });
  document.getElementById('resources-close').addEventListener('click',function() { dialog.close(); });
  setInterval(refreshResources,2000);
  window.addEventListener('argos-language-changed',function() { refreshResources(); refreshBackend(); });
  async function refreshBackend() {
    if(document.hidden) return;
    var status = document.getElementById('backend-status');
    try {
      var response = await fetch('/api/health',{signal:AbortSignal.timeout(5000)});
      var result = await response.json();
      label(status,result.ok ? 'Local bicycle OSRM / Seoul / 48 synthetic samples' : 'OSRM backend unavailable / map and samples still usable');
      status.classList.toggle('is-error',!result.ok);
    } catch(error) { label(status,'Web server is not reachable'); status.classList.add('is-error'); }
  }
  refreshBackend();
  setInterval(refreshBackend,15000);

  window.argosReady = async function(L, map, routing) {
    var samples = L.layerGroup().addTo(map);
    var visible = true;
    var points = [];
    var fitSampleRoute = false;
    var navigation = window.ArgosNavigation.create(L,map,function() { return points; });
    var coordinates = document.getElementById('coordinates-dialog');
    document.getElementById('coordinates-button').addEventListener('click',function() { coordinates.showModal(); });
    document.getElementById('coordinates-close').addEventListener('click',function() { coordinates.close(); });
    var routeStatus = document.getElementById('route-status');
    function setEndpoint(point, atStart) {
      var waypoints = routing.getWaypoints();
      var location = L.latLng(point.lat,point.lon);
      if(atStart) waypoints[0] = L.Routing.waypoint(location,t(point.zone));
      else waypoints[waypoints.length-1] = L.Routing.waypoint(location,t(point.zone));
      routing.setWaypoints(waypoints);
      map.closePopup();
    }
    function renderSamples() {
      samples.clearLayers();
      var table = document.getElementById('coordinates-table');
      table.replaceChildren();
      points.forEach(function(point) {
        var row = createElement('tr','',table);
        [String(point.id).padStart(2,'0'),t(point.zone),point.lat.toFixed(6),point.lon.toFixed(6),t(point.status)].forEach(function(value) { createElement('td',value,row); });
        var popup = createElement('div',''); popup.className = 'sample-popup';
        createElement('strong','Sample ' + String(point.id).padStart(2,'0'),popup);
        createElement('p',t(point.zone) + ' / ' + t(point.status),popup);
        createElement('p',point.lat.toFixed(6) + ', ' + point.lon.toFixed(6),popup);
        createElement('small','Synthetic demonstration point',popup);
        var actions = createElement('div','',popup);
        createElement('button','Route from here',actions).addEventListener('click',function() { setEndpoint(point,true); });
        createElement('button','Route to here',actions).addEventListener('click',function() { setEndpoint(point,false); });
        L.circleMarker([point.lat,point.lon],{radius:7,weight:2,color:'#fff',fillOpacity:1,
          fillColor:{Active:'#13a888',Idle:'#e8a02e',Review:'#786ce7'}[point.status]}).bindPopup(popup).addTo(samples);
      });
      label(document.getElementById('sample-count'),points.length + ' synthetic samples');
      navigation.updateSamples();
    }
    window.addEventListener('argos-language-changed',renderSamples);
    function routeSamples(allPoints) {
      if(!points.length) return;
      navigation.close();
      var selected = window.ArgosData.orderBikeWaypoints(points,allPoints);
      fitSampleRoute = true;
      label(routeStatus,'Calculating bicycle route through ' + selected.length + ' GPS samples…');
      routing.setWaypoints(selected.map(function(point) { return L.Routing.waypoint(L.latLng(point.lat,point.lon),t('Sample '+point.id)+' / '+t(point.zone)); }));
    }
    document.getElementById('resample').addEventListener('click',function() {
      var seed = new Uint32Array(1); crypto.getRandomValues(seed);
      points = window.ArgosData.generateSamples(seed[0]);
      label(document.getElementById('sample-source'),'New browser-only synthetic samples.');
      renderSamples(); routeSamples(false);
    });
    document.getElementById('toggle-points').addEventListener('click',function(event) {
      visible = !visible;
      if(visible) samples.addTo(map); else map.removeLayer(samples);
      navigation.setSamplesVisible(visible);
      label(event.currentTarget,'Samples: ' + (visible ? 'ON' : 'OFF'));
      event.currentTarget.setAttribute('aria-pressed',String(visible));
    });
    document.getElementById('demo-route').addEventListener('click',function() { routeSamples(false); });
    document.getElementById('all-route').addEventListener('click',function() { routeSamples(true); });
    routing.on('routeselected',function(event) {
      if(!fitSampleRoute || !event.route.coordinates.length) return;
      fitSampleRoute = false;
      var inputs = document.querySelector('.osrm-directions-inputs');
      var directions = document.querySelector('.leaflet-routing-container');
      var left = map.getSize().x > 1100 && inputs ? inputs.offsetWidth + 30 : 20;
      var right = directions ? directions.offsetWidth + 20 : 20;
      var locations = event.route.coordinates.concat(points.map(function(point) { return L.latLng(point.lat,point.lon); }));
      map.stop();
      map.fitBounds(L.latLngBounds(locations),{paddingTopLeft:[left,25],paddingBottomRight:[right,25],maxZoom:13,animate:false});
    });
    routing.on('routesfound',function(event) {
      var summary = event.routes[0].summary;
      var count = routing.getWaypoints().filter(function(waypoint) { return waypoint.latLng; }).length;
      label(routeStatus,count + ' stops / ' + (summary.totalDistance / 1000).toFixed(2) + ' km / ' + Math.ceil(summary.totalTime / 60) + ' min / bicycle');
      routeStatus.classList.remove('is-error');
    });
    routing.on('routingerror',function() { label(routeStatus,'Route unavailable. Check the OSRM backend or choose points closer to roads.'); routeStatus.classList.add('is-error'); });
    window.addEventListener('resize',function() { map.invalidateSize(); });
    // Keep the map below every row of controls as the language or viewport changes.
    var headerObserver=new ResizeObserver(function(entries) {
      var height=Math.ceil(entries[0].target.getBoundingClientRect().height);
      document.documentElement.style.setProperty('--header-height',height+'px');
      map.invalidateSize({pan:false});
    });
    headerObserver.observe(document.querySelector('.argos-header'));
    try {
      var sampleResponse = await fetch('/api/samples',{signal:AbortSignal.timeout(4000)});
      if(!sampleResponse.ok) throw new Error('Sample source unavailable');
      points = (await sampleResponse.json()).points;
    } catch(error) {
      points = window.ArgosData.generateSamples(805);
      label(document.getElementById('sample-source'),'Generated fallback: LVGL CSV unavailable.');
    }
    renderSamples();
    if(routing.getWaypoints().filter(function(waypoint) { return waypoint.latLng; }).length < 2) routeSamples(false);
  };
  window.addEventListener('error',function(event) {
    label(document.getElementById('route-status'),'Frontend error: ' + event.message);
    document.getElementById('route-status').classList.add('is-error');
  });
})();
