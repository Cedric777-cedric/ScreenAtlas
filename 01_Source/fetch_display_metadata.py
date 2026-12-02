"""Fetch display-only labels by IMDb ID; recommendation inputs are unchanged."""
import json,urllib.request,urllib.parse,urllib.error,time,concurrent.futures,re,hashlib,threading
from pathlib import Path
ROOT=Path(__file__).resolve().parent;CACHE=ROOT/'display_cache';CACHE.mkdir(exist_ok=True)
UA='ScreenAtlas-CourseProject/1.0 (educational metadata matching)'
RATE_LIMITED=threading.Event()
def get(url):
 if RATE_LIMITED.is_set():raise RuntimeError('Metadata service rate limited; retry later, using cached data now.')
 for i in range(3):
  try:
   with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':UA,'Accept':'application/json'}),timeout=35) as r:return json.load(r)
  except urllib.error.HTTPError as e:
   if e.code==429:
    RATE_LIMITED.set();raise
   if i==2:raise
   time.sleep(i+1)
  except Exception:
   if i==2:raise
   time.sleep(i+1)
def main():
 rows=json.loads((ROOT/'backend/data/works.json').read_text(encoding='utf8'))
 output=ROOT/'web/display_metadata.json';meta=json.loads(output.read_text(encoding='utf8')) if output.exists() else {}
 batches=[rows[i:i+100] for i in range(0,len(rows),100)]
 def batch(pair):
  n,rs=pair;p=CACHE/f'wd-simple-{n:03d}.json'
  if p.exists():return json.loads(p.read_text(encoding='utf8'))
  if RATE_LIMITED.is_set():return {'results':{'bindings':[]}}
  vals=' '.join(json.dumps(r['imdb_id']) for r in rs)
  q='SELECT ?item ?imdb ?label ?page WHERE { VALUES ?imdb { '+vals+' } ?item wdt:P345 ?imdb . OPTIONAL { ?item rdfs:label ?label FILTER(LANG(?label)="zh") } OPTIONAL { ?article schema:about ?item; schema:isPartOf <https://en.wikipedia.org/>; schema:name ?page } }'
  try:
   j=get('https://query.wikidata.org/sparql?'+urllib.parse.urlencode({'query':q,'format':'json'}));p.write_text(json.dumps(j,ensure_ascii=False),encoding='utf8');return j
  except Exception as e:print('Metadata batch failed',n,getattr(e,'code',type(e).__name__),flush=True);return {'results':{'bindings':[]}}
 matched={}
 with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
  for n,j in enumerate(ex.map(batch,enumerate(batches))):
   for b in j['results']['bindings']:
    imdb=b['imdb']['value'];label=b.get('label',{}).get('value','');page=b.get('page',{}).get('value','')
    if imdb not in matched or (label and not matched[imdb].get('title_zh')):matched[imdb]={'title_zh':label,'page':page,'title_source':b['item']['value'].replace('http:','https:')}
   print('Label batches',n+1,'/',len(batches),flush=True)
 for r in rows:
  m=matched.get(r['imdb_id'],{});meta.setdefault(r['work_id'],{}).update(m)
  alias=next((s for s in r['aliases'] if re.search(r'[\u3400-\u9fff]',s)),None)
  if alias:meta[r['work_id']]['title_zh']=alias
 output.write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf8')
 wanted=set(json.loads((ROOT/'web/zh_synopses.json').read_text(encoding='utf8')))
 def art(r):
  wid=r['work_id'];m=meta.get(wid,{})
  if m.get('poster_url'):return wid,m
  try:
   if r['form']=='剧集':
    j=get('https://api.tvmaze.com/lookup/shows?imdb='+r['imdb_id'])
    if j.get('externals',{}).get('imdb')==r['imdb_id'] and j.get('image'):
     m.update(poster_url=j['image']['medium'],poster_source=j['url'],poster_provider='TVmaze')
   if not m.get('poster_url') and m.get('page'):
    j=get('https://en.wikipedia.org/api/rest_v1/page/summary/'+urllib.parse.quote(m['page'],safe=''))
    image=j.get('thumbnail') or {}
    # Reject landscape photos, logos and cast images; use a portrait cover when available.
    if image.get('source') and image.get('height',0)>image.get('width',1)*1.15:
     m.update(poster_url=image['source'],poster_source=j.get('content_urls',{}).get('desktop',{}).get('page','https://en.wikipedia.org/wiki/'+urllib.parse.quote(m['page'])),poster_provider='Wikipedia')
  except Exception as e:print('Artwork unavailable',wid,type(e).__name__,flush=True)
  return wid,m
 with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
  for wid,m in ex.map(art,[r for r in rows if r['work_id'] in wanted]):meta[wid]=m
 output.write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf8')
 print('Chinese labels',sum(bool(m.get('title_zh')) for m in meta.values()),'/',len(rows),'artwork',sum(bool(meta[i].get('poster_url')) for i in wanted),'/',len(wanted),flush=True)
if __name__=='__main__':main()
