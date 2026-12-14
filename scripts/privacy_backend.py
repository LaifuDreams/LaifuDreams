"""Shared Flask consent adapter. No identifiers or event data stored locally."""
import json,os,re,time,threading
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit
from urllib.request import Request,urlopen
from flask import request,session,jsonify
COOKIE='consent_v1'
def allowed_cookie(value):return bool(re.fullmatch(r'v2\.a[01]\.m1',value or ''))
def register_privacy(app,site,ga4,pixel=''):
    pool=ThreadPoolExecutor(max_workers=2,thread_name_prefix='meta-capi')
    capacity=threading.BoundedSemaphore(4)
    seen={};lock=threading.Lock()
    token=os.environ.get('DREAMS_META_CAPI_TOKEN','').strip()
    version=os.environ.get('DREAMS_META_GRAPH_VERSION','').strip()
    enabled=bool(token and pixel and re.fullmatch(r'v\d+\.\d+',version))
    @app.context_processor
    def privacy_config():
        p=request.path
        public=not(p.startswith(('/admin','/account','/api','/patreon','/profile','/user','/u/','/auth','/generate')) or p in {'/login','/join','/logout'})
        public=public and not request.host.split(':')[0].startswith('adult.') and not session.get('admin') and not session.get('laifudreams_admin')
        return {'dreams_privacy':{'enabled':public,'ga4':ga4,'meta':pixel,'capi':enabled,'site':site}}
    @app.after_request
    def privacy_headers(response):
        # Network-level Cloudflare reports still work. Block its injected browser beacon until it is removed in the dashboard.
        csp=response.headers.get('Content-Security-Policy',"default-src 'self'; base-uri 'self'; object-src 'none'")
        directives={}
        for part in csp.split(';'):
            words=part.strip().split()
            if words:directives[words[0]]=words[1:]
        for values in directives.values():
            values[:]=[v for v in values if 'cloudflareinsights.com' not in v]
        additions={'script-src':["'self'",'https://www.googletagmanager.com'],'connect-src':["'self'",'https://www.google-analytics.com','https://region1.google-analytics.com','https://analytics.google.com','https://region1.analytics.google.com','https://www.googletagmanager.com','https://stats.g.doubleclick.net'],'img-src':["'self'",'https://www.google-analytics.com','https://www.googletagmanager.com']}
        if pixel:
            additions['script-src'].append('https://connect.facebook.net');additions['connect-src'].append('https://www.facebook.com');additions['img-src'].append('https://www.facebook.com')
        for key,values in additions.items():
            target=directives.setdefault(key,["'self'"])
            for value in values:
                if value not in target:target.append(value)
        response.headers['Content-Security-Policy']='; '.join(k+' '+' '.join(v) for k,v in directives.items())
        response.headers.setdefault('Permissions-Policy','camera=(), microphone=(), geolocation=()')
        response.headers.setdefault('Referrer-Policy','strict-origin-when-cross-origin')
        response.headers.setdefault('Strict-Transport-Security','max-age=31536000')
        return response
    def send_event(event):
        try:
            body=json.dumps({'data':[event]}).encode()
            req=Request(f'https://graph.facebook.com/{version}/{pixel}/events',data=body,headers={'Content-Type':'application/json','Authorization':'Bearer '+token},method='POST')
            with urlopen(req,timeout=4) as r:r.read(2048)
        except Exception:
            # Never log token, payload, IP, browser ID or personal URLs.
            app.logger.warning('Optional Meta CAPI delivery failed')
        finally:capacity.release()
    @app.post('/api/privacy/meta-event')
    def dreams_meta_event():
        if not enabled:return ('',204)
        if request.content_length is None or request.content_length>2048:return ('',413)
        if request.headers.get('Origin')!='https://'+request.host or not request.is_json:return ('',403)
        if request.headers.get('Sec-GPC')=='1' or request.headers.get('DNT')=='1' or not allowed_cookie(request.cookies.get(COOKIE)):return ('',403)
        if session.get('admin') or session.get('laifudreams_admin'):return ('',403)
        data=request.get_json(silent=True) or {};eid=data.get('event_id','');path=data.get('path','')
        if not isinstance(eid,str) or not re.fullmatch(r'[A-Za-z0-9-]{8,80}',eid):return ('',400)
        if not isinstance(path,str) or not path.startswith('/') or path.startswith('//') or len(path)>500 or '?' in path or '#' in path:return ('',400)
        if path.startswith(('/admin','/account','/api','/login','/join','/user','/u/','/auth','/profile','/patreon','/generate')) or request.host.startswith('adult.'):return ('',403)
        now=time.time()
        with lock:
            for key,at in list(seen.items()):
                if now-at>60:seen.pop(key,None)
            if eid in seen:return ('',204)
            if len(seen)>=120:return ('',429)
            if not capacity.acquire(blocking=False):return ('',429)
            seen[eid]=now
        user_data={'client_user_agent':request.headers.get('User-Agent','')[:512]}
        # Only use the edge-supplied client IP if the connection is from localhost/proxy; never trust an arbitrary public header.
        if request.remote_addr in {'127.0.0.1','::1'} and request.headers.get('CF-Connecting-IP'):
            import ipaddress
            try:user_data['client_ip_address']=str(ipaddress.ip_address(request.headers['CF-Connecting-IP']))
            except ValueError:pass
        for key in ['_fbp','_fbc']:
            val=request.cookies.get(key,'')
            if re.fullmatch(r'fb\.\d+\.\d+\.[A-Za-z0-9_-]{1,200}',val):user_data[key[1:]]=val
        event={'event_name':'PageView','event_time':int(now),'event_id':eid,'action_source':'website','event_source_url':'https://'+request.host+path,'user_data':user_data}
        pool.submit(send_event,event)
        return ('',202)
