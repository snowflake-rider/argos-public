const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('fs');
const {JSDOM}=require('../vendor/osrm-frontend/node_modules/jsdom');
const i18n=require('../web/i18n');

test('Korean defaults, explicit English links and saved language preferences',()=>{
  assert.equal(i18n.chooseLanguage(null,null),'ko');
  assert.equal(i18n.chooseLanguage('en','ko'),'en');
  assert.equal(i18n.chooseLanguage(null,'en'),'en');
  assert.equal(i18n.chooseLanguage('invalid','ko'),'ko');
});
test('standalone sample source labels are localized',()=>{
  i18n.setLanguage('ko');
  assert.equal(i18n.t('Loading GPS sample points.'),'GPS 샘플을 불러오는 중입니다.');
  assert.equal(i18n.t('Generated samples: CSV unavailable.'),'CSV를 불러올 수 없어 기본 가상 샘플을 생성했습니다.');
  i18n.setLanguage('en');
  assert.equal(i18n.t('Generated samples: CSV unavailable.'),'Generated samples: CSV unavailable.');
});
test('localizes dynamic GPS, resource and failure messages without changing measurements',()=>{
  i18n.setLanguage('ko');
  assert.equal(i18n.t('Possible missed turn: 2/3 fixes outside the route.'),'경로 이탈 의심: 경로 밖 GPS 위치 2/3회 확인.');
  assert.equal(i18n.t('GPS fix is stale. Rerouting is paused.'),'GPS 위치가 오래됨. 경로 재탐색을 일시 중지합니다.');
  assert.equal(i18n.t('Power / thermal: low voltage, clock capped | Since boot: none'),'전원 / 온도: 저전압, 클럭 제한 | 부팅 이후: 없음');
  assert.equal(i18n.t('12.40 km · 54 min · bicycle'),'12.40 km · 54분 · 자전거');
  assert.equal(i18n.t('37.550100, 126.950200'),'37.550100, 126.950200');
  i18n.setLanguage('en');
  assert.equal(i18n.t('GPS fix is stale. Rerouting is paused.'),'GPS fix is stale. Rerouting is paused.');
});
test('language switching preserves form values and repeated labels produce no DOM mutations',()=>{
  const dom=new JSDOM(fs.readFileSync('web/index.html','utf8'));
  const doc=dom.window.document, input=doc.getElementById('navigation-origin');input.value='37.5, 127';
  i18n.setLanguage('ko');i18n.apply(doc);
  assert.equal(doc.documentElement.lang,'ko');
  assert.equal(doc.getElementById('navigation-start').textContent,'GPS 시작');
  const status=doc.getElementById('navigation-status');
  i18n.text(status,'Following the bicycle route.');
  const observer=new dom.window.MutationObserver(()=>{});observer.observe(status,{attributes:true,childList:true,subtree:true,characterData:true});
  for(let i=0;i<60;i++) i18n.text(status,'Following the bicycle route.');
  assert.equal(observer.takeRecords().length,0);
  i18n.setLanguage('en');i18n.apply(doc);
  assert.equal(status.textContent,'Following the bicycle route.');
  assert.equal(doc.getElementById('navigation-start').textContent,'Start GPS');
  assert.equal(input.value,'37.5, 127');
  dom.window.close();
});
test('Korean turn instructions use the upstream OSRM translation and retain road names',()=>{
  const instructions=require('../vendor/osrm-frontend/node_modules/osrm-text-instructions')('v5');
  for(const modifier of ['left','right','uturn']) {
    const text=instructions.compile('ko',{name:'세종대로',mode:'cycling',maneuver:{type:'turn',modifier},intersections:[]});
    assert.match(text,/세종대로/);
    assert.match(text,modifier==='left' ? /좌회전/ : modifier==='right' ? /우회전/ : /유턴/);
  }
});

test('switching language preserves nested resource cards and their live values',async()=>{
  const dom=new JSDOM(fs.readFileSync('web/index.html','utf8'),{runScripts:'outside-only'});
  const w=dom.window;w.ArgosI18n=i18n;w.setInterval=()=>0;
  w.AbortSignal=AbortSignal;w.fetch=async()=>({ok:true,json:async()=>({ok:true})});
  i18n.setLanguage('en');w.eval(fs.readFileSync('web/argos.js','utf8'));
  assert.equal(w.document.querySelectorAll('#resource-grid article h3').length,14);
  i18n.setLanguage('ko');i18n.apply(w.document);
  assert.equal(w.document.querySelectorAll('#resource-grid article h3').length,14);
  assert.equal(w.document.querySelector('#resource-grid h3').textContent,'CPU 사용률');
  i18n.setLanguage('en');i18n.apply(w.document);
  assert.equal(w.document.querySelector('#resource-grid h3').textContent,'CPU usage');
  await new Promise(resolve=>setImmediate(resolve));dom.window.close();
});

test('upstream Korean locale is registered and covers its English UI keys',()=>{
  const locale=require('../vendor/osrm-frontend/src/localization');
  assert.equal(locale.getLanguages().ko,'한국어');
  assert.equal(locale.t('ko','Bicycle / Seoul'),'자전거 / 서울');
  for(const key of Object.keys(locale.get('en'))) assert.equal(typeof locale.get('ko')[key],'string',key);
});
