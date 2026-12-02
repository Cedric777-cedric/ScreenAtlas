"""Resolve missing art by source title + release year + format, not a bad ID.

Display-only ID corrections are recorded. Ambiguous matches are rejected.
"""
from pathlib import Path
import concurrent.futures,difflib,io,json,re,threading,urllib.request,urllib.parse,urllib.error
from PIL import Image
ROOT=Path(__file__).resolve().parent
STOP=threading.Event()

def get(url):
    if STOP.is_set():raise RuntimeError('Provider paused after rate limit')
    try:
        with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'ScreenAtlas-CourseProject/2.0'}),timeout=18) as r:return r.read()
    except urllib.error.HTTPError as e:
        if e.code==429:STOP.set()
        raise

def norm(x):return re.sub(r'[^a-z0-9]','',x.casefold())

def main():
    rows=json.loads((ROOT/'backend/data/works.json').read_text(encoding='utf8'))
    path=ROOT/'web/display_metadata.json';meta=json.loads(path.read_text(encoding='utf8'))
    cache=ROOT/'display_cache/catalog_v2/imdb_search';cache.mkdir(parents=True,exist_ok=True)
    pending=[w for w in rows if not(ROOT/'web/posters'/(w['work_id']+'.jpg')).exists()]
    failures={};resolved={}
    def one(w):
        try:
            p=cache/(w['work_id']+'.json')
            url='https://v3.sg.media-imdb.com/suggestion/x/'+urllib.parse.quote(w['title'].lower(),safe='')+'.json'
            if p.exists():data=json.loads(p.read_text(encoding='utf8'))
            else:data=json.loads(get(url));p.write_text(json.dumps(data,ensure_ascii=False),encoding='utf8')
            matches=[]
            for x in data.get('d',[]):
                if not re.fullmatch(r'tt\d+',x.get('id','')) or not x.get('i',{}).get('imageUrl'):continue
                if x.get('y')!=w.get('year'):continue
                q=x.get('qid','')
                if w['form']=='剧集' and q not in ['tvSeries','tvMiniSeries']:continue
                if w['form']=='电影' and q not in ['movie','tvMovie','short','tvShort','video']:continue
                a,b=norm(w['title']),norm(x.get('l',''))
                score=difflib.SequenceMatcher(None,a,b).ratio()
                if a!=b and score<.90:continue
                matches.append((score,x))
            matches.sort(key=lambda x:-x[0])
            if not matches or len(matches)>1 and matches[0][0]-matches[1][0]<.05:raise ValueError('No unambiguous title/year/format match')
            x=matches[0][1];art=x['i'];original=art['imageUrl']
            thumb=re.sub(r'\._V1_.*(?=\.[a-zA-Z]+$)','._V1_QL75_UX240_',original)
            im=Image.open(io.BytesIO(get(thumb)));im.load()
            if im.width<60 or im.height<im.width*1.1:raise ValueError('Not portrait art')
            im=im.convert('RGB');im.thumbnail((240,360));im.save(ROOT/'web/posters'/(w['work_id']+'.jpg'),quality=77,optimize=True)
            fields={'poster_provider':'IMDb title/year/format search','poster_source':'https://www.imdb.com/title/'+x['id']+'/', 'poster_original_url':original,'poster_url':thumb,'poster_cached':True,'poster_match':{'imdb_id':x['id'],'source_title':x['l'],'source_year':x['y'],'catalog_title':w['title'],'matched_format':x.get('qid')}}
            if x['id']!=w['imdb_id']:fields['poster_identity_override']={'catalog_imdb_id':w['imdb_id'],'verified_imdb_id':x['id'],'evidence':fields['poster_source'],'rule':'Unique title (exact or >=0.90 similarity), exact catalog year and compatible title format'}
            return w['work_id'],fields,None
        except Exception as e:return w['work_id'],{},str(e)[:160]
    print('Resolving missing posters',len(pending),flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        for n,(wid,fields,error) in enumerate(pool.map(one,pending),1):
            if fields:meta.setdefault(wid,{}).update(fields);resolved[wid]=fields.get('poster_identity_override') or fields['poster_match']
            if error:failures[wid]=error
            if n%25==0 or n==len(pending):
                path.write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf8');print('Posters',len(list((ROOT/'web/posters').glob('*.jpg'))),'resolved',len(resolved),'processed',n,flush=True)
    (ROOT/'provenance/poster_identity_resolution_v2.json').write_text(json.dumps({'resolved':resolved,'failures':failures,'rate_limited':STOP.is_set(),'raw_catalog_unchanged':True},ensure_ascii=False,indent=2),encoding='utf8')

if __name__=='__main__':main()
