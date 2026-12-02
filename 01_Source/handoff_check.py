"""Portable, read-only HTTP and asset checks for the team handoff.

Python standard library only. Starts a temporary loopback server unless a base
URL is supplied. Does not submit feedback or contact the online study service.
"""
from pathlib import Path
import argparse, base64, hashlib, json, os, socket, subprocess, sys, tempfile, time
import urllib.error, urllib.parse, urllib.request

ROOT = Path(__file__).resolve().parent

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default='')
    parser.add_argument('--output', type=Path, default=ROOT/'handoff_check_result.json')
    args = parser.parse_args()
    checks = []
    def check(name, action):
        try:
            detail = action()
            checks.append({'name': name, 'status': 'PASS', 'detail': detail})
        except Exception as error:
            checks.append({'name': name, 'status': 'FAIL', 'detail': str(error)})
    def require(condition, message='Unexpected result'):
        if not condition:
            raise AssertionError(message)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    process = None
    base = args.base_url.rstrip('/')
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    with tempfile.TemporaryDirectory(prefix='screen-atlas-handoff-') as temp:
        log = open(Path(temp)/'server.log', 'w', encoding='utf8')
        try:
            if not base:
                with socket.socket() as sock:
                    sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
                base = f'http://127.0.0.1:{port}'
                process = subprocess.Popen([sys.executable, str(ROOT/'server.py'), '--no-browser', '--port', str(port)],
                    cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, env=env,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            def read(path, expected=200):
                try:
                    response = opener.open(base+path, timeout=15)
                except urllib.error.HTTPError as error:
                    response = error
                body = response.read()
                require(response.code == expected, f'{path}: HTTP {response.code}, expected {expected}')
                return body
            ready = False
            for _ in range(100):
                try:
                    health = json.loads(read('/api/health'))['data']; ready = True; break
                except Exception:
                    if process and process.poll() is not None: break
                    time.sleep(.1)
            require(ready, 'Local service did not start. Read the terminal error or choose another port.')
            def api(path):
                value = json.loads(read(path)); require(value.get('ok') is True); return value['data']
            check('catalog health: 4000 works', lambda: require(health['n_works'] == 4000))
            for path in ['/', '/app.js', '/style.css', '/cards.js', '/i18n.js', '/l10n.js', '/report']:
                check('HTTP asset '+path, lambda path=path: require(len(read(path)) > 0))
            for query, expected in [('盗梦空间','jw_tm92641'), ('Inception','jw_tm92641'), ('绝命毒师','jw_ts4'), ('驯龙高手2','jw_tm134967'), ('降世神通','jw_ts3371')]:
                def search(query=query, expected=expected):
                    result = api('/api/search?'+urllib.parse.urlencode({'q':query, 'limit':12}))['results']
                    require(result and result[0]['work_id'] == expected, 'Expected exact work first')
                check('title search '+query, search)
            for form, presentation, count in [('电影','真人',1841),('电影','动画',225),('剧集','真人',1535),('剧集','动画',399)]:
                def category(form=form, presentation=presentation, count=count):
                    result = api('/api/works?'+urllib.parse.urlencode({'form':form,'presentation':presentation,'limit':24}))
                    require(result['total'] == count)
                    require(all(work['category'] == presentation+form for work in result['items']))
                check('category '+presentation+form, category)
            for seed in ['jw_tm92641','jw_ts4','jw_tm134967','jw_ts3371']:
                work = api('/api/works/'+seed)
                for strategy in ['baseline','vector','diverse']:
                    for exploration in [0,.5,1]:
                        def recommendations(seed=seed, strategy=strategy, exploration=exploration, work=work):
                            result = api('/api/recommend?'+urllib.parse.urlencode({'id':seed,'strategy':strategy,'exploration':exploration,'k':5}))
                            all_ids = []
                            for lane in ['same','cross']:
                                items = result['lanes'][lane]['items']; require(len(items) == 5)
                                for item in items:
                                    all_ids.append(item['work_id'])
                                    require((item['work']['category'] == work['category']) == (lane == 'same'))
                                    require(bool(item['reason']) and bool(item['evidence']))
                            require(len(set(all_ids)) == 10 and seed not in all_ids)
                        check(f'recommend {seed}/{strategy}/{exploration}', recommendations)
            check('unknown work returns 404', lambda: read('/api/works/nonexistent_handoff_work', 404))
            check('missing recommendation seed returns 400', lambda: read('/api/recommend', 400))
            # Never retain response bytes in the report.
            for row in checks:
                if isinstance(row['detail'], bytes): row['detail'] = None
            localization = json.loads((ROOT/'web/l10n.js').read_text(encoding='utf8').removeprefix('window.SCREEN_L10N=').removesuffix(';'))
            titles = json.loads((ROOT/'web/zh_titles.json').read_text(encoding='utf8'))
            def priority():
                require(len(titles) == 77)
                for wid in titles:
                    uri = localization['works'][wid]['poster_url']
                    require(uri=='/posters/'+wid+'.jpg', 'Main website must use local lazy poster URLs')
                    require(read(uri)==(ROOT/'web/posters'/(wid+'.jpg')).read_bytes(), 'HTTP poster differs from local cache')
                    require(bool(localization['works'][wid]['title_zh']))
                return '77 cached JPEGs served byte-for-byte; Chinese titles present'
            check('all priority posters and titles', priority)
            def catalog():
                files = list((ROOT/'web/posters').glob('*.jpg')); require(len(files) >= 3900)
                for p in files:
                    raw = p.read_bytes(); require(raw.startswith(b'\xff\xd8') and raw.endswith(b'\xff\xd9'), p.name)
                    require(bool(localization['works'][p.stem]['poster_url']), p.name)
                for wid in ['jw_tm92641','jw_tm434625','jw_ts22318','jw_ts38812']:
                    require(read('/posters/'+wid+'.jpg') == (ROOT/'web/posters'/(wid+'.jpg')).read_bytes())
                return f'{len(files)} JPEG files indexed; four actual HTTP images match disk'
            check('catalog posters', catalog)
            def static_cards():
                source = read('/cards.js').decode('utf8') + read('/style.css').decode('utf8')
                require('poster-overlay' not in source and 'data-poster-toggle' not in source)
            check('no duplicate poster-hover overlay', static_cards)
            def frozen():
                run = subprocess.run([sys.executable, str(ROOT/'verify_project.py')], cwd=ROOT, env=env, capture_output=True, text=True, encoding='utf8')
                require(run.returncode == 0, run.stderr or run.stdout[-1500:])
                result = json.loads((ROOT/'project_verification.json').read_text(encoding='utf8'))
                require(result['frozen_items_verified'] == result['study_participants']*30)
                return str(result['frozen_items_verified'])+' frozen recommendations match current service; no live DB queried'
            check('frozen study consistency', frozen)
        except Exception as error:
            checks.append({'name':'test setup','status':'FAIL','detail':str(error)})
        finally:
            if process:
                process.terminate()
                try: process.wait(timeout=5)
                except subprocess.TimeoutExpired: process.kill(); process.wait()
            log.close()
    report = {'status':'PASS' if checks and all(row['status']=='PASS' for row in checks) else 'FAIL',
              'checked_at_local':time.strftime('%Y-%m-%d %H:%M:%S %z'), 'python':sys.version.split()[0],
              'checks':checks,'passed':sum(row['status']=='PASS' for row in checks),'total':len(checks),
              'formal_production_submissions_created':0,'local_feedback_posts_created':0,
              'scope':'Real local HTTP plus on-disk assets; no actual browser rendering, phone UI, online QA, or real human evaluation.'}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(f"{report['status']}: {report['passed']}/{report['total']}")
    print('Report:',args.output)
    for row in checks:
        if row['status']=='FAIL':print(row['name'],row['detail'])
    return 0 if report['status']=='PASS' else 1

if __name__ == '__main__':sys.exit(main())
