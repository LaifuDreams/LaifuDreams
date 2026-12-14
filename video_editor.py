#!/usr/bin/env python3
"""Local-only video article preparation and review; never writes without explicit command."""
import argparse,json,re,sys,os,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
DB=ROOT/'data/video_hub.json'
def load():
 data=json.loads(DB.read_text(encoding='utf-8'))
 if not isinstance(data,list):raise ValueError('Expected video record list')
 return data
def save(data):
 fd,name=tempfile.mkstemp(prefix='.video_hub_',suffix='.tmp',dir=DB.parent)
 try:
  with os.fdopen(fd,'w',encoding='utf-8') as f:
   json.dump(data,f,ensure_ascii=False,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
  os.replace(name,DB)
 finally:
  if os.path.exists(name):os.unlink(name)
def find(data,key):
 matches=[v for v in data if v.get('id')==key or v.get('slug')==key]
 if len(matches)!=1:raise ValueError('Video not found or ambiguous: '+key)
 return matches[0]
p=argparse.ArgumentParser(description='LaifuDreams video article editor')
sub=p.add_subparsers(dest='action',required=True)
sub.add_parser('list')
for action in ('prompt','show','approve','unpublish'):
 s=sub.add_parser(action);s.add_argument('video')
s=sub.add_parser('set-article');s.add_argument('video');s.add_argument('file',type=Path)
s=sub.add_parser('set-seo');s.add_argument('video');s.add_argument('--title',required=True);s.add_argument('--description',required=True)
s=sub.add_parser('set-highlights');s.add_argument('video');s.add_argument('file',type=Path)
a=p.parse_args()
try:
 data=load()
 if a.action=='list':
  for v in data:print(('LIVE ' if v.get('approved') else 'DRAFT'),v['id'],v['title'][:85],f"({len(v.get('article','').split())} words)")
  sys.exit(0)
 v=find(data,a.video) if hasattr(a,'video') else None
 if a.action=='show':
  print(json.dumps({k:v.get(k) for k in ('id','slug','title','seo_title','seo_description','article','highlights','approved')},indent=2,ensure_ascii=False))
 elif a.action=='prompt':
  print(f'''Write a 200–400 word ORIGINAL article for this LaifuDreams video.\nVideo: {v['title']}\nYouTube description (reference only; do not copy): {v.get('youtube_description','')}\nDuration: {v.get('duration','')}\n\nUse only verified details from watching the video and creator notes. Do not invent actions, timestamps, products, or production methods. Write 3–5 short paragraphs covering what viewers actually see, creative inspiration, what makes the pet/scene special, and a useful related wallpaper or pet-art connection. Friendly, clear, not salesy. Avoid repeating intros across videos. Mention AI assistance only when true. Include specific details and explain what a viewer learns or enjoys. If visual information is missing, ask for scene notes rather than guessing. Save the reviewed article to a UTF-8 .txt file, then use set-article.\n''')
 elif a.action=='set-article':
  article=a.file.read_text(encoding='utf-8').strip();words=len(article.split())
  if words<200 or words>400:raise ValueError(f'Article must be 200–400 words; found {words}')
  v['article']=article;v['approved']=False;save(data);print('Article saved as DRAFT:',words,'words')
 elif a.action=='set-seo':
  if len(a.title)>60 or len(a.description)>155:raise ValueError('SEO title max 60 chars; description max 155 chars')
  v['seo_title']=a.title.strip();v['seo_description']=a.description.strip();v['approved']=False;save(data);print('SEO updated; video set to DRAFT')
 elif a.action=='set-highlights':
  lines=[x.strip() for x in a.file.read_text(encoding='utf-8').splitlines() if x.strip()]
  if len(lines)>8 or any(len(x)>180 for x in lines):raise ValueError('Max 8 highlights, 180 chars each')
  v['highlights']=lines;v['approved']=False;save(data);print('Highlights saved; video set to DRAFT')
 elif a.action=='approve':
  if len(v.get('article','').split())<200:raise ValueError('Article needs at least 200 words')
  if not v.get('seo_title') or len(v['seo_title'])>60 or not v.get('seo_description') or len(v['seo_description'])>155:raise ValueError('SEO title/description missing or too long')
  if not re.fullmatch(r'[A-Za-z0-9_-]{11}',v.get('id','')):raise ValueError('Invalid YouTube ID')
  print('Review:',v['title'],'\n',v['article'][:300],'...')
  if input('Confirm video watched, article factual and original, publish? Type PUBLISH: ').strip()!='PUBLISH':sys.exit('Cancelled; unchanged')
  v['approved']=True;save(data);print('PUBLISHED:',v['slug'])
 elif a.action=='unpublish':
  v['approved']=False;save(data);print('Returned to draft:',v['slug'])
except (OSError,ValueError,KeyError) as e:sys.exit('ERROR: '+str(e))
