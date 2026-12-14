#!/usr/bin/env python3
"""Sync YouTube uploads as DRAFTS. Never automatically publishes generated articles."""
import json, os, re, sys, urllib.parse, urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parent
DEST=ROOT/'data'/'video_hub.json'
def get(endpoint,**kwargs):
 kwargs['key']=os.environ['YOUTUBE_API_KEY']
 url='https://www.googleapis.com/youtube/v3/'+endpoint+'?'+urllib.parse.urlencode(kwargs)
 with urllib.request.urlopen(url,timeout=25) as r:return json.load(r)
def slugify(s):return re.sub(r'[^a-z0-9]+','-',s.lower()).strip('-')[:65] or 'pet-video'
def run():
 if not os.environ.get('YOUTUBE_API_KEY'):sys.exit('Set YOUTUBE_API_KEY environment variable first.')
 channel=os.environ.get('YOUTUBE_CHANNEL_ID')
 if not channel:
  d=get('channels',part='contentDetails',forHandle='LaifuDreams'); arr=d.get('items',[])
 else: arr=get('channels',part='contentDetails',id=channel).get('items',[])
 if not arr:sys.exit('Channel not found; set YOUTUBE_CHANNEL_ID.')
 playlist=arr[0]['contentDetails']['relatedPlaylists']['uploads']
 ids=[]; token=None
 while True:
  kw=dict(part='contentDetails',playlistId=playlist,maxResults=50)
  if token:kw['pageToken']=token
  d=get('playlistItems',**kw)
  ids.extend(x['contentDetails']['videoId'] for x in d.get('items',[]) if x.get('contentDetails',{}).get('videoId'))
  token=d.get('nextPageToken')
  if not token:break
 old={x['id']:x for x in (json.loads(DEST.read_text()) if DEST.exists() else [])}
 for start in range(0,len(ids),50):
  d=get('videos',part='snippet,contentDetails,status',id=','.join(ids[start:start+50]),maxResults=50)
  for x in d.get('items',[]):
   if x.get('status',{}).get('privacyStatus')!='public' or x.get('status',{}).get('embeddable') is False:continue
   i=x['id']; sn=x['snippet']; title=sn['title']; current=old.get(i,{})
   slug=current.get('slug') or slugify(title)+'-'+i[-5:].lower()
   thumbnail=sn.get('thumbnails',{}).get('high',sn.get('thumbnails',{}).get('default',{})).get('url','')
   current.update(id=i,slug=slug,title=title,thumbnail=thumbnail,published_at=sn.get('publishedAt',''),duration=x.get('contentDetails',{}).get('duration',''),youtube_description=sn.get('description',''),seo_title=current.get('seo_title') or title[:57],seo_description=current.get('seo_description') or ('Watch '+title+' on LaifuDreams and explore the inspiration behind our pet artwork.')[:154],article=current.get('article',''),highlights=current.get('highlights',[]),approved=current.get('approved',False))
   old[i]=current
 DEST.parent.mkdir(exist_ok=True,parents=True)
 tmp=DEST.with_suffix('.tmp');tmp.write_text(json.dumps(list(old.values()),indent=2,ensure_ascii=False)+'\n');tmp.replace(DEST)
 print(f'Synced {len(ids)} upload IDs; {len(old)} records. New records remain drafts.')
if __name__=='__main__':run()
