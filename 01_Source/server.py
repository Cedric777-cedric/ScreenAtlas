"""C web frontend integrated with B's real recommendation service. Stdlib only."""
import os,sys,json,argparse,mimetypes,webbrowser
from pathlib import Path
from http.server import ThreadingHTTPServer
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'backend'))
from recsys import RecommendationService
from recsys.server import make_handler
from discovery import Discovery

def main():
    p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=8766);p.add_argument('--no-browser',action='store_true');a=p.parse_args()
    svc=RecommendationService(auto_build=False)
    discovery=Discovery(svc,ROOT)
    base=make_handler(svc,svc.cfg,ROOT/'backend/outputs')
    display=json.loads((ROOT/'web/display_metadata.json').read_text(encoding='utf8')) if (ROOT/'web/display_metadata.json').exists() else {}
    chinese={k:v.get('title_zh','') for k,v in display.items()}
    if (ROOT/'web/catalog_zh.json').exists():
        for wid,fields in json.loads((ROOT/'web/catalog_zh.json').read_text(encoding='utf8')).items():
            if not chinese.get(wid):chinese[wid]=fields.get('title_zh','')
    if (ROOT/'web/zh_titles.json').exists():chinese.update(json.loads((ROOT/'web/zh_titles.json').read_text(encoding='utf8')))
    if (ROOT/'web/l10n.js').exists():
        localized=json.loads((ROOT/'web/l10n.js').read_text(encoding='utf8').removeprefix('window.SCREEN_L10N=').removesuffix(';'))
        chinese.update({wid:m['title_zh'] for wid,m in localized['works'].items() if m.get('title_zh')})
    class Handler(base):
        def _ok(self,obj):
            def fix(value):
                if isinstance(value,list):return [fix(v) for v in value]
                if isinstance(value,dict):
                    out={k:fix(v) for k,v in value.items()}
                    if out.get('work_id')=='jw_tm92641' and 'genres' in out:out['genres']=[g for g in out['genres'] if g!='音乐']
                    return out
                return value
            return super()._ok(fix(obj))
        def _api_get(self,path,q):
            if path=='/api/health':return self._ok(dict(svc.health(),product_version=discovery.version))
            if path=='/api/recommend' and q.get('strategy')=='discovery':
                return self._ok(discovery.recommend(q.get('id',''),exploration=float(q.get('exploration','.5')),k=int(q.get('k','5')),exclude=q.get('exclude','').split(','),avoid_horror=q.get('avoid_horror')=='1',min_rating=float(q.get('min_rating','0'))))
            if path=='/api/search' and q.get('q','').strip():
                term=q['q'].strip().casefold();limit=max(1,min(50,int(q.get('limit',20))))
                ids=sorted((wid for wid,name in chinese.items() if term in name.casefold()),key=lambda wid:(chinese[wid].casefold()!=term,chinese[wid]))
                hits=[]
                for wid in ids:
                    w=svc.get_work(wid)
                    if q.get('form') and w['form']!=q['form']:continue
                    if q.get('presentation') and w['presentation']!=q['presentation']:continue
                    hits.append(dict(w,match_score=100,matched_field='title_zh'))
                hits+=svc.search(q['q'],limit=limit,form=q.get('form',''),presentation=q.get('presentation',''))
                unique={}
                for w in hits:unique.setdefault(w['work_id'],w)
                return self._ok({'query':q['q'],'results':list(unique.values())[:limit]})
            return super()._api_get(path,q)
        def _static(self,path):
            if path=='/report': return super()._static(path)
            f=(ROOT/'web'/('index.html' if path in ['/', '/demo'] else path.lstrip('/'))).resolve()
            if not f.is_relative_to(ROOT/'web') or not f.is_file():return self._err(404,'页面不存在')
            self._send(200,f.read_bytes(),content_type=(mimetypes.guess_type(f.name)[0] or 'application/octet-stream')+'; charset=utf-8')
    server=ThreadingHTTPServer(('127.0.0.1',a.port),Handler)
    url=f'http://127.0.0.1:{a.port}'
    print('Screen Atlas ready: '+url,flush=True)
    if not a.no_browser:webbrowser.open(url)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
if __name__=='__main__':main()
