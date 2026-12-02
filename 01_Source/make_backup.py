from pathlib import Path
import sys,json,shutil,base64
ROOT=Path(__file__).resolve().parent;sys.path.insert(0,str(ROOT/'backend'))
from recsys import RecommendationService
from discovery import Discovery
svc=RecommendationService(auto_build=False);ids=['jw_tm92641','jw_ts4','jw_tm134967','jw_ts3371'];recs={};works={i:svc.get_work(i) for i in ids}
for i in ids:
 for strategy in ['baseline','vector','diverse']:
  for ex in [0,.5,1]:
   r=svc.recommend(i,strategy=strategy,exploration=ex,k=5);recs[f'{i}|{strategy}|{ex:g}']=r
   for lane in r['lanes'].values():
    for item in lane['items']:works[item['work_id']]=item['work']
discovery=Discovery(svc,ROOT)
for i in ids:
 for ex in [0,.5,1]:
  excluded=set();combined=None
  for batch in range(4):
   r=discovery.recommend(i,ex,k=10,exclude=excluded)
   if combined is None:combined=r
   else:
    for lane in ['same','cross']:combined['lanes'][lane]['items']+=r['lanes'][lane]['items']
   for lane in r['lanes'].values():
    for item in lane['items']:works[item['work_id']]=item['work'];excluded.add(item['work_id'])
  recs[f'{i}|discovery|{ex:g}']=combined
works['jw_tm92641']['genres']=[g for g in works['jw_tm92641']['genres'] if g!='音乐']
data=json.dumps({'recs':recs,'works':works},ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
shim='''const CACHE=DATA;window.fetch=async function(url,opt={}){const u=new URL(url,location.href),q=u.searchParams;let d;
if(u.pathname==='/api/health')d={n_works:Object.keys(CACHE.works).length};
else if(u.pathname==='/api/search'){let term=q.get('q').toLowerCase();d={results:Object.values(CACHE.works).filter(w=>[w.title,...(w.aliases||[]),window.SCREEN_L10N?.works?.[w.work_id]?.title_zh||''].some(t=>t.toLowerCase().includes(term))).slice(0,12)}}
else if(u.pathname==='/api/works'){let list=Object.values(CACHE.works).filter(w=>(!q.get('form')||w.form===q.get('form'))&&(!q.get('presentation')||w.presentation===q.get('presentation')));let offset=Number(q.get('offset')||0);d={total:list.length,items:list.slice(offset,offset+24)}}
else if(u.pathname.startsWith('/api/works/'))d=CACHE.works[decodeURIComponent(u.pathname.split('/').pop())];
else if(u.pathname==='/api/recommend'){let ex=Number(q.get('exploration')),nearest=ex<.25?0:ex>.75?1:.5;d=CACHE.recs[q.get('id')+'|'+q.get('strategy')+'|'+nearest];if(d){d=JSON.parse(JSON.stringify(d));d.exploration=nearest;const excluded=new Set((q.get('exclude')||'').split(','));for(const lane of Object.values(d.lanes)){lane.items=lane.items.filter(x=>!excluded.has(x.work_id)&&(!(q.get('avoid_horror')==='1')||!x.work.genres.includes('恐怖'))&&(!Number(q.get('min_rating'))||(x.work.ratings||[]).some(r=>r.source==='IMDb'&&r.score>=Number(q.get('min_rating'))))).slice(0,5).map((x,i)=>({...x,rank:i+1}));lane.count=lane.items.length}d.meta.backend='precomputed offline backup';d.notices=['离线备份使用预计算顺序；候选用尽后请重置记录或启动完整Demo。']}if(!d)d={lanes:{same:{items:[]},cross:{items:[]}},notices:['离线备份只预计算四个起点，请选择上方快捷作品；完整4000部请启动Demo服务。'],meta:{backend:'backup',elapsed_ms:0}}}
else if(u.pathname==='/api/feedback'){try{let a=JSON.parse(localStorage.getItem('offline-feedback')||'[]');a.push(JSON.parse(opt.body));localStorage.setItem('offline-feedback',JSON.stringify(a))}catch{}d={saved:true}}
return new Response(JSON.stringify(d?{ok:true,data:d}:{ok:false,error:'备份不包含此资源'}),{status:d?200:404,headers:{'Content-Type':'application/json'}})};'''.replace('DATA',data)
html=(ROOT/'web/index.html').read_text(encoding='utf8').replace('<link rel="stylesheet" href="/style.css">','<style>'+(ROOT/'web/style.css').read_text(encoding='utf8')+'</style>')
for name in ['l10n','i18n','cards']:
 code=(ROOT/f'web/{name}.js').read_text(encoding='utf8')
 if name=='l10n':
  localized=json.loads(code.removeprefix('window.SCREEN_L10N=').removesuffix(';'));localized['works']={wid:m for wid,m in localized['works'].items() if wid in works}
  for wid,m in localized['works'].items():
   poster=ROOT/'web/posters'/(wid+'.jpg');m['poster_url']='data:image/jpeg;base64,'+base64.b64encode(poster.read_bytes()).decode() if poster.exists() else ''
  code='window.SCREEN_L10N='+json.dumps(localized,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')+';'
 html=html.replace(f'<script src="/{name}.js"></script>','<script>'+code+'</script>')
html=html.replace('<main>','<main><div class="notice">离线备份模式：仅四个起点作品，三档探索；候选数据已冻结。计时来自预计算，反馈仅存当前浏览器。完整功能请运行启动Demo.cmd。</div>')
html=html.replace('step="0.05"','step="0.5"').replace('href="/report"','href="experiment_report.html"').replace('href="/study-results.html"','href="web/study-results.html"')
js=(ROOT/'web/app.js').read_text(encoding='utf8').replace('离线推荐 · 无在线模型调用','离线备份候选 · 四个可推荐起点').replace('本次服务内计算时间','预计算记录')
html=html.replace('<script src="/app.js"></script>','<script>'+shim+'</script><script>'+js+'</script>')
(ROOT/'offline_demo.html').write_text(html,encoding='utf8');shutil.copy2(ROOT/'backend/outputs/experiment_report.html',ROOT/'experiment_report.html')
print('Standalone backup generated with',len(works),'candidate works,',len(recs),'frozen recommendation lists.')
