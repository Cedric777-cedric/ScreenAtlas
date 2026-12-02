"""实验报告生成：零依赖 SVG 图表 + 自包含 HTML + 盲评表 + 典型案例。

不依赖 matplotlib / plotly，所有图表用原生 SVG 字符串生成，
可直接截图放进 PPT，也可离线打开。
"""
from __future__ import annotations

import html
import json
from typing import Any

PALETTE = ["#3b6fd9", "#7a5cd6", "#12a58c", "#d9822b", "#c0507a"]
METRIC_GROUPS = [
    ("relevance_mean", "相关性（平均内容相关度，越高越好）", "#3b6fd9"),
    ("ild", "多样性（列表内多样性 ILD，越高越好）", "#7a5cd6"),
    ("discovery_proxy", "发现意愿（离线代理，越高越好）", "#12a58c"),
    ("elapsed_ms", "效率（单次推荐耗时 ms，越低越好）", "#d9822b"),
]


def esc(x: Any) -> str:
    return html.escape(str(x), quote=True)


def svg_bar_chart(title: str, rows: list[dict[str, Any]], key: str,
                  color: str = "#3b6fd9", width: int = 720, height: int = 250) -> str:
    labels = [esc(r.get("strategy_label") or r.get("strategy", "")) for r in rows]
    values = [float(r.get(key, 0.0)) for r in rows]
    n = max(1, len(values))
    vmax = max(values + [1e-9])
    top = vmax * 1.25 if vmax > 0 else 1.0
    left, right, top_pad, bottom = 62, 20, 34, 52
    plot_w = width - left - right
    plot_h = height - top_pad - bottom
    slot = plot_w / n
    bw = min(74, slot * 0.55)
    parts = [
        f'<svg viewBox="0 0 {width} {height}" width="100%" '
        f'style="max-width:{width}px" role="img" aria-label="{esc(title)}">',
        f'<text x="12" y="20" font-size="13" font-weight="600" fill="#1d2433">{esc(title)}</text>',
    ]
    for g in range(5):
        y = top_pad + plot_h * g / 4
        val = top * (1 - g / 4)
        parts.append(f'<line x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}" '
                     f'stroke="#e6e9f0" stroke-width="1"/>')
        parts.append(f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end" '
                     f'font-size="10" fill="#7c8496">{val:.2f}</text>')
    for i, (label, v) in enumerate(zip(labels, values)):
        x = left + slot * i + (slot - bw) / 2
        h = (v / top) * plot_h if top else 0
        y = top_pad + plot_h - h
        parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{max(1, h):.1f}" '
                     f'rx="4" fill="{color}" opacity="0.88"/>')
        parts.append(f'<text x="{x + bw / 2:.1f}" y="{y - 6:.1f}" text-anchor="middle" '
                     f'font-size="11" font-weight="600" fill="#1d2433">{v:.3f}</text>')
        parts.append(f'<text x="{x + bw / 2:.1f}" y="{height - 28}" text-anchor="middle" '
                     f'font-size="11" fill="#4a5364">{label}</text>')
    parts.append(f'<line x1="{left}" y1="{top_pad + plot_h}" x2="{width - right}" '
                 f'y2="{top_pad + plot_h}" stroke="#b9c0cd" stroke-width="1"/>')
    parts.append("</svg>")
    return "".join(parts)


CSS = """
:root{--bg:#f6f7fa;--card:#fff;--ink:#1d2433;--muted:#6b7488;--line:#e4e8f0;--accent:#3b6fd9}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.7 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}
.wrap{max-width:1080px;margin:0 auto;padding:36px 24px 80px}
h1{font-size:26px;margin:0 0 6px}h2{font-size:19px;margin:34px 0 14px;padding-left:11px;border-left:4px solid var(--accent)}
h3{font-size:15px;margin:20px 0 10px}
.sub{color:var(--muted);margin:0 0 22px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:20px 22px;margin:14px 0;box-shadow:0 1px 3px rgba(20,30,60,.04)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{padding:9px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{background:#f0f3f9;font-weight:600;color:#3a4457;white-space:nowrap}
tr:hover td{background:#fafbfe}
.badge{display:inline-block;padding:2px 9px;border-radius:20px;background:#eaf0ff;color:#2b57b8;font-size:12px;margin-right:6px}
.kpi{font-size:22px;font-weight:700;color:var(--accent)}
.kpi-label{font-size:12px;color:var(--muted)}
.note{background:#fff8e9;border:1px solid #f2dfae;border-radius:8px;padding:12px 15px;color:#6a5320;font-size:13px}
.charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:12px}
.chart{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px}
.case{border-left:3px solid var(--accent);padding:2px 0 2px 14px;margin:12px 0}
.case .q{font-weight:600}
.reason{color:#4a5364;font-size:13px}
.tag{display:inline-block;background:#eef2fa;border-radius:5px;padding:1px 7px;margin:2px 4px 2px 0;font-size:12px;color:#40527a}
ul{margin:6px 0 6px 20px;padding:0}li{margin:3px 0}
.footer{color:var(--muted);font-size:12px;margin-top:40px;text-align:center}
code{background:#eef1f7;padding:1px 5px;border-radius:4px;font-size:12px}
"""


def _table(rows: list[dict[str, Any]], columns: list[tuple[str, str]]) -> str:
    out = ["<table><thead><tr>" + "".join(f"<th>{esc(label)}</th>" for _, label in columns)
           + "</tr></thead><tbody>"]
    for r in rows:
        out.append("<tr>" + "".join(
            f"<td>{esc(r.get(k, ''))}</td>" for k, _ in columns) + "</tr>")
    out.append("</tbody></table>")
    return "".join(out)


def render_report(data: dict[str, Any]) -> str:
    meta = data["meta"]
    summary = data["summary"]
    by_lane = data["by_lane"]
    labels = {r["strategy"]: r.get("strategy_label", r["strategy"]) for r in summary}
    for r in summary:
        r["strategy_label"] = labels.get(r["strategy"], r["strategy"])
    for r in by_lane:
        r["strategy_label"] = labels.get(r["strategy"], r["strategy"])

    charts = []
    for key, title, color in METRIC_GROUPS:
        charts.append(f'<div class="chart">{svg_bar_chart(title, summary, key, color)}</div>')

    def fmt_rows(rows):
        cols = [("strategy_label", "方案"), ("n_samples", "样本数"),
                ("relevance_mean", "相关性"), ("relevance_top3", "Top3 相关度"),
                ("evidence_coverage", "理由可追溯"), ("ild", "多样性 ILD"),
                ("genre_coverage", "类型覆盖"), ("concept_coverage", "主题覆盖"),
                ("category_coverage", "类别覆盖"), ("series_repeat_rate", "同系列扎堆"),
                ("discovery_proxy", "发现意愿代理"), ("elapsed_ms", "耗时 ms")]
        out = []
        for r in rows:
            d = dict(r)
            for k in ("relevance_mean", "relevance_top3", "evidence_coverage", "ild",
                      "series_repeat_rate", "discovery_proxy"):
                d[k] = f'{float(d.get(k, 0)):.3f}'
            d["elapsed_ms"] = f'{float(d.get("elapsed_ms", 0)):.1f}'
            out.append(d)
        return _table(out, cols)

    lane_rows = [{"strategy_label": f'{r["strategy_label"]} · {r["lane"]}', **r}
                 for r in by_lane]
    lane_cols = [("strategy_label", "方案 · 栏"), ("n_samples", "样本数"),
                 ("relevance_mean", "相关性"), ("ild", "多样性"),
                 ("category_coverage", "类别覆盖"), ("discovery_proxy", "发现意愿代理"),
                 ("elapsed_ms", "耗时 ms")]
    lane_fmt = []
    for r in lane_rows:
        d = dict(r)
        for k in ("relevance_mean", "ild", "discovery_proxy"):
            d[k] = f'{float(d.get(k, 0)):.3f}'
        d["elapsed_ms"] = f'{float(d.get("elapsed_ms", 0)):.1f}'
        lane_fmt.append(d)

    defs = "".join(f"<tr><td><code>{esc(k)}</code></td><td>{esc(v)}</td></tr>"
                   for k, v in data["metric_definitions"].items())

    cases_html = []
    for c in data["cases"]:
        blocks = []
        for s, lanes in c["strategies"].items():
            items = lanes["cross"]["items"] if "cross" in lanes else []
            lis = "".join(
                f'<li><b>{esc(i["title"])}</b> <span class="tag">{esc(i["category"])}</span> '
                f'<span class="reason">{esc(i["reason"])}</span></li>'
                for i in items[:3])
            blocks.append(f'<div class="case"><div class="q">{esc(labels.get(s, s))} · 跨类栏</div>'
                          f'<ul>{lis}</ul></div>')
        cases_html.append(
            f'<div class="card"><h3>《{esc(c["title"])}》'
            f'<span class="badge">{esc(c["category"])}</span></h3>'
            f'<div class="sub">作品 ID: <code>{esc(c["work_id"])}</code></div>'
            + "".join(blocks) + "</div>")

    conclusions = "".join(f"<li>{esc(x)}</li>" for x in data["conclusions"])
    params = "".join(f"<tr><td><code>{esc(k)}</code></td><td>{esc(v)}</td></tr>"
                     for k, v in meta["parameters"].items())

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(meta['title'])}</title><style>{CSS}</style></head><body><div class="wrap">
<h1>{esc(meta['title'])}</h1>
<p class="sub">生成时间 {esc(meta['generated_at'])} ｜ 数据指纹 <code>{esc(meta['data_fingerprint'])}</code>
 ｜ 实验种子 {esc(meta['parameters'].get('seed'))} ｜ 测试作品 {esc(meta['n_test_works'])} 部</p>

<div class="grid">
  <div class="card"><div class="kpi">{esc(meta['n_test_works'])}</div><div class="kpi-label">测试作品数（按类别分层抽样）</div></div>
  <div class="card"><div class="kpi">{esc(meta['n_works'])}</div><div class="kpi-label">全库作品数</div></div>
  <div class="card"><div class="kpi">{esc(len(summary))}</div><div class="kpi-label">对比方案数</div></div>
  <div class="card"><div class="kpi">{esc(meta['backend'])}</div><div class="kpi-label">文本向量后端</div></div>
</div>

<h2>一、主要结论</h2>
<div class="card"><ul>{conclusions}</ul>
<div class="note">说明：相关性、多样性、发现意愿的最终判断以小规模用户评测为准；
本报告中的数值为可复现的离线代理指标，盲评表见 <code>outputs/blind_evaluation.html</code>。</div></div>

<h2>二、三方案指标对比</h2>
<div class="charts">{''.join(charts)}</div>
<div class="card">{fmt_rows(summary)}</div>

<h2>三、分栏明细（同类 / 跨类）</h2>
<div class="card">{_table(lane_fmt, lane_cols)}</div>

<h2>四、典型案例</h2>
{''.join(cases_html)}

<h2>五、指标定义</h2>
<div class="card"><table><thead><tr><th>字段</th><th>定义</th></tr></thead><tbody>{defs}</tbody></table></div>

<h2>六、实验参数（可复现）</h2>
<div class="card"><table><thead><tr><th>参数</th><th>取值</th></tr></thead><tbody>{params}</tbody></table>
<p class="sub">完整配置与数据指纹见 <code>outputs/experiment_manifest.json</code>；
固定随机种子 + 固定数据指纹 + 固定配置即可复现全部结果。</p></div>

<div class="footer">B 同学 · 推荐算法与实验 ｜ 面向兴趣拓展的影视作品发现与推荐系统</div>
</div></body></html>"""


BLIND_CSS = CSS + """
.trial{border:1px solid var(--line);border-radius:12px;background:#fff;padding:18px 20px;margin:14px 0}
.list{border:1px solid var(--line);border-radius:9px;padding:12px 14px;margin:10px 0;background:#fafbfe}
.list h4{margin:0 0 6px;font-size:14px}
.rating{display:flex;gap:14px;flex-wrap:wrap;align-items:center;margin-top:8px;font-size:13px}
.rating label{display:flex;gap:5px;align-items:center}
input[type=number]{width:58px;padding:3px 6px;border:1px solid var(--line);border-radius:5px}
button{background:var(--accent);color:#fff;border:0;border-radius:8px;padding:10px 20px;font-size:14px;cursor:pointer}
.hint{color:var(--muted);font-size:12px}
"""


def render_blind_evaluation(trials: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    """盲评表：隐藏算法名称、随机排列列表顺序，供参与者在不知道方案的情况下打分。"""
    blocks = []
    for t in trials:
        lists = []
        for L in t["lists"]:
            items = "".join(
                f'<li>{esc(i["title"])} <span class="tag">{esc(i["category"])}</span></li>'
                for i in L["items"])
            lists.append(f'''<div class="list" data-code="{esc(L['code'])}">
<h4>{esc(L['display'])}</h4><ol>{items}</ol>
<div class="rating">
  <label>相关性 <input type="number" min="1" max="5" value="3" class="r" data-m="relevance"></label>
  <label>多样性 <input type="number" min="1" max="5" value="3" class="r" data-m="diversity"></label>
  <label>发现意愿 <input type="number" min="1" max="5" value="3" class="r" data-m="discovery"></label>
  <label><input type="checkbox" class="tried" style="width:auto"> 有此前不了解、但愿意尝试的作品</label>
</div></div>''')
        blocks.append(f'''<div class="trial" data-trial="{esc(t['trial_id'])}" data-work="{esc(t['work_id'])}">
<h3>第 {esc(t['index'])} 组 · 当前作品《{esc(t['title'])}》<span class="badge">{esc(t['category'])}</span></h3>
<p class="hint">请分别给下面三个推荐列表打分（1=很低，5=很高）。列表顺序已随机，算法名称已隐藏。</p>
{''.join(lists)}</div>''')
    return f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>盲评表 · 推荐方案对比</title><style>{BLIND_CSS}</style></head><body><div class="wrap">
<h1>推荐方案盲评表</h1>
<p class="sub">共 {len(trials)} 组 · 每组 3 个列表 · 参与者不知道算法名称，列表顺序已随机排列。
请如实评分；参与人数与局限需在实验报告中说明。</p>
<div class="note">评分保存：点击页面底部「导出评分」会下载一个 JSON 文件，把它交给 B 同学汇总即可。
也可以直接用 <code>outputs/blind_evaluation.csv</code> 纸质版。</div>
{''.join(blocks)}
<div class="card"><button onclick="exportScores()">导出评分 JSON</button>
<span class="hint" style="margin-left:12px">数据仅保存在本机浏览器，不会上传到任何服务器。</span></div>
<script>
function exportScores(){{
  const out = {{"meta": {json.dumps(meta, ensure_ascii=False)}, "records": []}};
  document.querySelectorAll('.trial').forEach(tr => {{
    const tid = tr.dataset.trial;
    tr.querySelectorAll('.list').forEach(li => {{
      const rec = {{"trial_id": tid, "work_id": tr.dataset.work,
                   "list_code": li.dataset.code, "list_display": li.querySelector('h4').textContent}};
      li.querySelectorAll('input.r').forEach(inp => rec[inp.dataset.m] = Number(inp.value));
      rec["novel_try"] = li.querySelector('input.tried').checked;
      out.records.push(rec);
    }});
  }});
  const blob = new Blob([JSON.stringify(out, null, 2)], {{type:'application/json'}});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'blind_scores.json'; a.click();
}}
</script>
<div class="footer">B 同学 · 实验分析 ｜ 面向兴趣拓展的影视作品发现与推荐系统</div>
</div></body></html>"""
