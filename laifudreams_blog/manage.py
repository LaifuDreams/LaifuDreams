"""Publish only explicitly human-reviewed JSON posts; or generate a content brief queue."""
from __future__ import annotations
import argparse
import datetime as dt
import json
import shutil
from pathlib import Path
from .core import BASE, read_post, validate, TZ


def approve(slug, reviewer, pub_date=None):
    p=BASE/'drafts'/(slug+'.json')
    post=read_post(p)
    if post['status']!='draft':raise ValueError('Only draft posts can be approved')
    date=pub_date or dt.datetime.now(TZ).date().isoformat()
    dt.date.fromisoformat(date)
    post.update(status='approved',publish_on=date,reviewed_by=reviewer)
    validate(post,need_approval=True)
    out=BASE/'published'/(slug+'.json')
    if out.exists():raise FileExistsError('Published post exists. Review before changing live content: '+str(out))
    out.write_text(json.dumps(post,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('APPROVED:', out, '\nScheduled:', date, '(America/New_York).')


def ideas(catalog,out):
    products=json.loads(Path(catalog).read_text(encoding='utf-8'))
    if isinstance(products,dict):
        if products.get('mode') == 'demo':
            raise ValueError('Synthetic demo catalog detected. Run Traffic Engine against the real LaifuDreams database first.')
        products=products.get('products',[])
    if not isinstance(products,list):raise ValueError('Expected list of product records')
    output=[]; used=set()
    for p in products:
        if not isinstance(p,dict):continue
        title=str(p.get('title') or p.get('name') or '').strip()
        if not title:continue
        word=title.split(' ')[0]
        if word.lower() in used:continue
        used.add(word.lower())
        output.append({
            'working_title':f'{word} Wallpaper Ideas: Make Your Phone Feel Like Your Dog',
            'audience_question':f'How can I find a {word.lower()} wallpaper that fits my device and looks like my pet?',
            'research_needed':['Confirm real product details and usage rights','Use original LaifuDreams artwork and an accurate screenshot','Add device-specific steps that work','Confirm the live product URL'],
            'review_gate':'Draft only; human verification required before publishing',
            'suggested_cta':'Show the matching LaifuDreams artwork, if available and genuinely relevant',
            'source_product':title})
        if len(output)>=12:break
    Path(out).parent.mkdir(parents=True,exist_ok=True)
    Path(out).write_text(json.dumps(output,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print('Created',len(output),'article briefs:',out)


def main():
    p=argparse.ArgumentParser(description='Safe local Journal manager')
    sub=p.add_subparsers(dest='action',required=True)
    a=sub.add_parser('approve',help='Copy a reviewed draft to approved content')
    a.add_argument('slug');a.add_argument('--reviewed-by',required=True);a.add_argument('--publish-on',help='YYYY-MM-DD (NY local date)')
    i=sub.add_parser('ideas',help='Turn product catalog into unapproved editorial briefs')
    i.add_argument('--catalog',required=True);i.add_argument('--out',required=True)
    t=sub.add_parser('check',help='Validate drafts and currently approved posts')
    args=p.parse_args()
    if args.action=='approve':approve(args.slug,args.reviewed_by,args.publish_on)
    elif args.action=='ideas':ideas(args.catalog,args.out)
    else:
        paths=list((BASE/'drafts').glob('*.json'))+list((BASE/'published').glob('*.json'))
        for x in paths:read_post(x,need_approval=x.parent.name=='published'); print('OK',x)
        print('Validated',len(paths),'posts')
if __name__=='__main__':main()
