const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('fs');
const {JSDOM}=require('../vendor/osrm-frontend/node_modules/jsdom');
const i18n=require('../web/i18n');
const core=require('../web/navigation-core');
const simulation=require('../web/simulation-core');
const flush=()=>new Promise(resolve=>setImmediate(resolve));
const points=[{id:1,zone:'Hongdae',lat:37.55,lon:126.92},{id:2,zone:'Seongsu',lat:37.55,lon:127.03}];
function fixture(fetchRoute) {
  const dom=new JSDOM(fs.readFileSync('web/index.html','utf8'),{runScripts:'outside-only'});
  const w=dom.window;let session,now=0,tick;
  i18n.setLanguage('en');w.ArgosI18n=i18n;w.ArgosSimulation=simulation;
  w.ArgosNavigationCore={...core,NavigationSession:function(options){session=new core.NavigationSession({...options,clock:()=>now/1000});return session;}};
  w.AbortSignal=AbortSignal;w.AbortController=AbortController;
  w.setInterval=callback=>{tick=callback;return 0;};w.performance.now=()=>now;w.Date.now=()=>now;
  w.argosFormatInstruction=()=> 'Continue';
  w.HTMLDialogElement.prototype.showModal=function(){this.open=true;};w.HTMLDialogElement.prototype.close=function(){this.open=false;};
  w.fetch=fetchRoute || (async()=>({ok:true,json:async()=>({code:'Ok',routes:[{geometry:{coordinates:points.map(p=>[p.lon,p.lat])},distance:10000,duration:4000,legs:[{steps:[]}]}]})}));
  const layer=()=>({addTo(){return this;},bindPopup(){return this;},bindTooltip(){return this;},setTooltipContent(){return this;},clearLayers(){},removeLayer(){},setLatLng(){return this;},bringToFront(){return this;},setStyle(){return this;},setLatLngs(){return this;},addLatLng(){return this;}});
  const L={layerGroup:layer,circleMarker:layer,polyline:layer,latLngBounds:p=>p};
  const map={createPane:()=>({style:{}}),closePopup(){},removeLayer(){},getSize:()=>({x:1280}),stop(){},fitBounds(){}};
  w.eval(fs.readFileSync('web/navigation.js','utf8'));const nav=w.ArgosNavigation.create(L,map,()=>points);nav.updateSamples();
  const doc=w.document;
  return {dom,doc,session,click:id=>doc.getElementById(id).click(),advance(seconds){now=seconds*1000;tick();}};
}
for(const km of [1,5]) {
  test(`${km} km button starts a 20 km/h ride, completes, stops and restarts`,async()=>{
    const f=fixture();f.click('simulation-button');assert.equal(f.doc.getElementById('simulation-dialog').open,true);
    f.click(`simulation-${km}km`);await flush();
    assert.equal(f.session.running,true);assert.equal(f.session.route.distance,km*1000);
    assert.equal(f.doc.getElementById('simulation-dialog').open,false);
    assert.equal(f.doc.getElementById('navigation-settings').hidden,true);
    for(let second=1;second<km*180;second++)f.advance(second);
    assert.equal(f.session.running,true,'do not stop inside the GPS arrival tolerance');
    f.advance(km*180);
    assert.equal(f.session.running,false);
    assert.equal(f.doc.getElementById('simulation-progress-bar').value,km*1000);
    assert.equal(f.doc.getElementById('simulation-time-left').textContent,'00:00');
    assert.equal(f.doc.getElementById('simulation-elapsed').textContent,km===1 ? '03:00' : '15:00');
    assert.match(f.doc.getElementById('navigation-status').textContent,/Simulation complete/);
    const finish=JSON.stringify(f.session.fix);f.advance(km*180+20);assert.equal(JSON.stringify(f.session.fix),finish);
    f.click('navigation-start');assert.equal(f.session.running,true);
    assert.equal(f.doc.getElementById('simulation-progress-bar').value,0);
    f.click('navigation-stop');assert.equal(f.session.running,false);
    f.dom.window.close();
  });
}
test('language switching preserves running progress and GPS navigation exits preset mode',async()=>{
  const f=fixture();f.click('simulation-1km');await flush();f.advance(60);
  const endpoint={...f.session.destination};
  i18n.setLanguage('ko');i18n.apply(f.doc);f.dom.window.dispatchEvent(new f.dom.window.CustomEvent('argos-language-changed'));
  assert.equal(f.session.running,true);assert.equal(JSON.stringify(f.session.destination),JSON.stringify(endpoint));
  assert.match(f.doc.getElementById('navigation-title').textContent,/주행/);
  assert.ok(Math.abs(f.doc.getElementById('simulation-progress-bar').value-1000/3)<1e-6);
  f.click('navigation-button');assert.equal(f.session.running,false);
  assert.equal(f.doc.getElementById('simulation-progress').hidden,true);
  assert.equal(f.doc.getElementById('navigation-settings').hidden,false);
  assert.equal(f.doc.getElementById('navigation-miss').hidden,false);
  f.dom.window.close();i18n.setLanguage('en');
});
test('Stop cancels preparation and a late network response cannot restart a ride',async()=>{
  let resolve;
  const f=fixture(()=>new Promise(done=>{resolve=done;}));f.click('simulation-5km');
  assert.equal(f.session.pending,true);f.click('navigation-stop');
  resolve({ok:true,json:async()=>({code:'Ok',routes:[{geometry:{coordinates:points.map(p=>[p.lon,p.lat])},distance:10000,duration:4000,legs:[{steps:[]}]}]})});
  await flush();assert.equal(f.session.running,false);assert.equal(f.session.route,null);
  assert.equal(f.doc.getElementById('simulation-progress').hidden,true);f.dom.window.close();
});
test('backend failure is visible and never starts fabricated GPS movement',async()=>{
  const f=fixture(async()=>({ok:false,status:503}));f.click('simulation-1km');await flush();
  assert.equal(f.session.running,false);assert.equal(f.session.route,null);
  assert.match(f.doc.getElementById('navigation-status').textContent,/Could not start simulation/);
  f.dom.window.close();
});
