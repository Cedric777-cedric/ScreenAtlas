"""Refresh display-only assets without changing participant tokens, order or recommendations."""
from pathlib import Path
import json,shutil,base64,argparse
ROOT=Path(__file__).resolve().parent
def main():
 parser=argparse.ArgumentParser();parser.add_argument('--no-sync',action='store_true',help='Generate portable Worker only; leave retained hosted checkout unchanged');args=parser.parse_args()
 site=ROOT/'hosted-study';data=json.loads((ROOT/'study/frozen_study_private.json').read_text(encoding='utf8'));private=json.loads((ROOT/'study/private_invites.json').read_text(encoding='utf8'))
 # The hosted study only needs its fixed 77 works, never the 4,000-work catalog.
 l10n=(ROOT/'web/l10n.js').read_text(encoding='utf8')
 localized=json.loads(l10n.removeprefix('window.SCREEN_L10N=').removesuffix(';'))
 wanted=set(json.loads((ROOT/'web/zh_titles.json').read_text(encoding='utf8')))
 localized['works']={k:v for k,v in localized['works'].items() if k in wanted}
 for wid,m in localized['works'].items():
  poster=ROOT/'web/posters'/(wid+'.jpg')
  m['poster_url']='data:image/jpeg;base64,'+base64.b64encode(poster.read_bytes()).decode() if poster.exists() else ''
 synopses={w['synopsis'] for w in json.loads((ROOT/'backend/data/works.json').read_text(encoding='utf8')) if w['work_id'] in wanted}
 localized['synopses']={k:v for k,v in localized['synopses'].items() if k in synopses}
 l10n='window.SCREEN_L10N='+json.dumps(localized,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')+';'
 html=(ROOT/'web/study.html').read_text(encoding='utf8')
 for marker,name in [('STYLE','style.css'),('SCRIPT','study.js'),('L10N','l10n.js'),('I18N','i18n.js'),('CARDS','cards.js')]:
  html=html.replace('/*'+marker+'*/',l10n if marker=='L10N' else (ROOT/'web'/name).read_text(encoding='utf8'))
 admin_l10n=dict(localized,works={},synopses={},titles={})
 localizer='<script>window.SCREEN_L10N='+json.dumps(admin_l10n,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')+';</script><script>'+(ROOT/'web/i18n.js').read_text(encoding='utf8')+'</script>'
 code=(site/'worker-template.mjs').read_text(encoding='utf8')
 for marker,value in [('DATA',data),('HTML',html),('ADMIN',private['admin_key']),('LOCALIZER',localizer)]:code=code.replace('/*'+marker+'*/',json.dumps(value,ensure_ascii=False,separators=(',',':')))
 for p in [site/'worker/index.js',site/'dist/server/index.js']:p.write_text(code,encoding='utf8')
 # The retained deployment checkout has its own Git metadata. Copy only authored runtime files.
 deployed=ROOT.parent/'study-site'
 if deployed.exists() and not args.no_sync:
  for rel in ['worker-template.mjs','worker/index.js','dist/server/index.js']:shutil.copy2(site/rel,deployed/rel)
 print('Refreshed bilingual pages; frozen study data and invitation tokens unchanged.')
if __name__=='__main__':main()
