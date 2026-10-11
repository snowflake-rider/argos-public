'use strict';
const $ = id => document.getElementById(id);
const mono = value => Number(value).toLocaleString('en-US', {maximumFractionDigits: 1});
const mib = value => value == null ? '— MiB' : `${mono(value / 1048576)} MiB`;
const bytes = value => value == null ? '—' : `${mono(value)} B`;
let latest = null, busy = false;
const ns = 'http://www.w3.org/2000/svg';
function el(tag, attrs, text) {
  const node = document.createElementNS(ns, tag);
  Object.entries(attrs || {}).forEach(([key, value]) => node.setAttribute(key, value));
  if (text != null) node.textContent = text;
  return node;
}
function label(svg, x, y, text, anchor = 'middle') {
  svg.append(el('text', {x, y, 'text-anchor': anchor}, text));
}
function axes(svg, width, height, xTicks, yTicks, xFormat, yFormat) {
  const left = 60, top = 16, right = width - 18, bottom = height - 38;
  const ticks = width < 600 ? 3 : 4;
  for (let i = 0; i <= ticks; i++) {
    const x = left + (right-left)*i/ticks, y = bottom-(bottom-top)*i/ticks;
    svg.append(el('line', {x1:x, x2:x, y1:top, y2:bottom, class:'grid'}));
    svg.append(el('line', {x1:left, x2:right, y1:y, y2:y, class:'grid'}));
    label(svg, x, bottom+18, xFormat(xTicks[0]+(xTicks[1]-xTicks[0])*i/ticks));
    label(svg, left-9, y+4, yFormat(yTicks[0]+(yTicks[1]-yTicks[0])*i/ticks), 'end');
  }
  svg.append(el('path', {d:`M${left},${top}V${bottom}H${right}`, fill:'none', class:'axis'}));
  return {x: value => left+(value-xTicks[0])/(xTicks[1]-xTicks[0])*(right-left),
          y: value => bottom-(value-yTicks[0])/(yTicks[1]-yTicks[0])*(bottom-top)};
}
function routePlot(state) {
  const svg = $('route'); svg.replaceChildren();
  const width = Math.max(320, svg.clientWidth), height = width < 600 ? 285 : 390;
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
  const points = state.route.preview;
  const lats = points.map(p => p[0]), lons = points.map(p => p[1]);
  const latMin = Math.min(...lats), latMax = Math.max(...lats), lonMin = Math.min(...lons), lonMax = Math.max(...lons);
  const padLat = Math.max(.0002, (latMax-latMin)*.15), padLon = Math.max(.0002, (lonMax-lonMin)*.12);
  const scale = axes(svg, width, height, [lonMin-padLon,lonMax+padLon], [latMin-padLat,latMax+padLat], v=>v.toFixed(4), v=>v.toFixed(4));
  svg.append(el('polyline', {points:points.map(p=>`${scale.x(p[1])},${scale.y(p[0])}`).join(' '), fill:'none',stroke:'#008f86','stroke-width':2,'stroke-linejoin':'round'}));
  const a = state.route.origin, b = state.route.stop;
  svg.append(el('circle', {cx:scale.x(a.lon),cy:scale.y(a.lat),r:6,fill:'#008f86'}));
  svg.append(el('rect', {x:scale.x(b.lon)-5,y:scale.y(b.lat)-5,width:10,height:10,fill:'#008f86'}));
  if (state.position) {
    svg.append(el('circle', {cx:scale.x(state.position[1]),cy:scale.y(state.position[0]),r:10,fill:'#fff',stroke:'#172033','stroke-width':2}));
    svg.append(el('circle', {cx:scale.x(state.position[1]),cy:scale.y(state.position[0]),r:4,fill:'#008f86'}));
  }
  label(svg, width/2, height-4, 'Longitude');
  svg.append(el('text', {x:14,y:height/2,transform:`rotate(-90 14 ${height/2})`,'text-anchor':'middle'}, 'Latitude'));
}
function chart(id, history, key, divisor, floor) {
  const svg = $(id); svg.replaceChildren();
  const width = Math.max(300, svg.clientWidth);
  svg.setAttribute('viewBox', `0 0 ${width} 165`);
  const series = ['app','monitor'];
  const all = history.flatMap(row=>series.map(name=>(row[name]?.[key] || 0)/divisor));
  const max = Math.max(floor, ...all)*1.1;
  const end = Math.max(60, history.at(-1)?.elapsed || 0), start = Math.max(0,end-180);
  const shown = history.filter(p=>p.elapsed>=start);
  const scale = axes(svg,width,165,[start,end],[0,max],v=>`${Math.round(v)}s`,v=>mono(v));
  series.forEach((name,index)=>{
    const points = shown.filter(row=>row[name]).map(row=>`${scale.x(row.elapsed)},${scale.y(row[name][key]/divisor)}`).join(' ');
    svg.append(el('polyline',{points,fill:'none',stroke:index?'#969da6':'#008f86','stroke-width':2,'stroke-linejoin':'round'}));
  });
}
function render(s) {
  latest = s;
  const active = ['running','starting','stopping'].includes(s.status);
  $('start').disabled = active || busy;
  $('stop').disabled = !active || s.status==='stopping' || busy;
  document.querySelectorAll('#settings select').forEach(node=>node.disabled=active || busy);
  $('cpu').textContent = s.app ? `${mono(s.app.cpu_pct)} %` : '— %';
  $('ram').textContent = mib(s.app?.rss_bytes);
  $('writes').textContent = s.app ? `${mono(s.app.disk_bps)} B/s` : '— B/s';
  $('received').textContent = `${mono(s.received)} points`;
  $('cadence').textContent = s.observed_hz ? `${s.observed_hz.toFixed(3)} Hz observed · ${s.route.hz} Hz target` : `${s.route.hz} Hz configured`;
  $('cpu-chart-value').textContent = $('cpu').textContent;
  $('ram-chart-value').textContent = $('ram').textContent;
  $('queue').textContent = s.app ? `${s.queue_points} points` : '— points';
  $('gpsd-buffer').textContent = bytes(s.gpsd_buffer_bytes);
  $('capacity').textContent = bytes(s.protobuf_capacity_bytes);
  $('file-ram').textContent = mib(s.app?.file_rss_bytes);
  $('cache').textContent = mib(s.system.page_cache_bytes);
  ['app','monitor'].forEach(name=>{
    $(name+'-bytes').textContent=bytes(s[name]?.write_bytes);
    $(name+'-syscalls').textContent=s[name] ? mono(s[name].write_syscalls) : '—';
    $(name+'-pid').textContent=s[name] ? `PID ${s[name].pid}${s[name].alive?'':' · ended'}` : '';
  });
  $('sqlite-change').textContent = s.files_changed === null ? (active ? 'Audit in progress' : '—') : s.files_changed.length ? s.files_changed.join(', ') : 'Unchanged';
  $('verdict').textContent = active ? 'Audit in progress' : s.audit;
  $('verdict').className = s.audit==='No SQLite writes observed'&&!active ? 'good' : s.audit==='Local writes detected'?'bad':'muted';
  $('trace-note').textContent = s.trace_available ? `${s.sqlite_write_calls} successful SQLite-file write calls · ${s.sqlite_write_bytes} bytes traced. Write syscalls above include pipes; storage bytes exclude them. Final hashes cover the app working directory.` : 'Syscall tracing unavailable. Final file hashes can detect persistent changes but cannot prove zero transient writes.';
  $('database').textContent=`${s.database.path} · gps_sim(lat, lon) · ${s.database.rows} rows · ${s.database.bytes} bytes · simulator reads this table; the C app receives GPSD JSON.`;
  $('logs').textContent = s.logs.join('\n') || 'No application output yet.';
  let phase = s.sent <= s.route.stop_index ? 'Outbound' : s.sent <= s.route.resume_index+1 ? 'At stop' : 'Returning';
  $('phase').textContent = active ? phase : s.status[0].toUpperCase()+s.status.slice(1);
  $('progress').textContent = `${s.sent} / ${s.route.point_count} fed · ${Math.round(s.elapsed)} / ${Math.round(s.route.duration_seconds)} s`;
  $('progressbar').max = s.route.point_count; $('progressbar').value = s.received;
  $('route-note').textContent = `${(s.route.distance_m/1000).toFixed(2)} km · cached OSRM bicycle route · ${s.route.stop_seconds} s stop. Outbound and return overlap; short endpoint connectors are synthetic.`;
  $('status').textContent=s.status[0].toUpperCase()+s.status.slice(1);
  $('status-dot').style.background=s.status==='error'?'#b33e31':'#008f86';
  $('error').hidden=!s.error; $('error').textContent=s.error || '';
  routePlot(s); chart('cpu-chart',s.history,'cpu_pct',1,1); chart('ram-chart',s.history,'rss_bytes',1048576,10);
}
async function request(path, body) {
  const options={signal:AbortSignal.timeout(5000)};
  if (body !== undefined) Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const response=await fetch(path,options); const data=await response.json();
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  return data;
}
async function control(path,body) {
  busy=true;
  if(latest) render(latest);
  try { render(await request(path,body)); }
  catch(e) { $('error').hidden=false; $('error').textContent=e.message; }
  finally { busy=false; }
}
$('settings').addEventListener('submit',e=>e.preventDefault());
$('start').addEventListener('click',()=>control('/api/start',{hz:Number($('hz').value),speed_kmh:Number($('speed').value),stop_seconds:Number($('dwell').value)}));
$('stop').addEventListener('click',()=>control('/api/stop',{}));
$('download').addEventListener('click',async()=>{
  try {
    const state=await request('/api/report');
    const link=document.createElement('a');const url=URL.createObjectURL(new Blob([JSON.stringify(state,null,2)],{type:'application/json'}));
    link.href=url;link.download='jamsil-monitor-report.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  } catch(e) { $('error').hidden=false;$('error').textContent=e.message; }
});
async function refresh() {
  try {render(await request('/api/state'));}
  catch(e) {$('error').hidden=false;$('error').textContent='Monitor unavailable: '+e.message;$('status').textContent='Disconnected';$('start').disabled=true;$('stop').disabled=true;}
  setTimeout(refresh,1000);
}
refresh();
