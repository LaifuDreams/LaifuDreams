/* LaifuDreams storefront consent. Compatible with existing consent_v1 choices. */
(() => {
  'use strict';
  if (window.DreamsConsent) return;
  const script = document.currentScript;
  if (!script || script.dataset.enabled !== '1') return;
  const cfg = {ga4:script.dataset.ga4 || '',meta:script.dataset.meta || '',capi:script.dataset.capi === '1',csrf:script.dataset.csrf || ''};
  const language=script.dataset.language === 'es' ? 'es' : 'en';
  const es=language === 'es';
  const VERSION='v2', COOKIE='consent_v1', AGE=180*24*60*60;
  const signal=()=>navigator.globalPrivacyControl === true || navigator.doNotTrack === '1' || window.doNotTrack === '1';
  function read() {
    const entry=document.cookie.split(';').map(s=>s.trim()).find(s=>s.startsWith(COOKIE+'='));
    const m=entry && /^v2\.a([01])\.m([01])$/.exec(entry.slice(COOKIE.length+1));
    return m ? {analytics:m[1]==='1',marketing:m[2]==='1'} : null;
  }
  let state=read() || {analytics:false,marketing:false};
  if(signal())state={analytics:false,marketing:false};
  window.dataLayer=window.dataLayer || [];
  window.gtag=window.gtag || function(){window.dataLayer.push(arguments);};
  gtag('consent','default',{ad_storage:'denied',ad_user_data:'denied',ad_personalization:'denied',analytics_storage:'denied',functionality_storage:'granted',security_storage:'granted'});
  let gaStarted=false,metaStarted=false,gaScript=null,metaScript=null;
  function safeURL(raw) {
    try {
      const u=new URL(raw,location.href);
      if (u.origin !== location.origin) return u.origin;
      if (/^\/(?:admin|api|account|my-wallpapers|my-pet-dreams?|preview-studio|studio|download|go)(?:\/|$)/.test(u.pathname)
          || u.pathname.startsWith('/your-pet-dreams/photos')) return u.origin;
      const result=new URL(u.origin+u.pathname);
      for(const key of ['utm_source','utm_medium','utm_campaign','utm_id']){
        const v=u.searchParams.get(key);
        if(v && v.length<=100 && /^[a-zA-Z0-9 _.,~+\-]+$/.test(v))result.searchParams.set(key,v);
      }
      return result.href;
    }catch{return location.origin+location.pathname;}
  }
  // Meta uses the browser URL and referrer. Only enable it on shareable storefront URLs.
  function marketingContext() {
    try {
      const url = new URL(location.href);
      const referrer = document.referrer ? new URL(document.referrer) : null;
      const campaignKeys = new Set(['utm_source','utm_medium','utm_campaign','utm_id','utm_term','utm_content']);
      if (url.hash || [...url.searchParams].some(([key,value]) =>
          !campaignKeys.has(key) || !/^[a-zA-Z0-9 _.,~+\-]{1,100}$/.test(value))) return false;
      return !referrer || referrer.origin !== url.origin
        || (!referrer.search && !referrer.hash && safeURL(referrer.href) !== referrer.origin);
    } catch {
      return false;
    }
  }
  function inject(src,id) {
    const s=document.createElement('script');s.src=src;s.async=true;s.id=id;document.head.appendChild(s);return s;
  }
  function sendMetaPage() {
    if(!state.marketing || signal() || !metaStarted)return;
    const id=crypto.randomUUID ? crypto.randomUUID() : Date.now()+'-'+Math.random().toString(36).slice(2);
    fbq('track','PageView',{}, {eventID:id});
    if(cfg.capi)fetch('/api/privacy/meta-event',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRF-Token':cfg.csrf},body:JSON.stringify({event_id:id,path:location.pathname}),keepalive:false}).catch(()=>{});
  }
  function update() {
    const a=state.analytics&&!signal(),m=state.marketing&&!signal();
    if(cfg.ga4)window['ga-disable-'+cfg.ga4]=!a;
    gtag('consent','update',{analytics_storage:a?'granted':'denied',ad_storage:m?'granted':'denied',ad_user_data:m?'granted':'denied',ad_personalization:m?'granted':'denied'});
    if(a && /^G-[A-Z0-9]+$/.test(cfg.ga4) && !gaStarted){
      gaStarted=true;
      gtag('js',new Date());
      gtag('set', {content_language:language});
      // Native enhanced measurement handles history changes. Do not also send manual page_view events.
      gtag('config',cfg.ga4,{send_page_view:true,page_title:document.title,page_location:safeURL(location.href),page_referrer:document.referrer?safeURL(document.referrer):'',allow_google_signals:false,allow_ad_personalization_signals:m,cookie_expires:AGE,cookie_update:false});
      gaScript=inject('https://www.googletagmanager.com/gtag/js?id='+encodeURIComponent(cfg.ga4),'dreams-ga4');
    }
    if(m && marketingContext() && /^\d+$/.test(cfg.meta) && !metaStarted){
      metaStarted=true;
      const f=window;
      if(!f.fbq){const n=f.fbq=function(){n.callMethod?n.callMethod.apply(n,arguments):n.queue.push(arguments);};f._fbq=n;n.push=n;n.loaded=true;n.version='2.0';n.queue=[];}
      fbq('consent','grant');fbq('init',cfg.meta);
      metaScript=inject('https://connect.facebook.net/en_US/fbevents.js','dreams-meta');sendMetaPage();
    }
    window.dispatchEvent(new CustomEvent('dreams:consent',{detail:{...state,version:VERSION}}));
  }
  function erase(name) {
    const parts=location.hostname.split('.'), domains=[''];
    for(let i=0;i<parts.length-1;i++)domains.push('; Domain=.'+parts.slice(i).join('.'));
    const paths=new Set(['/']);let path='';for(const part of location.pathname.split('/').filter(Boolean)){path+='/'+part;paths.add(path);}
    for(const domain of domains)for(const p of paths)document.cookie=name+'=; Max-Age=0; Path='+p+'; SameSite=Lax; Secure'+domain;
  }
  function clearOptional(next) {
    if(!next.analytics){
      if(cfg.ga4)window['ga-disable-'+cfg.ga4]=true;
      for(const s of document.cookie.split(';')){const name=s.trim().split('=')[0];if(name==='_ga'||name.startsWith('_ga_')||name==='_gid'||name.startsWith('_gat'))erase(name);}
      if(gaScript)gaScript.remove();
    }
    if(!next.marketing){if(window.fbq)fbq('consent','revoke');erase('_fbp');erase('_fbc');if(metaScript)metaScript.remove();}
  }
  function choose(next) {
    next={analytics:Boolean(next.analytics)&&!signal(),marketing:Boolean(next.marketing)&&!signal()};
    const revoke=state.analytics&&!next.analytics || state.marketing&&!next.marketing;
    state=next;
    document.cookie=COOKIE+'='+VERSION+'.a'+Number(next.analytics)+'.m'+Number(next.marketing)+'; Path=/; Max-Age='+AGE+'; Secure; SameSite=Lax';
    for(const old of ['laifudreams_consent','waifudreams_consent'])erase(old);
    clearOptional(next);
    if(revoke){
      // Existing third-party code cannot be unloaded. Disable it immediately, then reload to end its listeners/timers.
      gtag('consent','update',{analytics_storage:next.analytics?'granted':'denied',ad_storage:next.marketing?'granted':'denied',ad_user_data:next.marketing?'granted':'denied',ad_personalization:next.marketing?'granted':'denied'});
      location.reload();return;
    }
    update();banner.hidden=true;settingsLink.focus();
  }
  const banner=document.createElement('section');banner.id='dreams-consent';banner.className='dreams-consent';banner.setAttribute('role','region');banner.setAttribute('aria-label',es?'Preferencias de cookies':'Cookie preferences');
  const spanishBanner = '<div class="dreams-consent-row"><p><strong>Tu privacidad, tu elección.</strong> Las cookies necesarias permiten que el sitio funcione. Las opcionales nos ayudan a medir las visitas y la publicidad. <a href="/es/privacidad">Política de privacidad</a></p><div class="dreams-consent-actions"><button type="button" data-action="reject">Rechazar las opcionales</button><button type="button" data-action="accept">Aceptar todas</button><button type="button" class="dreams-customize" data-action="customize" aria-expanded="false" aria-controls="dreams-consent-options">Personalizar</button></div></div><div id="dreams-consent-options" hidden><h2>Preferencias de cookies</h2><label><input type="checkbox" checked disabled> Necesarias <small>Siempre activas para seguridad, inicio de sesión y preferencias solicitadas.</small></label><label><input name="analytics" type="checkbox"> Analíticas <small>Google Analytics 4 mide las visitas con tu permiso.</small></label><label><input name="marketing" type="checkbox"> Publicidad <small>Meta Pixel mide la publicidad donde está configurado. Los anuncios de Google solo se activan si se configuran por separado.</small></label><p class="dreams-signal" hidden>La señal de privacidad de tu navegador desactiva el seguimiento opcional.</p><div class="dreams-consent-actions"><button type="button" data-action="save">Guardar preferencias</button><button type="button" data-action="close">Cerrar preferencias</button></div></div>';
  banner.innerHTML=es ? spanishBanner : '<div class="dreams-consent-row"><p><strong>Your privacy, your choice.</strong> Necessary cookies keep the site working. Optional cookies help measure visits and advertising. <a href="/privacy">Privacy policy</a></p><div class="dreams-consent-actions"><button type="button" data-action="reject">Reject non-essential</button><button type="button" data-action="accept">Accept all</button><button type="button" class="dreams-customize" data-action="customize" aria-expanded="false" aria-controls="dreams-consent-options">Customize</button></div></div><div id="dreams-consent-options" hidden><h2>Cookie preferences</h2><label><input type="checkbox" checked disabled> Necessary <small>Always on: security, sign-in, requested preferences.</small></label><label><input name="analytics" type="checkbox"> Analytics <small>Google Analytics 4 measures visits after your permission.</small></label><label><input name="marketing" type="checkbox"> Marketing / Advertising <small>Meta Pixel measures advertising where configured. Google ads remain disabled until separately configured.</small></label><p class="dreams-signal" hidden>Your browser privacy signal keeps optional tracking off.</p><div class="dreams-consent-actions"><button type="button" data-action="save">Save choices</button><button type="button" data-action="close">Close preferences</button></div></div>';
  document.body.appendChild(banner);
  const options=banner.querySelector('#dreams-consent-options'),customize=banner.querySelector('[data-action=customize]');
  const analytics=banner.querySelector('[name=analytics]'),marketing=banner.querySelector('[name=marketing]');
  analytics.checked=state.analytics;marketing.checked=state.marketing;
  if(signal()){analytics.disabled=marketing.disabled=true;banner.querySelector('.dreams-signal').hidden=false;}
  const settingsLink=document.createElement('button');settingsLink.type='button';settingsLink.className='dreams-cookie-settings';settingsLink.textContent=es?'Ajustes de cookies':'Cookie settings';settingsLink.setAttribute('aria-controls','dreams-consent');
  (document.querySelector('.site-footer')||document.body).appendChild(settingsLink);
  function expand(show){options.hidden=!show;customize.setAttribute('aria-expanded',String(show));}
  function open(){banner.hidden=false;analytics.checked=state.analytics;marketing.checked=state.marketing;expand(true);customize.focus();}
  settingsLink.addEventListener('click',open);
  banner.addEventListener('click',event=>{
    const button=event.target.closest('button[data-action]');if(!button)return;
    const action=button.dataset.action;
    if(action==='accept')choose({analytics:true,marketing:true});
    if(action==='reject')choose({analytics:false,marketing:false});
    if(action==='save')choose({analytics:analytics.checked,marketing:marketing.checked});
    if(action==='customize')expand(options.hidden);
    if(action==='close'){expand(false);if(read()){banner.hidden=true;settingsLink.focus();}else customize.focus();}
  });
  banner.addEventListener('keydown',e=>{if(e.key==='Escape'){expand(false);customize.focus();}});
  banner.hidden=Boolean(read())||signal();
  clearOptional(state);update();
  // Adapter boundary: a future certified CMP can call this public setter and hide the custom UI.
  window.DreamsConsent={version:VERSION,get:()=>signal()?{analytics:false,marketing:false}:({...state}),set:choose,open,useExternalUI(){banner.hidden=true;settingsLink.hidden=true;}};
})();
