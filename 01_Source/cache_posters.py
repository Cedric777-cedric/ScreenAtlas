"""Cache identity-matched portrait artwork for the demo/study only."""
from pathlib import Path
import json,re,urllib.request,urllib.parse,concurrent.futures,io,time
from PIL import Image
ROOT=Path(__file__).resolve().parent
def get(url):
 req=urllib.request.Request(url,headers={'User-Agent':'ScreenAtlas-CourseProject/1.0'})
 with urllib.request.urlopen(req,timeout=20) as r:return r.read()
def main():
 meta=json.loads((ROOT/'web/display_metadata.json').read_text(encoding='utf8'))
 ids=set(json.loads((ROOT/'web/zh_titles.json').read_text(encoding='utf8')))
 rows=[r for r in json.loads((ROOT/'backend/data/works.json').read_text(encoding='utf8')) if r['work_id'] in ids]
 target=ROOT/'web/posters';target.mkdir(exist_ok=True)
 pages={'jw_tm979688':'Homunculus_(film)','jw_tm440678':'Revenger_(film)','jw_tm205870':'Message_from_the_King_(film)','jw_tm420745':'How_It_Ends_(2018_film)','jw_tm102337':'A_Nightmare_on_Elm_Street_(2010_film)','jw_tm518467':'Dragon_Rider_(film)','jw_tm141707':'Blood_and_Bone'}
 def one(w):
  k=w['work_id'];m=meta.setdefault(k,{})
  dest=target/(k+'.jpg')
  if dest.exists():return k,m
  try:
   if not m.get('poster_url'):
    page=pages.get(k,m.get('page') or w['title'])
    j=json.loads(get('https://en.wikipedia.org/api/rest_v1/page/summary/'+urllib.parse.quote(page,safe='')))
    image=j.get('thumbnail',{});context=j.get('description','')+' '+j.get('extract','')[:350]
    if j.get('type')=='disambiguation' or str(w['year']) not in context:return k,m
    if image.get('source') and image.get('height',0)>image.get('width',1)*1.15:
     m.update(poster_url=image['source'],poster_source=j['content_urls']['desktop']['page'],poster_provider='Wikipedia')
   if m.get('poster_url'):
    raw=get(m['poster_url']);im=Image.open(io.BytesIO(raw)).convert('RGB');im.thumbnail((180,270));im.save(dest,quality=75,optimize=True)
    m['poster_cached']=True;m['poster_original_url']=m['poster_url']
  except Exception as e:print('No cached poster',k,type(e).__name__,flush=True)
  return k,m
 with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
  for k,m in ex.map(one,rows):meta[k]=m
 (ROOT/'web/display_metadata.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf8')
 print('Cached portrait artwork:',len(list(target.glob('*.jpg'))),'/',len(ids),flush=True)
if __name__=='__main__':main()
