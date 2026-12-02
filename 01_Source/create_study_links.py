"""Rebase existing personal invitations onto an actual standalone HTTPS origin.

No participant IDs, tokens or frozen orders are regenerated. Output is private
team material; only one participant's link should be sent to that person.
"""
from pathlib import Path
from urllib.parse import urlsplit, urlencode
import argparse, html, json

ROOT=Path(__file__).resolve().parent
def generate(base, folder=None, allow_local=False):
    u=urlsplit(base.strip())
    if not u.hostname or u.username or u.password or u.query or u.fragment or u.path not in ['','/']:raise ValueError('请输入完整站点根地址，不带路径、t参数或账号密码')
    local=u.hostname in ['127.0.0.1','localhost']
    if u.scheme!='https' and not(allow_local and local and u.scheme=='http'):raise ValueError('正式公网地址必须使用HTTPS；本地演练请加--allow-local')
    base=u.scheme+'://'+u.netloc
    private=json.loads((ROOT/'study/private_invites.json').read_text(encoding='utf8'))
    frozen=json.loads((ROOT/'study/frozen_study_private.json').read_text(encoding='utf8'))
    titles=json.loads((ROOT/'web/zh_titles.json').read_text(encoding='utf8'))
    folder=Path(folder) if folder else ROOT/'study';folder.mkdir(parents=True,exist_ok=True)
    rows=[]
    for pid,token in private['tokens'].items():
        p=frozen['participants'][token];rows.append({'participant':pid,'seed':titles.get(p['seed']['work_id'],p['seed']['title']),'url':base+'/?'+urlencode({'t':token})})
    assert len(rows)==frozen.get('target',len(private['tokens']))
    count=len(rows)
    qa=base+'/?'+urlencode({'t':private['qa_token']})
    cards=''.join('<tr><td>'+html.escape(r['participant'])+'</td><td>'+html.escape(r['seed'])+'</td><td><textarea readonly rows="2" style="width:100%">'+html.escape(r['url'])+'</textarea></td></tr>' for r in rows)
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>独立服务邀请清单（仅组内）</title><body style="font:17px/1.8 system-ui;max-width:1100px;margin:40px auto;padding:20px"><h1>独立服务 · STUDY_COUNT人邀请清单</h1><p>先用国内手机流量验证QA链接。每人只发送一条链接，不发送本清单。免费随机公网地址变更后要重新生成链接；参与者编号和已提交结果保留。</p><p><a href="'''+html.escape(qa,quote=True)+'''">QA演练（不计入正式人数）</a> · <a href="'''+html.escape(base+'/admin',quote=True)+'''">管理员入口</a></p><table style="width:100%"><tr><th>编号</th><th>起点</th><th>只复制此人的完整链接</th></tr>'''+cards+'</table></body></html>'
    page=page.replace('STUDY_COUNT',str(count))
    (folder/f'独立服务_{count}人邀请链接_仅组内.html').write_text(page,encoding='utf8')
    (folder/'独立服务_invitations_private.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf8')
    (folder/'独立服务_管理与QA_勿转发.txt').write_text('仅组内保存，勿发给参与者。\n公网根地址：'+base+'\n管理员入口：'+base+'/admin\n管理员导出码：'+private['admin_key']+'\nQA链接：'+qa+'\n数据库为主办电脑上的study/local_submissions.sqlite3，与旧chatgpt.site数据库不自动同步。\n',encoding='utf8')
    return rows
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--base-url');p.add_argument('--allow-local',action='store_true');args=p.parse_args()
    base=args.base_url or input('请输入实际HTTPS公网根地址（不要填写示例地址）：').strip()
    try:rows=generate(base,allow_local=args.allow_local)
    except ValueError as e:raise SystemExit(str(e))
    print(f'已生成{len(rows)}条专属链接及QA管理文件，保存在study目录。未生成新编号或新令牌。')
if __name__=='__main__':main()
