"""Audit the user-supplied V1 human export against its frozen allocations."""
from pathlib import Path
import collections, csv, hashlib, html, itertools, json, statistics

ROOT=Path(__file__).resolve().parent


def main():
    source=ROOT/'provenance/feedback_v1_20261127/blind-study_v1_20people.csv'
    rows=list(csv.DictReader(source.open(encoding='utf-8-sig',newline='')))
    frozen=json.loads((ROOT/'study/frozen_study_private.json').read_text(encoding='utf8'))
    people={p['id']:p for p in frozen['participants'].values() if not p.get('qa')}
    seen=set(); grouped=collections.defaultdict(list)
    for r in rows:
        pid, n, lane=r['participant'],r['list'],r['lane']
        key=(pid,n,lane)
        assert key not in seen;seen.add(key)
        p=people[pid]
        actual=[w['work_id'] for w in p['rounds'][n][lane]]
        assert r['display_ids'].split('|')==actual, key
        assert len(actual)==int(r['display_count'])==5
        assert p['mapping'][n]==r['strategy'], key
        discovered=[s for s in r['discovered_ids'].split('|') if s]
        assert len(discovered)==len(set(discovered))==int(r['discovery_count'])
        assert set(discovered)<=set(actual)
        assert all(1<=int(r[k])<=5 for k in ['relevance','diversity'])
        grouped[(r['strategy'],lane)].append(r)
    participants=sorted({r['participant'] for r in rows})
    assert len(participants)==20 and len(rows)==120
    assert all(sum(r['participant']==pid for r in rows)==6 for pid in participants)
    groups=[]
    for (strategy,lane),rs in sorted(grouped.items()):
        groups.append({'strategy':strategy,'lane':lane,'n':len(rs),'relevance':statistics.mean(int(x['relevance']) for x in rs),'diversity':statistics.mean(int(x['diversity']) for x in rs),'discovered':sum(int(x['discovery_count']) for x in rs),'displayed':sum(int(x['display_count']) for x in rs)})
    overlaps=[]
    for pid in participants:
        for lane in ['same','cross']:
            rs=sorted([r for r in rows if r['participant']==pid and r['lane']==lane],key=lambda r:r['list'])
            for a,b in itertools.combinations(rs,2):
                x,y=set(a['display_ids'].split('|')),set(b['display_ids'].split('|'))
                overlaps.append({'participant':pid,'seed':a['seed'],'lane':lane,'a':a['strategy'],'b':b['strategy'],'intersection':len(x&y),'same_set':x==y,'same_order':a['display_ids']==b['display_ids']})
    report={'version':'V1-human-study-20261127','source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'participants':20,'rows':120,'frozen_allocation_matches':120,'groups':groups,'pair_comparisons':len(overlaps),'mean_pair_overlap_fraction':statistics.mean(x['intersection']/5 for x in overlaps),'identical_set_pairs':sum(x['same_set'] for x in overlaps),'identical_order_pairs':sum(x['same_order'] for x in overlaps),'pairs':overlaps,'limitations':['20人便利样本，每个起点仅5人，不能推断普遍效果。','同一人的6条评分相关，不能当成120个独立受试者。','作品与方案存在重叠，可能造成重复阅读和顺序效应。','这些结果仅属于V1，不能用于宣称V2人工评分提高。']}
    out=ROOT/'provenance/feedback_v1_20261127/verified_analysis.json';out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    labels={'baseline':'V1 基础相似','vector':'V1 文本向量','diverse':'V1 多样性重排'}
    table=''.join('<tr>'+''.join(f'<td>{html.escape(str(v))}</td>' for v in [labels[g['strategy']],'同类' if g['lane']=='same' else '跨类',g['n'],f"{g['relevance']:.2f}",f"{g['diversity']:.2f}",f"{g['discovered']}/{g['displayed']} ({g['discovered']/g['displayed']:.1%})"] )+'</tr>' for g in groups)
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Screen Atlas · 20人测试结果</title><style>body{background:#0d141c;color:#eff3ef;font:16px/1.8 system-ui,"Microsoft YaHei";max-width:1050px;margin:40px auto;padding:20px}h1,h2{color:#b5e2bf}.cards{display:flex;gap:20px;flex-wrap:wrap}.card{background:#15212c;border:1px solid #395546;padding:20px;border-radius:12px;flex:1;min-width:150px}.card strong{display:block;font-size:32px;color:#b5e2bf}table{border-collapse:collapse;width:100%;font-size:14px}td,th{border:1px solid #395546;padding:10px;text-align:left}.scroll{overflow:auto}.notice{background:#3d3021;padding:20px;border-radius:10px}a{color:#b5e2bf}</style><a href="/">← 返回影视探索</a><h1>20人的真实反馈，帮我们看清问题。</h1><p>这是2026年11月27日收集的V1结果。所有120条展示记录均与冻结排期逐条一致；没有使用模拟回答补人数。</p><div class="cards"><div class="card"><strong>20 / 20</strong>完成参与者</div><div class="card"><strong>120</strong>分栏评价（非120人）</div><div class="card"><strong>4 × 5</strong>4个起点，每个5人</div></div><h2>评分与发现意愿</h2><p>相关性、多样性满分均为5；发现意愿指“此前不了解，读完介绍愿意尝试”的勾选比例。每种方案每栏20份评价，共100次作品展示。</p><div class="scroll"><table><tr><th>方案</th><th>栏目</th><th>评价数</th><th>相关性均分</th><th>多样性均分</th><th>发现意愿</th></tr>'''+table+'''</table></div><h2>为什么同学觉得重复？</h2><p>在同一参与者、同一栏的三个方案之间，共有120对列表可比较。平均共享作品占比为 OVERLAP；其中 IDENTICAL 对的5部作品完全相同（忽略顺序）。这说明重复反馈确有依据，不能归因于作品库只有4000部。</p><h2>本次改进</h2><p>正式Demo新增V2内容线索排序与探索重排、换一批、已看过滤、恐怖题材过滤、最低评分，以及新增/保留数量提示。中文资料与海报覆盖也继续完善。V1对照方案和本轮结果单独保留。</p><p class="notice"><strong>证据边界：</strong>V2尚未开展新的人工盲测。本页不能证明V2评分提高，也不能证明用户长期欣赏范围已经拓宽。20人为便利样本，同一参与者的多条评分并非独立观测。</p><h2>复测建议</h2><p>用新的研究版本、新邀请和单独数据库比较V1与V2；固定候选、平衡显示顺序，并记录重复阅读效应。不要为使算法看起来不同而强行删除共同作品，也不要把本轮V1分数换标签当作V2结果。</p></html>'''
    page=page.replace('OVERLAP',f"{report['mean_pair_overlap_fraction']:.1%}").replace('IDENTICAL',str(report['identical_set_pairs']))
    (ROOT/'web/study-results.html').write_text(page,encoding='utf8')
    print(json.dumps({k:v for k,v in report.items() if k not in ['pairs','limitations']},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
