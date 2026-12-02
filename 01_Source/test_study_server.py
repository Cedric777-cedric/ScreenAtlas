"""Standalone study regression tests. All answers use disposable temp SQLite."""
import concurrent.futures, csv, io, json, tempfile, threading, unittest, urllib.request, urllib.error, subprocess, sys, os
from pathlib import Path
from http.server import ThreadingHTTPServer
from study_server import StudyApplication, make_handler
from create_study_links import generate

class TestStandaloneStudy(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.db=Path(self.temp.name)/'test.sqlite3';self.app=StudyApplication(self.db)
        self.server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.app));self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.base=f'http://127.0.0.1:{self.server.server_port}';self.op=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.qa=self.app.private['qa_token'];self.token=self.app.private['tokens']['P01']
        self.body={'familiar':'topic','answers':{f'{n}-{lane}':{'relevance':3,'diversity':3,'discovered':[],'comment':''} for n in range(1,4) for lane in ['same','cross']},'duration_ms':600000,'language':'zh'}
    def tearDown(self):self.server.shutdown();self.server.server_close();self.thread.join();self.temp.cleanup()
    def call(self,path,token='',body=None,admin=False):
        headers={'X-Study-Token':token}
        if admin:headers['Authorization']='Bearer '+self.app.private['admin_key']
        request=urllib.request.Request(self.base+path,headers=headers,data=json.dumps(body).encode() if body is not None else None)
        try:r=self.op.open(request,timeout=10)
        except urllib.error.HTTPError as e:r=e
        return r.status,r.read()
    def test_invalid_token(self):self.assertEqual(self.call('/api/study','invalid')[0],403)
    def test_public_data_has_no_algorithm_mapping(self):
        status,raw=self.call('/api/study',self.token);self.assertEqual(status,200)
        for value in [b'baseline',b'vector',b'diverse',self.app.private['admin_key'].encode()]:self.assertNotIn(value,raw)
    def test_qa_never_persists(self):
        status,raw=self.call('/api/study/submit',self.qa,self.body);self.assertEqual(status,200);self.assertTrue(json.loads(raw)['dry_run']);self.assertEqual(self.app.exported()['completed'],0)
    def test_incomplete_ratings_rejected(self):
        self.body['answers']={};self.assertEqual(self.call('/api/study/submit',self.token,self.body)[0],400)
    def test_out_of_range_rating(self):
        self.body['answers']['1-same']['relevance']=6;self.assertEqual(self.call('/api/study/submit',self.token,self.body)[0],400)
    def test_boolean_rating_rejected(self):
        self.body['answers']['1-same']['relevance']=True;self.assertEqual(self.call('/api/study/submit',self.token,self.body)[0],400)
    def test_unknown_discovery_rejected(self):
        self.body['answers']['1-same']['discovered']=['invented'];self.assertEqual(self.call('/api/study/submit',self.token,self.body)[0],400)
    def test_overlong_comment_rejected(self):
        self.body['answers']['1-same']['comment']='a'*501;self.assertEqual(self.call('/api/study/submit',self.token,self.body)[0],400)
    def test_idempotency_and_restart(self):
        first=json.loads(self.call('/api/study/submit',self.token,self.body)[1]);second=json.loads(self.call('/api/study/submit',self.token,self.body)[1]);self.assertEqual(first['receipt'],second['receipt'])
        fresh=StudyApplication(self.db);self.assertEqual(fresh.exported()['completed'],1);self.assertTrue(fresh.public_study(self.token)['completed'])
    def test_concurrent_duplicate(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(lambda _:self.app.submit(self.token,self.body),range(4)))
        self.assertEqual(len({r['receipt'] for r in results}),1);self.assertEqual(self.app.exported()['completed'],1)
    def test_admin_protection(self):
        self.assertEqual(self.call('/api/admin/export')[0],403);self.assertEqual(self.call('/api/admin/export',admin=True)[0],200)
    def test_export_six_rows_and_formula_neutralization(self):
        self.body['answers']['1-same']['comment']='=1+1';self.app.submit(self.token,self.body)
        status,raw=self.call('/api/admin/export?format=csv',admin=True);self.assertEqual(status,200)
        rows=list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))));self.assertEqual(len(rows),6);self.assertEqual(rows[0]['comment'],"'=1+1")
    def test_private_files_not_served(self):
        for path in ['/study/private_invites.json','/study/local_submissions.sqlite3','/backend/data/works.json','/../study/private_invites.json']:self.assertEqual(self.call(path)[0],404)
    def test_cached_image_is_public_but_only_known_ids(self):
        self.assertEqual(self.call('/posters/jw_tm92641.jpg')[0],200);self.assertEqual(self.call('/posters/../study/private_invites.json')[0],404)
    def test_lightweight_page_uses_local_lazy_posters(self):
        _,page=self.call('/');self.assertLess(len(page),300000);self.assertNotIn(b'data:image/jpeg;base64',page);self.assertNotIn(b'poster-overlay',page)
    def test_invitation_rebase_preserves_tokens(self):
        rows=generate(self.base,Path(self.temp.name)/'links',allow_local=True);self.assertEqual(len(rows),20);self.assertTrue(rows[0]['url'].endswith(self.token))
    def test_p20_and_target(self):
        status,raw=self.call('/api/study',self.app.private['tokens']['P20']);self.assertEqual(status,200);self.assertEqual(json.loads(raw)['participant'],'P20');self.assertEqual(self.app.exported()['target'],20)
    def test_20_submissions_export_120_rows(self):
        for token in self.app.private['tokens'].values():self.app.submit(token,self.body)
        rows=list(csv.DictReader(io.StringIO(self.app.exported(True).decode('utf-8-sig'))));self.assertEqual(len(rows),120);self.assertEqual(len({r['participant'] for r in rows}),20)
        path=Path(self.temp.name)/'temporary_test_export.csv';path.write_bytes(self.app.exported(True));output=Path(self.temp.name)/'summary.json'
        run=subprocess.run([sys.executable,str(Path(__file__).parent/'analyze_study.py'),str(path),'--output',str(output)],capture_output=True,text=True,encoding='utf8',env=dict(os.environ,PYTHONIOENCODING='utf-8'));self.assertEqual(run.returncode,0,run.stderr);summary=json.loads(output.read_text(encoding='utf8'));self.assertEqual(summary['complete_participants'],20);self.assertEqual(summary['target'],20);self.assertEqual(summary['valid_rows'],120)
    def test_rebase_rejects_unusable_origin(self):
        for value in ['http://example.com','https://example.com/?t=secret','https://user:pass@example.com','https://example.com/admin']:
            with self.assertRaises(ValueError):generate(value,Path(self.temp.name)/'links')

if __name__=='__main__':unittest.main(verbosity=2)
