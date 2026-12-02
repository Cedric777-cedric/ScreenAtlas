"""Analyze the real administrator CSV export; never generate participant answers."""
import csv,json,argparse,collections,statistics
from pathlib import Path
def main():
 p=argparse.ArgumentParser();p.add_argument('csv',type=Path);p.add_argument('--target',type=int,default=None);p.add_argument('--output',type=Path,default=Path('study/summary.json'));a=p.parse_args()
 plan_path=Path(__file__).resolve().parent/'study/study_plan.json';target=a.target or (json.loads(plan_path.read_text(encoding='utf8'))['target'] if plan_path.exists() else 20)
 rows=list(csv.DictReader(a.csv.open(encoding='utf-8-sig',newline='')));groups=collections.defaultdict(list);participants=collections.defaultdict(list);seen=set()
 for r in rows:
  key=(r['participant'],r['list'],r['lane'])
  if key in seen:raise ValueError('Repeated participant/list/lane')
  seen.add(key)
  if r['list'] not in ['1','2','3']:raise ValueError('Invalid list number')
  if r['strategy'] not in ['baseline','vector','diverse'] or r['lane'] not in ['same','cross']:raise ValueError('Invalid scheme/lane')
  n=int(r['display_count']);ids=r['display_ids'].split('|');disc=[s for s in r['discovered_ids'].split('|') if s]
  if len(ids)!=n or len(set(ids))!=n or len(disc)!=int(r['discovery_count']) or not set(disc)<=set(ids):raise ValueError('Invalid displayed/discovered IDs')
  if not all(1<=int(r[x])<=5 for x in ['relevance','diversity']):raise ValueError('Invalid rating')
  groups[(r['strategy'],r['lane'])].append(r);participants[r['participant']].append(r)
 complete=[pid for pid,rs in participants.items() if len(rs)==6]
 summary={'participants':len(participants),'complete_participants':len(complete),'target':target,'expected_rows':target*6,'valid_rows':len(rows),'complete_ids':sorted(complete),'groups':[],'note':'Small convenience sample; no causal claim about long-term viewing breadth. Human discovery rate is distinct from offline discovery_proxy.'}
 for (strategy,lane),rs in sorted(groups.items()):
  summary['groups'].append({'strategy':strategy,'lane':lane,'n_lists':len(rs),'relevance_mean':statistics.mean(int(r['relevance']) for r in rs),'diversity_mean':statistics.mean(int(r['diversity']) for r in rs),'discovery_rate':sum(int(r['discovery_count']) for r in rs)/sum(int(r['display_count']) for r in rs)})
 a.output.parent.mkdir(exist_ok=True,parents=True);a.output.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(summary,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
