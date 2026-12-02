"""Audit the integrated corpus and current frozen study; no research writes."""
import sys,json,hashlib,collections
from pathlib import Path
ROOT=Path(__file__).resolve().parent;sys.path.insert(0,str(ROOT/'backend'))
from recsys import RecommendationService
def main():
 svc=RecommendationService(auto_build=False);works=svc.fs.works;assert len(works)==4000
 assert len({w.work_id for w in works})==4000
 assert svc.get_work('jw_ts11188')['category']=='真人剧集'
 assert svc.search('绝命毒师',limit=1)[0]['work_id']=='jw_ts4'
 study=json.loads((ROOT/'study/frozen_study_private.json').read_text(encoding='utf8'))
 target=study.get('target',20)
 assert target==20
 private=json.loads((ROOT/'study/private_invites.json').read_text(encoding='utf8'))
 assert len(private['tokens'])==target
 counts=collections.Counter();checked=0;changed=[]
 for p in study['participants'].values():
  if p.get('qa'):continue
  counts[p['seed']['work_id']]+=1
  for n in ['1','2','3']:
   strategy=p['mapping'][n];fresh=svc.recommend(p['seed']['work_id'],strategy=strategy,exploration=.5,k=5)
   for lane in ['same','cross']:
    items=p['rounds'][n][lane];assert len(items)==5
    assert [w['work_id'] for w in items]==[w['work_id'] for w in fresh['lanes'][lane]['items']]
    for w,r in zip(items,fresh['lanes'][lane]['items']):
     assert w['reason']==r['reason'];assert r['evidence'];assert (w['category']==p['seed']['category'])==(lane=='same');checked+=1
 assert len(counts)==4 and all(n==5 for n in counts.values())
 assert checked==target*30
 positions={str(n):dict(collections.Counter(p['mapping'][str(n)] for p in study['participants'].values() if not p.get('qa'))) for n in [1,2,3]}
 assert all(set(c)=={'baseline','vector','diverse'} and max(c.values())-min(c.values())<=1 for c in positions.values())
 plan=json.loads((ROOT/'study/study_plan.json').read_text(encoding='utf8'))
 original={token:p for token,p in study['participants'].items() if p.get('qa') or int(p['id'][1:])<=12}
 digest=lambda value:hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
 assert digest(original)==plan['original_frozen_participants_sha256']
 assert digest({pid:token for pid,token in private['tokens'].items() if int(pid[1:])<=12})==plan['original_tokens_sha256']
 for seed in counts:
  a=svc.recommend(seed,exploration=0,k=5);b=svc.recommend(seed,exploration=1,k=5)
  changed.append([r['work_id'] for r in a['lanes']['cross']['items']] != [r['work_id'] for r in b['lanes']['cross']['items']])
 assert any(changed)
 human_path=ROOT/'provenance/feedback_v1_20261127/verified_analysis.json'
 human=json.loads(human_path.read_text(encoding='utf8')) if human_path.exists() else None
 if human:
  source=ROOT/'provenance/feedback_v1_20261127/blind-study_v1_20people.csv'
  assert hashlib.sha256(source.read_bytes()).hexdigest()==human['source_sha256']
 report={'status':'PASS','works':4000,'distribution':dict(collections.Counter(w.presentation+w.form for w in works)),
   'study_participants':target,'study_seed_counts':dict(counts),'position_counts':positions,'original_12_preserved':True,'credential_scope':'Sanitized course replay fixtures; see course_archive_provenance.json','frozen_items_verified':checked,'seed_exploration_changes':f'{sum(changed)}/4',
   'data_sha256':hashlib.sha256((ROOT/'backend/data/works.json').read_bytes()).hexdigest(),
   'study_completed_real_participants':human['participants'] if human else None,'human_evidence':'User-supplied V1 CSV, 120 rows matched against frozen assignments' if human else None,'live_database_checked':False,'access':'Live DB not queried by this offline verification script',
   'browser_visual_QA':'Exploration controls previously verified in a real browser; full site and physical phone acceptance remain pending.',
   'limits':['Source metadata and machine translations retain documented limitations.','Offline relevance/discovery_proxy are model-derived, not human scores.','V1 has 20 supplied completed invitations; V2 has not had a new human study.']}
 (ROOT/'project_verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(report,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
