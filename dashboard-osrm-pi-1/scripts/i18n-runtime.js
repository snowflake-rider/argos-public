  var patterns=Object.keys(korean).filter(function(key){return key.includes('{');}).map(function(key){
    var names=[];
    var escaped=key.replace(/[.*+?^$()|[\]\\]/g,'\\$&').replace(/\{(\w+)\}/g,function(_,name){names.push(name);return '(.+?)';});
    return {regex:new RegExp('^'+escaped+'$'),names:names,value:korean[key]};
  });
  var language='ko';
  function translate(value, depth) {
    value=String(value); depth=depth||0;
    if(language!=='ko' || depth>3) return value;
    if(Object.prototype.hasOwnProperty.call(korean,value)) return korean[value];
    for(var i=0;i<patterns.length;i++) {
      var pattern=patterns[i], match=value.match(pattern.regex);
      if(match) return pattern.value.replace(/\{(\w+)\}/g,function(_,key){return translate(match[pattern.names.indexOf(key)+1],depth+1);});
    }
    if(value.includes(', ') && value.split(', ').every(function(part){return part in korean;})) return value.split(', ').map(function(part){return korean[part];}).join(', ');
    return value;
  }
  function setText(element,value) {
    value=String(value); var translated=translate(value);
    if(element.dataset && element.dataset.i18n!==value) element.dataset.i18n=value;
    if(element.textContent!==translated) element.textContent=translated;
  }
  function apply(document) {
    document.documentElement.lang=language;
    document.querySelectorAll('[data-i18n]').forEach(function(element){setText(element,element.dataset.i18n);});
    ['aria-label','placeholder','title'].forEach(function(attribute){
      document.querySelectorAll('[data-i18n-'+attribute+']').forEach(function(element){element.setAttribute(attribute,translate(element.getAttribute('data-i18n-'+attribute)));});
    });
    var selector=document.getElementById('language-select'); if(selector) selector.value=language;
  }
  function chooseLanguage(query,saved) { return ['en','ko'].includes(query) ? query : ['en','ko'].includes(saved) ? saved : 'ko'; }
  function setLanguage(value) { language=value==='ko' ? 'ko' : 'en'; }
  var api={t:translate,text:setText,apply:apply,chooseLanguage:chooseLanguage,setLanguage:setLanguage,getLanguage:function(){return language;},dictionary:korean};
  if(typeof module!=='undefined' && module.exports) {module.exports=api; return;}
  root.ArgosI18n=api;
  var saved=null;
  try {saved=root.localStorage.getItem('argos-language');} catch(_) { /* Storage may be disabled. */ }
  setLanguage(chooseLanguage(new URLSearchParams(root.location.search).get('hl'),saved));
  root.osrmConfig.OSRM_LANGUAGE=language;
  apply(root.document);
  document.getElementById('language-select').addEventListener('change',function(event){api.changeLanguage(event.target.value);});
  api.changeLanguage=function(value){
    setLanguage(value);
    try {root.localStorage.setItem('argos-language',language);} catch(_) { /* Language still works for this page. */ }
    apply(root.document);
    root.dispatchEvent(new CustomEvent('argos-language-changed',{detail:language}));
  };
})(typeof window!=='undefined' ? window : globalThis);
