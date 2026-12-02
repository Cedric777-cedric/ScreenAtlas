"""Fill uncached catalog art via Cinemeta/MetaHub, using exact IMDb IDs.

This is an independent public metadata/image provider, not a retry of IMDb's
rate-limited endpoint. Stop on rate limiting; source checks are saved per work.
"""
from pathlib import Path
import concurrent.futures, io, json, re, threading, urllib.request, difflib
from PIL import Image

ROOT=Path(__file__).resolve().parent
STOP=threading.Event()
OVERRIDES={
    'jw_ts22318':('tt0421482','https://www.imdb.com/title/tt0421482/'),
    'jw_tm221225':('tt3137630','https://www.imdb.com/title/tt3137630/'),
}
def get(url):
    if STOP.is_set():raise RuntimeError('Provider rate limit; stopped')
    try:
        with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'ScreenAtlas-CourseProject/1.0'}),timeout=14) as r:return r.read()
    except urllib.error.HTTPError as e:
        if e.code==429:STOP.set()
        raise
def main():
    path=ROOT/'web/display_metadata.json';meta=json.loads(path.read_text(encoding='utf8'))
    manual=ROOT/'provenance/manual_poster_corrections.json'
    if manual.exists():
        for wid,fields in json.loads(manual.read_text(encoding='utf8')).items():meta.setdefault(wid,{}).update(fields)
    rows=json.loads((ROOT/'backend/data/works.json').read_text(encoding='utf8'))
    priority=set(json.loads((ROOT/'web/zh_titles.json').read_text(encoding='utf8')))
    folder=ROOT/'web/posters'
    failures={}
    def one(w):
        wid=w['work_id'];dest=folder/(wid+'.jpg')
        if dest.exists() and meta.get(wid,{}).get('poster_provider'):return wid,{},None
        imdb=OVERRIDES.get(wid,(w.get('imdb_id',''),''))[0]
        if not re.fullmatch(r'tt\d+',imdb):return wid,{},'No IMDb ID'
        kind='series' if wid.startswith('jw_ts') else 'movie'
        try:
            data=json.loads(get(f'https://v3-cinemeta.strem.io/meta/{kind}/{imdb}.json')).get('meta') or {}
            if data.get('id')!=imdb:return wid,{},'Provider returned a different ID'
            years=[int(s) for s in re.findall(r'\d{4}',str(data.get('year','')))]
            norm=lambda value:re.sub(r'[^a-z0-9]+','',value.lower())
            a,b=norm(w['title']),norm(data.get('name') or '')
            # Known alternate release names; other weak matches require review.
            aliases={'jw_tm361588','jw_tm271974','jw_ts80090','jw_tm321149','jw_ts70529','jw_ts53936'}
            if a and b and difflib.SequenceMatcher(None,a,b).ratio()<.52 and not(a in b or b in a) and wid not in aliases:
                return wid,{},'Title mismatch: manual review required'
            if years and w.get('year') and not min(years)-2<=int(w['year'])<=max(years)+2:
                return wid,{},'Year mismatch: manual review required'
            url=data.get('poster','')
            if not url.startswith(('https://images.metahub.space/','https://image.tmdb.org/')):
                return wid,{},'No supported poster'
            im=Image.open(io.BytesIO(get(url)));im.load()
            if im.width<60 or im.height<90 or im.height<im.width*1.1:return wid,{},'Not usable portrait art'
            im=im.convert('RGB');im.thumbnail((240,360));im.save(dest,quality=77,optimize=True)
            fields={'poster_provider':'Cinemeta / MetaHub','poster_source':f'https://www.imdb.com/title/{imdb}/',
                    'poster_url':url,'poster_original_url':url,'poster_cached':True,
                    'poster_match':{'imdb_id':imdb,'source_title':data.get('name'),'source_year':data.get('year'),'catalog_title':w['title']}}
            if wid in OVERRIDES:fields['poster_identity_override']={'catalog_imdb_id':w.get('imdb_id'),'verified_imdb_id':imdb,'evidence':OVERRIDES[wid][1]}
            return wid,fields,None
        except Exception as e:return wid,{},type(e).__name__+': '+str(e)[:100]
    def save():
        path.write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf8')
        files={p.stem for p in folder.glob('*.jpg')}
        report={'catalog_total':len(rows),'catalog_posters':len(files),'priority_total':len(priority),'priority_posters':len(priority&files),
                'priority_missing':sorted(priority-files),'failures':failures,'rate_limited':STOP.is_set(),
                'identity_policy':'IMDb ID and source title/year-range checks, with documented display-only ID corrections; original recommender data unchanged.'}
        (ROOT/'provenance/poster_coverage.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
        return report
    previous=json.loads((ROOT/'provenance/poster_coverage.json').read_text(encoding='utf8')).get('failures',{})
    # Do not repeat already checked unresolvable records during a resumed run.
    failures.update(previous)
    pending=sorted((w for w in rows if (not (folder/(w['work_id']+'.jpg')).exists() or not meta.get(w['work_id'],{}).get('poster_provider')) and w['work_id'] not in previous),key=lambda w:w['work_id'] not in priority)
    print('Alternate source; missing',len(pending),flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for n,(wid,fields,error) in enumerate(pool.map(one,pending),1):
            meta.setdefault(wid,{}).update(fields)
            if error:failures[wid]=error
            if n%50==0 or n==len(pending):
                r=save();print(json.dumps({k:r[k] for k in ['catalog_posters','priority_posters','rate_limited']}),'processed',n,flush=True)
    r=save();print(json.dumps({k:v for k,v in r.items() if k!='failures'}),flush=True)
if __name__=='__main__':main()
