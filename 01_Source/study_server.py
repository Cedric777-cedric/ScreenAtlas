"""Standalone blind-study HTTP service: local SQLite, no ChatGPT dependency.

Forward this loopback service through a domestic HTTPS tunnel, or deploy it on
an ordinary server with durable storage. Only the explicit public routes below
are served; the source tree, invitations and database are never static files.
"""
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
import argparse, base64, csv, gzip, hmac, io, json, math, sqlite3, threading, uuid
from datetime import datetime, timezone
from contextlib import contextmanager

ROOT=Path(__file__).resolve().parent
VERSION='standalone-study-20261127-20-v2'

class StudyApplication:
    def __init__(self, db_path):
        self.db_path=Path(db_path); self.db_path.parent.mkdir(parents=True,exist_ok=True)
        self.data=json.loads((ROOT/'study/frozen_study_private.json').read_text(encoding='utf8'))
        self.private=json.loads((ROOT/'study/private_invites.json').read_text(encoding='utf8'))
        with self.db() as con:
            con.execute('CREATE TABLE IF NOT EXISTS submissions (participant TEXT PRIMARY KEY, receipt TEXT NOT NULL UNIQUE, payload TEXT NOT NULL, created_at TEXT NOT NULL)')
        raw=(ROOT/'web/l10n.js').read_text(encoding='utf8')
        localized=json.loads(raw.removeprefix('window.SCREEN_L10N=').removesuffix(';'))
        wanted=set(json.loads((ROOT/'web/zh_titles.json').read_text(encoding='utf8')))
        localized['works']={k:{'title_zh':v.get('title_zh',''),'poster_url':'/posters/'+k+'.jpg','poster_source':v.get('poster_source','')} for k,v in localized['works'].items() if k in wanted}
        raw_works=json.loads((ROOT/'backend/data/works.json').read_text(encoding='utf8'))
        synopses={w['synopsis'] for w in raw_works if w['work_id'] in wanted}
        localized['synopses']={k:v for k,v in localized['synopses'].items() if k in synopses}
        localized['version']=VERSION
        l10n='window.SCREEN_L10N='+json.dumps(localized,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')+';'
        # Lazy-load individual posters rather than downloading all 77 on entry.
        page=(ROOT/'web/study.html').read_text(encoding='utf8')
        for marker,name in [('STYLE','style.css'),('SCRIPT','study.js'),('L10N','l10n.js'),('I18N','i18n.js'),('CARDS','cards.js')]:
            page=page.replace('/*'+marker+'*/',l10n if marker=='L10N' else (ROOT/'web'/name).read_text(encoding='utf8'))
        self.html=page.encode('utf8')
        self.posters={f'/posters/{wid}.jpg':ROOT/'web/posters'/(wid+'.jpg') for wid in wanted}
        localized.update(works={},synopses={},titles={})
        admin_localizer='<script>window.SCREEN_L10N='+json.dumps(localized,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')+';</script><script>'+(ROOT/'web/i18n.js').read_text(encoding='utf8')+'</script>'
        self.admin=('''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>盲测管理</title><body style="font:18px/1.8 system-ui;max-width:850px;margin:40px auto;padding:20px"><header><h1>盲测记录管理</h1></header>'''+admin_localizer+r'''<p>独立服务 · 结果保存在本机SQLite，不会自动同步到旧站点。</p><p>管理员导出码仅供组内保存，勿发给参与者。</p><input id="key" type="password" placeholder="输入管理员导出码" autocomplete="off"><button id="load">查看完成进度</button><button id="csv">下载CSV</button><pre id="out" style="white-space:pre-wrap"></pre><script>async function go(csv){try{let r=await fetch('/api/admin/export'+(csv?'?format=csv':''),{headers:{Authorization:'Bearer '+document.querySelector('#key').value}});if(!r.ok)throw Error('导出码错误或服务异常');if(csv){let a=document.createElement('a');let u=URL.createObjectURL(await r.blob());a.href=u;a.download='blind-study.csv';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);return}let j=await r.json();document.querySelector('#out').textContent='已完成 '+j.completed+' / '+j.target+' 人\n'+j.participants.map(p=>p.participant+' '+p.created_at).join('\n')}catch(e){document.querySelector('#out').textContent=e.message}}document.querySelector('#load').onclick=()=>go(false);document.querySelector('#csv').onclick=()=>go(true);</script></body></html>''').encode('utf8')
    @contextmanager
    def db(self):
        connection=sqlite3.connect(self.db_path,timeout=10)
        try:
            with connection:yield connection
        finally:connection.close()
    @staticmethod
    def validate(body, participant):
        if not isinstance(body,dict) or body.get('familiar') not in ['seen','topic','unfamiliar']:raise ValueError('请选择熟悉程度')
        answers=body.get('answers')
        expected={f'{n}-{lane}' for n in range(1,4) for lane in ['same','cross']}
        if not isinstance(answers,dict) or set(answers)!=expected:raise ValueError('需要完成三组、两栏共六份评价')
        clean={}
        for n in range(1,4):
            for lane in ['same','cross']:
                a=answers[f'{n}-{lane}'];ids={w['work_id'] for w in participant['rounds'][str(n)][lane]}
                if not isinstance(a,dict) or any(type(a.get(k)) is not int or not 1<=a[k]<=5 for k in ['relevance','diversity']):raise ValueError('评分必须为1–5的整数')
                discovered=a.get('discovered')
                if not isinstance(discovered,list) or any(not isinstance(x,str) for x in discovered) or len(set(discovered))!=len(discovered) or not set(discovered)<=ids:raise ValueError('发现作品选择不合法')
                if not isinstance(a.get('comment'),str) or len(a['comment'])>500:raise ValueError('备注过长')
                clean[f'{n}-{lane}']={k:a[k] for k in ['relevance','diversity','discovered','comment']}
        duration=body.get('duration_ms')
        if isinstance(duration,bool) or not isinstance(duration,(int,float)) or not math.isfinite(duration) or not 0<=duration<=7*86400000:raise ValueError('用时不合法')
        return {'familiar':body['familiar'],'answers':clean,'duration_ms':duration,'language':body.get('language') if body.get('language') in ['zh','en'] else 'unknown','translation_version':VERSION}
    def public_study(self, token):
        p=self.data['participants'].get(token)
        if not p:return None
        with self.db() as con:old=None if p.get('qa') else con.execute('SELECT receipt FROM submissions WHERE participant=?',(p['id'],)).fetchone()
        return {'participant':p['id'],'seed':p['seed'],'rounds':p['rounds'],'completed':bool(old),'dry_run':bool(p.get('qa'))}
    def submit(self, token, body):
        p=self.data['participants'].get(token)
        if not p:raise PermissionError('无效邀请')
        body=self.validate(body,p)
        if p.get('qa'):return {'receipt':'QA-ONLY','dry_run':True}
        receipt=str(uuid.uuid4());created=datetime.now(timezone.utc).isoformat()
        with self.db() as con:
            con.execute('INSERT INTO submissions VALUES(?,?,?,?) ON CONFLICT(participant) DO NOTHING',(p['id'],receipt,json.dumps(body,ensure_ascii=False),created))
            stored=con.execute('SELECT receipt FROM submissions WHERE participant=?',(p['id'],)).fetchone()
        return {'receipt':stored[0],'dry_run':False}
    def exported(self, as_csv=False):
        with self.db() as con:
            con.row_factory=sqlite3.Row;rows=[dict(r) for r in con.execute('SELECT * FROM submissions ORDER BY participant')]
        if not as_csv:return {'completed':len(rows),'target':self.data.get('target',len(self.private['tokens'])),'participants':[dict(r,payload=json.loads(r['payload'])) for r in rows]}
        columns=['participant','seed','list','strategy','lane','display_count','display_ids','relevance','diversity','discovery_count','discovered_ids','familiar','comment','duration_ms','submitted_at','language','translation_version']
        output=io.StringIO(newline='');writer=csv.writer(output,quoting=csv.QUOTE_ALL)
        writer.writerow(columns)
        participants={p['id']:p for p in self.data['participants'].values() if not p.get('qa')}
        for row in rows:
            p=participants[row['participant']];body=json.loads(row['payload'])
            for n in range(1,4):
                for lane in ['same','cross']:
                    a=body['answers'][f'{n}-{lane}'];ids=[w['work_id'] for w in p['rounds'][str(n)][lane]]
                    cells=[p['id'],p['seed']['work_id'],n,p['mapping'][str(n)],lane,len(ids),'|'.join(ids),a['relevance'],a['diversity'],len(a['discovered']),'|'.join(a['discovered']),body['familiar'],a['comment'],body['duration_ms'],row['created_at'],body['language'],body['translation_version']]
                    writer.writerow(["'"+str(x) if str(x).lstrip().startswith(('=','+','-','@')) else x for x in cells])
        return ('\ufeff'+output.getvalue()).encode('utf8')

def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,fmt,*args):pass  # Never log invitation query strings or admin credentials.
        def send(self,status,body,content_type='application/json; charset=utf-8',cache=False):
            raw=body if isinstance(body,bytes) else json.dumps(body,ensure_ascii=False,separators=(',',':')).encode('utf8')
            compress='gzip' in self.headers.get('Accept-Encoding','') and len(raw)>1000 and not content_type.startswith('image/')
            if compress:raw=gzip.compress(raw,compresslevel=5)
            self.send_response(status);self.send_header('Content-Type',content_type);self.send_header('Content-Length',str(len(raw)))
            self.send_header('Cache-Control','public, max-age=86400' if cache else 'no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer');self.send_header('Vary','Accept-Encoding')
            if compress:self.send_header('Content-Encoding','gzip')
            if content_type.startswith('text/html'):self.send_header('Content-Security-Policy',"default-src 'self'; img-src 'self' data:; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            if content_type.startswith('text/csv'):self.send_header('Content-Disposition','attachment; filename="blind-study.csv"')
            self.end_headers();self.wfile.write(raw)
        def do_GET(self):
            try:
                u=urlsplit(self.path);path=u.path
                if path in ['/','/blind']:return self.send(200,app.html,'text/html; charset=utf-8')
                if path=='/admin':return self.send(200,app.admin,'text/html; charset=utf-8')
                if path=='/api/health':return self.send(200,{'ok':True,'mode':'standalone-study','version':VERSION})
                if path=='/api/study':
                    result=app.public_study(self.headers.get('X-Study-Token',''))
                    return self.send(200,result) if result else self.send(403,{'error':'邀请链接不存在或已失效'})
                if path=='/api/admin/export':
                    supplied=self.headers.get('Authorization','');expected='Bearer '+app.private['admin_key']
                    if not hmac.compare_digest(supplied,expected):return self.send(403,{'error':'需要管理员导出码'})
                    as_csv=u.query=='format=csv'
                    return self.send(200,app.exported(as_csv),'text/csv; charset=utf-8' if as_csv else 'application/json; charset=utf-8')
                if path in app.posters:return self.send(200,app.posters[path].read_bytes(),'image/jpeg',cache=True)
                return self.send(404,{'error':'不存在的页面'})
            except Exception:return self.send(503,{'error':'服务暂时不可用，请稍后重试，勿关闭页面'})
        def do_POST(self):
            if urlsplit(self.path).path!='/api/study/submit':return self.send(404,{'error':'不存在的接口'})
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=20000:return self.send(413,{'error':'提交内容过大'})
                body=json.loads(self.rfile.read(length).decode('utf8'))
                return self.send(200,app.submit(self.headers.get('X-Study-Token',''),body))
            except PermissionError as error:return self.send(403,{'error':str(error)})
            except (ValueError,TypeError,UnicodeError):return self.send(400,{'error':'请检查评分、发现选择、备注及参与说明'})
            except Exception:return self.send(503,{'error':'服务暂时不可用，请稍后重试，勿关闭页面'})
    return Handler

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--host',default='127.0.0.1');parser.add_argument('--port',type=int,default=8787);parser.add_argument('--db',type=Path,default=ROOT/'study/local_submissions.sqlite3');args=parser.parse_args()
    app=StudyApplication(args.db);server=ThreadingHTTPServer((args.host,args.port),make_handler(app))
    print(f'Standalone study: http://{args.host}:{server.server_port}',flush=True)
    print('Results database:',args.db.resolve(),flush=True)
    print('Use QA invitation first; this server does not sync to the old hosted study.',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
if __name__=='__main__':main()
