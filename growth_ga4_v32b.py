"""Aggregate GA4 reporting. Web requests read the local snapshot only."""
import argparse, datetime as dt, json, os, re, shutil, stat, subprocess, tempfile, time
from pathlib import Path
from ga4_language import collect_languages
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError

ROOT = Path.home() / 'Library/Application Support/Laifudreams Secrets'
NAME = 'ga4-growth-v32b.json'
PERIODS = ('7', '30', '90')
METRICS = ('activeUsers', 'sessions', 'engagedSessions', 'screenPageViews')
EVENTS = ('view_item', 'begin_checkout')
KEYS = METRICS + EVENTS
SCHEMA = 1
MAX_BYTES = 131072
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs): return None

def private(path, directory=False):
    s = path.lstat()
    if s.st_uid != os.getuid() or s.st_mode & 0o077 or not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode)):
        raise ValueError('Private analytics storage permissions are unsafe.')

def number(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{1,16}',value): raise ValueError('Unexpected GA4 metric format.')
    return int(value)

def report_values(data, names, dimensions=()):
    if tuple(h.get('name') for h in data.get('metricHeaders', [])) != tuple(names): raise ValueError('Unexpected GA4 metric schema.')
    if tuple(h.get('name') for h in data.get('dimensionHeaders', [])) != tuple(dimensions): raise ValueError('Unexpected GA4 dimension schema.')
    rows = data.get('rows', [])
    if data.get('rowCount',len(rows)) != len(rows): raise ValueError('Incomplete GA4 response.')
    meta = data.get('metadata',{})
    if meta.get('subjectToThresholding') or meta.get('dataLossFromOtherRow') or meta.get('samplingMetadatas') or meta.get('schemaRestrictionResponse',{}).get('activeMetricRestrictions'):
        return None
    out=[]
    for row in rows:
        vals = row.get('metricValues',[]); dims = row.get('dimensionValues',[])
        if len(vals)!=len(names) or len(dims)!=len(dimensions): raise ValueError('Unexpected GA4 row schema.')
        out.append((tuple(d['value'] for d in dims),tuple(number(v['value']) for v in vals)))
    return out

# LD-ADMIN-DAILY-VISITORS-V1
def _daily_visitors(call, now):
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        report = call({
            'dateRanges': [{'startDate': '90daysAgo', 'endDate': 'yesterday'}],
            'dimensions': [{'name': 'date'}],
            'metrics': [{'name': 'activeUsers'}],
            'keepEmptyRows': True,
            'limit': 90,
        })
        values = report_values(report, ('activeUsers',), ('date',))
        if values is None:
            return {'state': 'limited'}
        timezone = report['metadata']['timeZone']
        today = now.astimezone(ZoneInfo(timezone)).date()
        first = today - dt.timedelta(days=90)
        counts = {}
        for dimensions, metrics in values:
            label = dimensions[0]
            if not re.fullmatch(r'[0-9]{8}', label):
                raise ValueError('Unexpected visitor date.')
            day = dt.date(int(label[:4]), int(label[4:6]), int(label[6:]))
            if day in counts or not first <= day < today:
                raise ValueError('Visitor date outside report window.')
            counts[day] = metrics[0]
        days = [first + dt.timedelta(days=offset) for offset in range(90)]
        return {'state': 'ready', 'timezone': timezone, 'days': [
            {'date': day.isoformat(), 'users': counts.get(day, 0)} for day in days
        ]}
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, ZoneInfoNotFoundError):
        return {'state': 'unavailable'}


def _daily_snapshot(data, selected):
    daily = data.get('daily_visitors')
    if daily is None:
        return None
    if not isinstance(daily, dict):
        return {'state': 'unavailable'}
    state = daily.get('state')
    if state != 'ready':
        return {'state': state if state == 'limited' else 'unavailable'}
    days = daily.get('days')
    timezone = daily.get('timezone')
    if not isinstance(days, list) or len(days) != 90 or not isinstance(timezone, str):
        return {'state': 'unavailable'}
    try:
        previous = dt.date.fromisoformat(days[0]['date']) - dt.timedelta(days=1)
        for row in days:
            day = dt.date.fromisoformat(row['date'])
            count = row['users']
            if day - previous != dt.timedelta(days=1) or type(count) is not int or not 0 <= count < 10**16:
                raise ValueError('Invalid daily visitor point.')
            previous = day
    except (KeyError, TypeError, ValueError, OverflowError):
        return {'state': 'unavailable'}
    return {'state': 'ready', 'timezone': timezone, 'days': days[-int(selected):]}


def collect(call, now=None):
    periods={}; languages={}; now=now or dt.datetime.now(dt.timezone.utc)
    for days in PERIODS:
        date=[{'startDate':days+'daysAgo','endDate':'yesterday'}]
        common={'dateRanges':date,'keepEmptyRows':True}
        raw=call(dict(common,metrics=[{'name':k} for k in METRICS]))
        rows=report_values(raw,METRICS)
        if rows is not None and len(rows)>1: raise ValueError('Unexpected aggregate row count.')
        values=dict(zip(METRICS,rows[0][1] if rows else ([None]*len(METRICS) if rows is None else [0]*len(METRICS))))
        raw2=call(dict(common,dimensions=[{'name':'eventName'}],metrics=[{'name':'eventCount'}],dimensionFilter={'filter':{'fieldName':'eventName','inListFilter':{'values':list(EVENTS),'caseSensitive':True}}},limit=10))
        events=report_values(raw2,('eventCount',),('eventName',))
        values.update({k:None if events is None else 0 for k in EVENTS})
        seen=set()
        for dims, nums in events or []:
            if dims[0] not in EVENTS or dims[0] in seen: raise ValueError('Unexpected event response.')
            seen.add(dims[0]); values[dims[0]]=nums[0]
        periods[days]=values
        languages[days]=collect_languages(call, common, report_values)
    return {'schema':SCHEMA,'refreshed':now.isoformat(),'periods':periods, 'daily_visitors':_daily_visitors(call, now), 'languages':languages}

def validate(data):
    if data.get('schema')!=SCHEMA or set(data.get('periods',{}))!=set(PERIODS): raise ValueError('Invalid analytics snapshot.')
    stamp=dt.datetime.fromisoformat(data['refreshed']); now=dt.datetime.now(dt.timezone.utc)
    if stamp.tzinfo is None or stamp>now+dt.timedelta(minutes=5): raise ValueError('Invalid snapshot time.')
    for vals in data['periods'].values():
        if set(vals)!=set(KEYS) or any(v is not None and (type(v) is not int or not 0<=v<10**16) for v in vals.values()): raise ValueError('Invalid snapshot values.')
    return stamp

def snapshot(selected, root=None):
    root=ROOT if root is None else root
    if selected not in PERIODS: return {'state':'unsupported'}
    try:
        private(root,True); path=root/NAME; private(path)
        with path.open('rb') as f: raw=f.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES: raise ValueError('Oversized snapshot.')
        data=json.loads(raw); stamp=validate(data)
        return {'state':'ready','refreshed':stamp.strftime('%Y-%m-%d %H:%M UTC'),'stale':dt.datetime.now(dt.timezone.utc)-stamp>dt.timedelta(hours=36),'values':data['periods'][selected], 'daily_visitors':_daily_snapshot(data, selected), 'languages':data.get('languages', {}).get(selected)}
    except FileNotFoundError: return {'state':'missing'}
    except (OSError,ValueError,TypeError,KeyError,AttributeError): return {'state':'unavailable'}

def save(data, root=None):
    root=ROOT if root is None else root
    validate(data); private(root,True); path=root/NAME
    if path.exists() or path.is_symlink(): private(path)
    fd,tmp=tempfile.mkstemp(dir=root,prefix='.ga4-growth-')
    try:
        with os.fdopen(fd,'w') as f:
            os.fchmod(f.fileno(),0o600); json.dump(data,f); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally: Path(tmp).unlink(missing_ok=True)

def refresh(property_id,project):
    if not re.fullmatch(r'[0-9]{1,20}',property_id) or not re.fullmatch(r'[a-z][a-z0-9-]{4,28}[a-z0-9]',project): raise ValueError('Use the numeric GA4 property ID and Google Cloud project ID.')
    private(ROOT,True)
    gcloud=shutil.which('gcloud')
    if not gcloud: raise ValueError('Google Cloud CLI not found. Install and authenticate it first.')
    try:
        result=subprocess.run([gcloud,'auth','application-default','print-access-token','--quiet'],capture_output=True,text=True,check=True,timeout=45)
        token=result.stdout.strip()
    except (subprocess.SubprocessError,OSError): raise ValueError('Google authentication failed. Check local Application Default Credentials.') from None
    if not token or not re.fullmatch(r'[A-Za-z0-9._~+/=-]{20,8192}',token): raise ValueError('Unexpected local access token format.')
    opener=build_opener(NoRedirect()); url='https://analyticsdata.googleapis.com/v1beta/properties/'+property_id+':runReport'
    def call(payload):
        req=Request(url,data=json.dumps(payload).encode(),headers={'Authorization':'Bearer '+token,'x-goog-user-project':project,'Content-Type':'application/json'},method='POST')
        try:
            with opener.open(req,timeout=25) as r: raw=r.read(MAX_BYTES+1)
        except HTTPError as e: raise ValueError('Google Analytics API returned HTTP '+str(e.code)+'. Check API activation, account access, property ID and project permissions.') from None
        except OSError: raise ValueError('Google Analytics API connection failed.') from None
        if len(raw)>MAX_BYTES: raise ValueError('Unexpectedly large GA4 response.')
        return json.loads(raw)
    save(collect(call)); print('PASS GA4 aggregate reports refreshed (7, 30 and 90 complete days). No credentials or raw event rows saved.')

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--property',required=True); p.add_argument('--project',required=True); a=p.parse_args()
    try: refresh(a.property,a.project)
    except (OSError,ValueError,KeyError,TypeError,AttributeError): p.exit(1,'GA4 refresh stopped. '+ 'Check the local authentication, API access and private storage configuration. Existing snapshot retained if refresh failed.\n')
if __name__=='__main__': main()
