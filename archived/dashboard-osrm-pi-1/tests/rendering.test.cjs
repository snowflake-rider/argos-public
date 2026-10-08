const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('fs');
const {JSDOM}=require('../vendor/osrm-frontend/node_modules/jsdom');
const core=require('../web/navigation-core');
function fixture(script) {
  const dom=new JSDOM(fs.readFileSync('web/index.html','utf8'),{runScripts:'outside-only'});
  const w=dom.window;let session;
  w.ArgosI18n={t:s=>s,text:(el,s)=>{if(el.textContent!==s)el.textContent=s;}};
  w.ArgosNavigationCore={...core,NavigationSession:function(options){session=new core.NavigationSession(options);return session;}};
  w.setInterval=()=>0;w.argosFormatInstruction=()=> 'Continue';
  const counts={move:0,style:0,resetTrail:0,appendTrail:0,createdTrail:0};
  const layer=()=>({addTo(){return this;},bindPopup(){return this;},bindTooltip(){return this;},setTooltipContent(){return this;},clearLayers(){},removeLayer(){},setLatLng(){counts.move++;return this;},bringToFront(){return this;},setStyle(){counts.style++;return this;},setLatLngs(){counts.resetTrail++;return this;},addLatLng(){counts.appendTrail++;return this;}});
  const L={layerGroup:layer,circleMarker:layer,polyline:(points,options)=>{if(options.color==='#eab437')counts.createdTrail++;return layer();}};
  const map={createPane:()=>({style:{}}),closePopup(){},removeLayer(){}};
  w.eval(fs.readFileSync(script,'utf8'));w.ArgosNavigation.create(L,map,()=>[]);
  const a={lat:37.55,lon:126.93},b={lat:37.55,lon:126.96};
  session.route={coordinates:[a,b],steps:[],distance:2600,duration:600};session.destination=b;session.tracker.setRoute([a,b]);
  session.running=true;session.phase='navigating';
  const fix=(time,lon=126.94)=>{session.clock=()=>time;session.ingest({lat:37.55,lon,timestamp:time,accuracy:5,fix_valid:true});};
  return {counts,session,fix,dom};
}
test('fresh stationary GPS still updates navigation but does not redraw identical map geometry',()=>{
  const f=fixture('web/navigation.js');for(let t=1;t<=60;t++)f.fix(t);
  assert.equal(f.session.fix.timestamp,60);assert.ok(f.session.measurement.offset<0.001);
  assert.equal(f.counts.move,1);assert.equal(f.counts.style,1);
  assert.equal(f.counts.createdTrail,1);assert.equal(f.counts.resetTrail,0);assert.equal(f.counts.appendTrail,0);
  f.dom.window.close();
});
test('moving GPS appends trail vertices and bounds history without rebuilding on every fix',()=>{
  const f=fixture('web/navigation.js');
  for(let t=1;t<=2100;t++) f.fix(t,126.935+t*.000001);
  assert.equal(f.counts.createdTrail,1);assert.equal(f.counts.resetTrail,1);assert.equal(f.counts.appendTrail,2098);
  f.fix(2110,126.938); // A gap must start a new trail, not draw invented movement.
  assert.equal(f.counts.createdTrail,2);
  f.dom.window.close();
});
// Optional comparison against the saved pre-change implementation.
if(process.env.ARGOS_BASELINE) {
  test('records equivalent 60-fix workload before and after',()=>{
    for(const script of [process.env.ARGOS_BASELINE,'web/navigation.js']) {
      const f=fixture(script);for(let t=1;t<=60;t++)f.fix(t);
      console.log(JSON.stringify({script,fixes:60,...f.counts}));f.dom.window.close();
    }
  });
}
