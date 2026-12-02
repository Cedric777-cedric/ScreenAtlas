"""Resumable display enrichment. Public catalog text only; never study answers.

Translations are machine translations, not verified release names. Existing
human-reviewed titles/synopses take priority. Stop a provider on HTTP 429.
"""
from pathlib import Path
import argparse, concurrent.futures, hashlib, io, json, re, threading, time
import urllib.request, urllib.parse, urllib.error

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / 'display_cache' / 'catalog_v2'
STOP_TRANSLATE = threading.Event()
STOP_ART = threading.Event()
UA = 'ScreenAtlas-CourseProject/2.0 (public catalog metadata)'


def get(url, stop, timeout=25):
    if stop.is_set():
        raise RuntimeError('Provider paused after rate limit')
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA}), timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 429:
            stop.set()
        raise


def translations(rows):
    CACHE.mkdir(parents=True, exist_ok=True)
    target = ROOT / 'web/catalog_zh.json'
    out = json.loads(target.read_text(encoding='utf8')) if target.exists() else {}
    pending = [w for w in rows if w['work_id'] not in out]
    batches, batch, size = [], [], 0
    for w in pending:
        text = f"【SA{len(batch):04d}】\nTitle: {w['title']}\nSynopsis: {w.get('synopsis') or 'No synopsis is available in the source.'}\n"
        if batch and (size + len(text) > 3300 or len(pending)<150):
            batches.append(batch); batch = []; size = 0
        batch.append(w); size += len(text)
    if batch:
        batches.append(batch)

    def one(rs):
        text = '\n'.join(f"【SA{n:04d}】\nTitle: {w['title']}\nSynopsis: {w.get('synopsis') or 'No synopsis is available in the source.'}" for n, w in enumerate(rs))
        digest = hashlib.sha256(text.encode()).hexdigest()
        cache = CACHE / ('translate-' + digest + '.json')
        try:
            if cache.exists():
                result = json.loads(cache.read_text(encoding='utf8'))
            else:
                url = 'https://translate.googleapis.com/translate_a/single?' + urllib.parse.urlencode({'client': 'gtx', 'sl': 'en', 'tl': 'zh-CN', 'dt': 't', 'q': text})
                result = json.loads(get(url, STOP_TRANSLATE))
                cache.write_text(json.dumps(result, ensure_ascii=False), encoding='utf8')
            rendered = ''.join(x[0] for x in result[0] if x and isinstance(x[0], str))
            pieces = re.split(r'【\s*SA\s*(\d{4})\s*】', rendered)
            mapped = {int(pieces[n]): pieces[n+1].strip() for n in range(1, len(pieces)-1, 2)}
            if set(mapped) != set(range(len(rs))):
                raise ValueError('Translation boundary mismatch; refusing misaligned text')
            output = {}
            for n, w in enumerate(rs):
                lines = mapped[n].splitlines()
                title = re.sub(r'^(?:(?:作品名称|作品名|书名|游戏名称|电影名称|影片名称|头衔|称号|标题|片名|名称|Title)\s*[:：]\s*)+', '', lines[0],flags=re.I).strip(' 《》“”\"')
                synopsis = re.sub(r'^(?:剧情简介|剧情摘要|剧情|概要|简介|概述|Synopsis)\s*[:：]\s*', '', '\n'.join(lines[1:])).strip()
                if not synopsis or not re.search(r'[\u3400-\u9fff]', synopsis):
                    # Some providers return a plot without a labeled first line.
                    whole = mapped[n]
                    if len(lines)==1 and re.search(r'[\u3400-\u9fff]', whole):
                        title=w['title'];synopsis=whole
                    else:
                        continue
                output[w['work_id']] = {'title_zh': title, 'synopsis_zh': synopsis,
                    'translation_provider': 'Google Translate (machine translation)',
                    'translation_kind': 'machine',
                    'source_sha256': hashlib.sha256((w.get('synopsis') or '').encode()).hexdigest()}
            return output, None
        except Exception as e:
            return {}, f'{type(e).__name__}: {e}'[:180]

    errors = []
    print('Translation pending', len(pending), 'in', len(batches), 'bounded batches', flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        for n, (result, error) in enumerate(pool.map(one, batches), 1):
            out.update(result)
            if error:
                errors.append(error)
            if n % 10 == 0 or n == len(batches):
                target.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf8')
                print('Chinese synopses', len(out), '/', len(rows), 'batches', n, '/', len(batches), 'errors', len(errors), flush=True)
    (ROOT/'provenance/catalog_translation_report.json').write_text(json.dumps({'total': len(rows), 'translated': len(out), 'rate_limited': STOP_TRANSLATE.is_set(), 'errors': errors, 'policy': 'Machine translations are labeled. Existing reviewed translations override. Original catalog and frozen study are unchanged.'}, ensure_ascii=False, indent=2), encoding='utf8')


def artwork(rows):
    from PIL import Image
    dest = ROOT/'web/posters'
    cache = CACHE/'tvmaze'; cache.mkdir(parents=True, exist_ok=True)
    path = ROOT/'web/display_metadata.json'
    meta = json.loads(path.read_text(encoding='utf8'))
    pending = [w for w in rows if not (dest/(w['work_id']+'.jpg')).exists()]
    errors = {}

    def one(w):
        wid, imdb = w['work_id'], w.get('imdb_id', '')
        if not re.fullmatch(r'tt\d+', imdb):
            return wid, {}, 'No stable IMDb ID'
        try:
            if w['form'] == '剧集':
                p = cache/(imdb+'.json')
                if p.exists():
                    data = json.loads(p.read_text(encoding='utf8'))
                else:
                    data = json.loads(get('https://api.tvmaze.com/lookup/shows?imdb='+imdb, STOP_ART))
                    p.write_text(json.dumps(data, ensure_ascii=False), encoding='utf8')
                if data.get('externals', {}).get('imdb') != imdb:
                    raise ValueError('IMDb ID mismatch')
                year = str(data.get('premiered') or '')[:4]
                if year.isdigit() and w.get('year') and abs(int(year)-int(w['year'])) > 2:
                    raise ValueError('Year mismatch; requires review')
                url = (data.get('image') or {}).get('medium')
                provider, source = 'TVmaze', data.get('url')
            else:
                data = json.loads(get('https://v3-cinemeta.strem.io/meta/movie/'+imdb+'.json', STOP_ART)).get('meta') or {}
                if data.get('id') != imdb:
                    raise ValueError('IMDb ID mismatch')
                years = [int(x) for x in re.findall(r'\d{4}', str(data.get('year') or ''))]
                if years and w.get('year') and min(abs(x-int(w['year'])) for x in years) > 2:
                    raise ValueError('Year mismatch; requires review')
                url = data.get('poster')
                provider, source = 'Cinemeta / MetaHub', 'https://www.imdb.com/title/'+imdb+'/'
            if not url or not url.startswith('https://'):
                raise ValueError('No source poster available')
            image = Image.open(io.BytesIO(get(url, STOP_ART))); image.load()
            if image.width < 60 or image.height < 90 or image.height < image.width*1.1:
                raise ValueError('Not a usable portrait poster')
            image = image.convert('RGB'); image.thumbnail((240, 360))
            image.save(dest/(wid+'.jpg'), quality=77, optimize=True)
            return wid, {'poster_provider': provider, 'poster_source': source,
                'poster_original_url': url, 'poster_url': url, 'poster_cached': True,
                'poster_match': {'imdb_id': imdb, 'catalog_title': w['title'], 'source_title': data.get('name'), 'source_year': data.get('premiered') or data.get('year')}}, None
        except Exception as e:
            return wid, {}, f'{type(e).__name__}: {e}'[:180]

    print('Poster pending', len(pending), flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        for n, (wid, fields, error) in enumerate(pool.map(one, pending), 1):
            if fields:
                meta.setdefault(wid, {}).update(fields)
            if error:
                errors[wid] = error
            if n % 40 == 0 or n == len(pending):
                path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding='utf8')
                print('Posters', len(list(dest.glob('*.jpg'))), '/', len(rows), 'processed', n, '/', len(pending), flush=True)
    (ROOT/'provenance/poster_enrichment_v2.json').write_text(json.dumps({'total': len(rows), 'cached': len(list(dest.glob('*.jpg'))), 'rate_limited': STOP_ART.is_set(), 'failures': errors, 'policy': 'Match exact IMDb identifier and source year; actual decoded portrait art only.'}, ensure_ascii=False, indent=2), encoding='utf8')


def main():
    p = argparse.ArgumentParser(); p.add_argument('mode', choices=['translations', 'posters']); a = p.parse_args()
    rows = json.loads((ROOT/'backend/data/works.json').read_text(encoding='utf8'))
    (translations if a.mode == 'translations' else artwork)(rows)


if __name__ == '__main__':
    main()
