"""Cache real posters from IMDb's public title metadata, matched by stable ID.

Build-time only. Never changes recommender inputs or blind-study allocations.
Run with a Python environment containing Pillow; requests are bounded and resumable.
"""
from pathlib import Path
import concurrent.futures, io, json, re, threading, time, urllib.request
from PIL import Image

ROOT = Path(__file__).resolve().parent
LOCK = threading.Lock()
STOP = threading.Event()

def get(url):
    if STOP.is_set():
        raise RuntimeError('Remote rate limit; resume later')
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (ScreenAtlas course project)'})
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        if error.code == 429:
            STOP.set()
        raise

def main():
    rows = json.loads((ROOT/'backend/data/works.json').read_text(encoding='utf8'))
    priority = set(json.loads((ROOT/'web/zh_titles.json').read_text(encoding='utf8')))
    path = ROOT/'web/display_metadata.json'
    metadata = json.loads(path.read_text(encoding='utf8'))
    folder = ROOT/'web/posters'; folder.mkdir(exist_ok=True)
    errors = {}
    def one(work):
        wid = work['work_id']; dest = folder/(wid+'.jpg')
        if dest.exists():
            return wid, {}, None
        imdb = work.get('imdb_id', '')
        if not re.fullmatch(r'tt\d+', imdb):
            return wid, {}, 'No IMDb identifier'
        try:
            url = 'https://v3.sg.media-imdb.com/suggestion/x/'+imdb+'.json'
            result = json.loads(get(url))
            matches = [item for item in result.get('d', []) if item.get('id') == imdb]
            if not matches:
                return wid, {}, 'IMDb identifier not returned'
            item = matches[0]
            if item.get('y') and work.get('year') and abs(int(item['y'])-int(work['year'])) > 2:
                return wid, {}, 'Source year differs; requires manual review'
            art = item.get('i', {})
            if not art.get('imageUrl') or art.get('height', 0) < art.get('width', 0)*1.1:
                return wid, {}, 'No portrait image in source'
            original = art['imageUrl']
            # Ask the image CDN for a bounded thumbnail, retaining the source URL.
            thumb = re.sub(r'\._V1_.*(?=\.[a-zA-Z]+$)', '._V1_QL75_UX240_', original)
            raw = get(thumb)
            image = Image.open(io.BytesIO(raw)); image.load()
            if image.width < 60 or image.height < 90 or image.height < image.width*1.1:
                return wid, {}, 'Downloaded image is not a usable portrait'
            image = image.convert('RGB'); image.thumbnail((240, 360))
            image.save(dest, quality=77, optimize=True)
            return wid, {'poster_provider':'IMDb','poster_source':'https://www.imdb.com/title/'+imdb+'/',
                         'poster_original_url':original,'poster_url':thumb,'poster_cached':True,
                         'poster_match':{'imdb_id':imdb,'source_title':item.get('l'),
                                         'source_year':item.get('y'),'catalog_title':work['title']}}, None
        except Exception as error:
            return wid, {}, type(error).__name__+': '+str(error)[:130]
    pending = sorted((work for work in rows if not (folder/(work['work_id']+'.jpg')).exists()),
                     key=lambda work:work['work_id'] not in priority)
    def save():
        path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf8')
        files = {p.stem for p in folder.glob('*.jpg')}
        report = {'catalog_total':len(rows),'catalog_posters':len(files),
                  'priority_total':len(priority),'priority_posters':len(priority & files),
                  'priority_missing':sorted(priority-files),'failures':errors,
                  'identity_policy':'Exact IMDb identifier, source year within 2 years, portrait image validated. Existing Wikipedia/TVmaze matches retained.',
                  'rate_limited':STOP.is_set()}
        (ROOT/'provenance/poster_coverage.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
        return report
    print('Missing catalog posters:',len(pending),'priority:',sum(w['work_id'] in priority for w in pending),flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for count, (wid, fields, error) in enumerate(pool.map(one, pending),1):
            metadata.setdefault(wid,{}).update(fields)
            if error: errors[wid]=error
            if count%50 == 0 or count == len(pending):
                report = save()
                print(json.dumps({k:report[k] for k in ['catalog_posters','priority_posters','rate_limited']}), 'processed',count,flush=True)
    print(json.dumps(save(),ensure_ascii=False),flush=True)

if __name__ == '__main__': main()
