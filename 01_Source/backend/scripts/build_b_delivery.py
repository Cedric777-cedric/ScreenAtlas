"""生成 B 同学正式交付包：A 评测所需的四种子 × 三方案 × 两栏展示材料。

读取 A 的《用户评测.xlsx》排期（12 名参与者 × 3 个展示顺序 × 2 栏），
用同一份构建产物、同一种子、同一展示数量生成：
  - 匿名展示清单 / 展示网页（只显示作品内容与推荐理由，不含方案名）
  - 记录员映射表与工作簿辅助列（含方案名、推荐分、耗时，仅 A 可见）
  - 四种子三方案完整推荐结果（work_id / score / reason / evidence / 耗时）
  - 交付说明与可复现 manifest

标准库实现，不修改 A 的任何文件（工作簿只读）。
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import shutil
import statistics
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any

from recsys import __version__
from recsys.config import get, load_config, resolve_path
from recsys.contract import STRATEGY_LABELS
from recsys.service import RecommendationService
from recsys.utils import write_csv, write_json

ROOT = Path(__file__).resolve().parent.parent
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

STRATEGY_BY_LABEL = {
    "基础相似": "baseline",
    "向量推荐": "vector",
    "向量＋多样性": "diverse",
    "向量+多样性": "diverse",
}
LANE_LABEL = {"same": "同类", "cross": "跨类"}


# ---------------------------------------------------------------------------
# 只读解析 A 的 xlsx（标准库，避免引入 openpyxl 依赖）
# ---------------------------------------------------------------------------
def read_xlsx_sheet(path: Path, sheet_index: int = 2) -> list[dict[str, str]]:
    with zipfile.ZipFile(path) as z:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            shared = ["".join(t.text or "" for t in si.iter(M + "t"))
                      for si in root.findall("m:si", NS)]
        sheet = ET.fromstring(z.read(f"xl/worksheets/sheet{sheet_index}.xml"))
        rows: list[dict[str, str]] = []
        for row in sheet.iter(M + "row"):
            cells: dict[str, str] = {}
            for c in row.findall("m:c", NS):
                ref = c.get("r") or ""
                col = "".join(ch for ch in ref if ch.isalpha())
                v = c.find("m:v", NS)
                if c.get("t") == "inlineStr":
                    inline = c.find("m:is", NS)
                    val = "".join(t.text or "" for t in inline.iter(M + "t")) if inline is not None else ""
                elif v is None:
                    val = ""
                elif c.get("t") == "s":
                    val = shared[int(v.text)]
                else:
                    val = v.text or ""
                cells[col] = val
            rows.append(cells)
    return rows


def read_schedule(path: Path) -> tuple[list[dict[str, str]], list[str]]:
    rows = read_xlsx_sheet(path, 2)
    out: list[dict[str, str]] = []
    seeds: list[str] = []
    for r in rows[1:]:
        participant = r.get("A", "").strip()
        seed = r.get("B", "").strip()
        order = r.get("C", "").strip()
        label = r.get("D", "").strip()
        lane_cn = r.get("E", "").strip()
        if not (participant and seed and order and label):
            continue
        strategy = STRATEGY_BY_LABEL.get(label)
        if strategy is None:
            if "多样性" in label:
                strategy = "diverse"
            elif "基础" in label:
                strategy = "baseline"
            else:
                strategy = "vector"
        lane = "same" if "同类" in lane_cn else "cross"
        out.append({"participant": participant, "seed": seed,
                    "order": order, "label": label, "strategy": strategy,
                    "lane": lane, "lane_label": lane_cn})
        if seed not in seeds:
            seeds.append(seed)
    return out, seeds


# ---------------------------------------------------------------------------
# 生成
# ---------------------------------------------------------------------------
def _short(text: str, n: int = 150) -> str:
    text = (text or "").strip()
    return text if len(text) <= n else text[:n].rstrip() + "…"


def _imdb(card: dict[str, Any]) -> str:
    for r in card.get("ratings", []):
        if r.get("source") == "IMDb" and r.get("score") is not None:
            return f"{r['score']:.1f}"
    return "—"


def render_display_html(groups: dict[str, dict[str, dict[str, list[dict]]]],
                        seeds: dict[str, dict[str, Any]], meta: dict[str, Any]) -> str:
    """匿名展示页：按参与者 → 列表 1/2/3 → 同类/跨类，只显示作品与理由。"""
    parts = [
        "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        "<title>推荐结果展示 · 参与者用</title><style>",
        ":root{--ink:#1c2430;--sub:#5c6b7a;--line:#e3e8ef;--bg:#f6f8fb;--card:#fff;--accent:#2f5d8c}",
        "*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);",
        "font:15px/1.65 -apple-system,'Segoe UI','Microsoft YaHei',sans-serif}",
        ".wrap{max-width:1080px;margin:0 auto;padding:32px 22px 60px}",
        "h1{font-size:24px;margin:0 0 6px}.lead{color:var(--sub);margin:0 0 24px}",
        ".note{background:#eef4fb;border-left:4px solid var(--accent);padding:12px 16px;",
        "border-radius:6px;margin-bottom:26px;color:#33465c;font-size:14px}",
        ".person{background:var(--card);border:1px solid var(--line);border-radius:10px;",
        "padding:20px 22px;margin-bottom:26px;box-shadow:0 1px 3px rgba(20,40,70,.04)}",
        ".person h2{font-size:19px;margin:0 0 4px}.seed{color:var(--sub);font-size:14px;margin-bottom:18px}",
        ".list{border-top:1px solid var(--line);padding-top:16px;margin-top:16px}",
        ".list h3{font-size:16px;margin:0 0 12px;color:var(--accent)}",
        ".lane{margin-bottom:14px}.lane h4{font-size:14px;margin:0 0 8px;color:var(--sub)}",
        "table{width:100%;border-collapse:collapse;font-size:13.5px}",
        "th,td{border-bottom:1px solid var(--line);padding:8px 9px;text-align:left;vertical-align:top}",
        "th{background:#f2f6fa;color:#46607c;font-weight:600;white-space:nowrap}",
        "td.rank{width:34px;color:var(--sub)}td.title{width:23%;font-weight:600}",
        "td.cat{width:12%;white-space:nowrap;color:#46607c}td.year{width:56px;color:var(--sub)}",
        "td.score{width:62px;color:var(--sub)}",
        ".empty{color:var(--sub);font-style:italic;padding:8px 0}",
        ".foot{color:var(--sub);font-size:13px;margin-top:30px;text-align:center}",
        "@media print{.person{break-inside:avoid;box-shadow:none}body{background:#fff}}",
        "</style></head><body><div class='wrap'>",
        "<h1>推荐结果展示</h1>",
        "<p class='lead'>请按顺序查看列表 1、2、3，每次分别评价「同类推荐」与「跨类推荐」两栏。</p>",
        f"<div class='note'>本页只显示作品内容与推荐理由，不显示生成方案。"
        f"每栏最多 {meta['k']} 部；来源评分为 IMDb 十分制，来自 A 同学的数据快照，"
        "与推荐算法给出的推荐分无关。请依据统一问题分别打分。</div>",
    ]
    for participant in sorted(groups):
        seed_id = groups[participant]["seed"]
        seed = seeds.get(seed_id, {})
        parts.append(f"<section class='person'><h2>参与者 {html.escape(participant)}</h2>")
        parts.append(f"<div class='seed'>种子作品：{html.escape(seed.get('title', seed_id))}"
                     f"（{html.escape(seed.get('category', ''))}，{seed.get('year', '—')}）"
                     f" · ID {html.escape(seed_id)}</div>")
        for order in ("1", "2", "3"):
            lanes = groups[participant]["lists"].get(order, {})
            if not lanes:
                continue
            parts.append(f"<div class='list'><h3>列表 {order}</h3>")
            for lane in ("same", "cross"):
                items = lanes.get(lane, [])
                parts.append(f"<div class='lane'><h4>{LANE_LABEL[lane]}推荐（{len(items)} 部）</h4>")
                if not items:
                    parts.append("<div class='empty'>该栏暂无符合条件的候选作品。</div>")
                else:
                    parts.append("<table><thead><tr><th>#</th><th>作品</th><th>类别</th>"
                                 "<th>年份</th><th>IMDb</th><th>推荐理由 / 作品简介</th>"
                                 "</tr></thead><tbody>")
                    for it in items:
                        parts.append(
                            "<tr>"
                            f"<td class='rank'>{it['rank']}</td>"
                            f"<td class='title'>{html.escape(it['title'])}</td>"
                            f"<td class='cat'>{html.escape(it['category'])}</td>"
                            f"<td class='year'>{html.escape(str(it['year'] or '—'))}</td>"
                            f"<td class='score'>{html.escape(it['imdb'])}</td>"
                            f"<td><b>理由：</b>{html.escape(it['reason'])}"
                            f"<br><span style='color:#5c6b7a'>简介：{html.escape(it['synopsis'])}</span></td>"
                            "</tr>")
                    parts.append("</tbody></table>")
                parts.append("</div>")
            parts.append("</div>")
        parts.append("</section>")
    parts.append(f"<div class='foot'>B 同学交付 · 数据指纹 {html.escape(meta['data_fingerprint'])}"
                 f" · 生成于 {html.escape(meta['generated_at'])} · 共 {meta['n_participants']} 位参与者</div>")
    parts.append("</div></body></html>")
    return "\n".join(parts)


EXPERIMENT_FILES = {
    "experiment_report.html": "对比实验报告.html",
    "metrics_summary.csv": "指标汇总_方案级.csv",
    "metrics_summary_by_lane.csv": "指标汇总_分栏.csv",
    "metrics_by_work.csv": "指标明细_逐作品.csv",
    "recommendations_all.json": "三种方案推荐结果_全量.json",
    "case_studies.json": "典型案例.json",
    "blind_evaluation.html": "盲评表.html",
    "blind_evaluation.csv": "盲评表.csv",
    "blind_mapping.json": "盲评映射_仅记录员.json",
    "experiment_manifest.json": "实验参数与复现清单.json",
    "feedback_summary.json": "用户兴趣反馈汇总.json",
    "reason_polish_review.csv": "理由润色审阅表.csv",
}


def collect_experiment_outputs(root: Path, cfg: dict[str, Any]) -> list[str]:
    """把 outputs/ 里的正式实验结果收进交付包，使 B 的交付自包含。"""
    src = Path(resolve_path(cfg, get(cfg, "paths.outputs", "outputs")))
    dst = root / "experiment"
    dst.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for name, display in EXPERIMENT_FILES.items():
        p = src / name
        if p.exists():
            shutil.copy2(p, dst / display)
            copied.append(display)
    # 给 C 的固定样例响应
    api = ROOT / "data" / "sample" / "api_samples.json"
    if api.exists():
        apidir = root / "api"
        apidir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(api, apidir / "api_samples.json")
        copied.append("api/api_samples.json")
    return copied


def write_readme(root: Path, manifest: dict[str, Any], copied: list[str],
                 cfg: dict[str, Any]) -> None:
    seeds = manifest["seeds"]
    k = manifest["k"]
    exp = manifest["config_snapshot"]
    lines = [
        "# B 部分交付包｜推荐算法与对比实验",
        "",
        f"生成时间：{manifest['generated_at']} · 代码版本 {manifest['code_version']} · "
        f"数据指纹 `{manifest['data_fingerprint']}`",
        "",
        "## 1. 这一包里有什么",
        "",
        "| 目录 / 文件 | 用途 | 给谁 |",
        "|---|---|---|",
        "| `evaluation/评测展示.html` | 匿名展示页：12 位参与者 × 列表 1/2/3 × 同类/跨类两栏，只显示作品内容与推荐理由 | A（评测现场） |",
        "| `evaluation/展示清单_参与者.csv` | 同上内容的表格版，不含方案名 | A |",
        "| `evaluation/展示清单_记录员.csv` | 加方案名、推荐分、相关度、证据条数、耗时 | A（仅记录员） |",
        "| `evaluation/方案映射_仅记录员.json` | 参与者 → 列表 1/2/3 → 真实方案的对应关系 | A（仅记录员） |",
        "| `evaluation/工作簿辅助列.csv` | 与《用户评测.xlsx》72 行一一对应：F 展示数、K 展示作品 ID、耗时备注 | A（填表用） |",
        "| `evaluation/推荐结果_四种子.json` | 四种子 × 三方案 × 两栏完整结果（work_id / score / reason / evidence / 耗时） | A、C、答辩 |",
        "| `evaluation/三方案对比_四种子.csv` | 逐条对比表，便于挑成功/失败案例 | B、A |",
        "| `evaluation/delivery_manifest.json` | 参数、种子、工作簿哈希、耗时、复现命令 | 答辩 |",
        "| `experiment/` | 真实数据上的对比实验报告、指标、图表、盲评表、典型案例 | B、答辩 |",
        "| `api/api_samples.json` | 固定样例响应，前端不启动服务也能联调 | C |",
        "",
        "## 2. 数据与口径",
        "",
        f"- 数据源：A 同学交付的 `works.json`，{manifest['n_works']} 部作品；"
        "四类为 真人电影 1841 / 真人剧集 1534 / 动画剧集 400 / 动画电影 225。",
        "- 同类 / 跨类由 **作品形态 × 表现形式** 两个维度决定，内容类型 `genres` 独立存储，不混用。",
        "- 简介、题材、关键词均为英文原文；接入层把题材归一到中文受控词表，"
        "并用中英双语概念词典 + 语料共现做语义扩展。",
        "- 缺失字段按统一口径收敛为空值：`languages` 全缺、`regions` 缺 82、"
        "`directors` 缺 1524、`cast` 缺 304、`tmdb_score` 缺 96，程序不会因此报错。",
        "- `series` 原数据未提供，由标题中的续集编号 / 副标题保守派生（227 部），"
        "用于同系列抑制与「系列扎堆」指标；不改动源数据。",
        "",
        "## 3. 三种方案与参数",
        "",
        "| 方案 | 做法 |",
        "|---|---|",
        "| 基础相似 `baseline` | 题材 / 关键词 / 简介关键词 / 主创的离散标签向量 + IDF 加权余弦 |",
        "| 文本向量 `vector` | 字段加权 TF-IDF + 概念词典 + 语料共现一阶语义扩展 |",
        "| 向量＋多样性 `diverse` | 在 `vector` 召回上做 MMR 重排，含同系列抑制、跨类类别配额、探索程度可调 |",
        "",
        f"- 每栏展示 **{k} 部**（与工作簿一致）；探索程度 `{manifest['exploration']}`；"
        f"候选池 `{exp['recall.candidate_pool']}`；随机种子 42。",
        f"- 分词器 `{exp['text.tokenizer']}`（中英混合、轻量词干）；"
        f"向量后端 `{exp['representation.backend']}`（零依赖、可解释、可追溯）。",
        f"- 理由润色 `{exp['reason.polish_provider']}`：默认关闭，基础解释完全离线生成；"
        "每条理由都附 `evidence[]`，可追到具体来源字段。",
        "- 全部参数见 `experiment/实验参数与复现清单.json` 与 `docs/ALGORITHM.md`。",
        "",
        "## 4. A 如何组织评测",
        "",
        "1. 打开 `evaluation/评测展示.html`，按参与者编号找到对应区块，依次展示列表 1、2、3。",
        "2. 每次只看作品内容与推荐理由，按统一问题分别给同类栏、跨类栏打相关性 / 多样性 / 发现意愿分。",
        "3. 从 `evaluation/工作簿辅助列.csv` 把 F 列（展示数）、K 列（展示作品 ID 按序）粘进工作簿；"
        "方案名对照 `方案映射_仅记录员.json`（不要给参与者看）。",
        "4. 耗时说明：程序只测得**一次两栏推荐的总耗时**（见记录员表与 manifest），"
        "**没有分栏耗时**；按交接说明，J 列留空，在备注注明总耗时并做方案级分析。",
        "5. 失败案例请登记在 A 的工作簿「失败案例」页，附种子与问题作品 ID，B 可据此复查。",
        "",
        "## 5. 如何复现",
        "",
        "```bash",
        "python -m recsys validate                 # 数据体检",
        "python -m recsys build                    # 4000 部特征 + 候选集（约 3 分钟）",
        "python -m recsys experiment               # 三方案对比实验（四种子已纳入测试集）",
        "python -m recsys deliver                  # 重新生成本交付包",
        "python -m recsys serve                    # 可选：给 C 的零依赖 HTTP API",
        "```",
        "",
        "## 6. 限制（请在展示时如实说明）",
        "",
        "- 结论只在**本次 4000 部快照、本次参与者与四个种子**范围内成立；"
        "工作簿中参与者人数为 0，主观指标需实际评测后填写。",
        "- 快照来自 JustWatch / IMDb / TMDB 历史数据，有平台与年代偏差；"
        "实时评分与当前上架情况需另行核实。",
        "- 关键词由 A 按词频 × IDF 自动派生，可能含人名；理由中的共同关键词应结合简介复核。",
        "- 英文简介用词与中文概念词典并非完全对齐，个别跨类推荐可能只靠题材或单个关键词关联，"
        "这是「失败案例」页的重点观察对象。",
        "- 未标注动画的纪录片、综艺等按 A 的口径归入「真人」，属展示口径而非内容事实。",
        "",
        "## 7. 本次随包附带的实验产物",
        "",
    ]
    if copied:
        lines += [f"- `{c}`" for c in copied]
    else:
        lines.append("- 尚未生成：请先运行 `python -m recsys experiment` 再运行 `python -m recsys deliver`。")
    lines += ["", f"种子作品：{', '.join(seeds)}", ""]
    (root / "README.md").write_text("\n".join(lines), encoding="utf-8")


def build_delivery(cfg: dict[str, Any] | None = None, *,
                   out_dir: str | Path | None = None,
                   xlsx: str | Path | None = None,
                   k: int | None = None,
                   exploration: float | None = None,
                   repeat: int = 3,
                   verbose: bool = True) -> dict[str, Any]:
    cfg = cfg or load_config()
    root = Path(out_dir) if out_dir else ROOT / "B交付包"
    ev = root / "evaluation"
    ev.mkdir(parents=True, exist_ok=True)
    xlsx_path = Path(xlsx) if xlsx else ROOT / "A交付包" / "A交付包" / "用户评测.xlsx"
    if not xlsx_path.exists():
        raise FileNotFoundError(f"找不到 A 的评测工作簿: {xlsx_path}")

    schedule, seeds = read_schedule(xlsx_path)
    if not schedule:
        raise ValueError("评测工作簿中没有读到有效排期行")
    k = int(k or get(cfg, "experiment.evaluation_k", 5))
    exploration = float(exploration if exploration is not None
                        else get(cfg, "rerank.exploration", 0.5))
    if verbose:
        print(f"[1/5] 工作簿排期 {len(schedule)} 行 | 种子 {len(seeds)} 个 | "
              f"每栏 {k} 部 | 探索程度 {exploration}")

    svc = RecommendationService(cfg=cfg, auto_build=False)
    fs = svc.fs
    for wid in seeds:
        if wid not in fs.by_id:
            raise KeyError(f"种子 {wid} 不在当前数据集中，请先 build 真实数据")
    work_cards = {wid: svc.get_work(wid) for wid in seeds}

    # --- 每个 (种子 × 方案) 生成一次结果，耗时取多次中位数 ---
    results: dict[str, dict[str, Any]] = {}
    timings: dict[tuple[str, str], float] = {}
    pairs = [(wid, s) for wid in seeds for s in ("baseline", "vector", "diverse")]
    for n, (wid, s) in enumerate(pairs, start=1):
        samples: list[float] = []
        res: dict[str, Any] = {}
        for _ in range(max(1, repeat)):
            res = svc.recommend(wid, strategy=s, k=k, exploration=exploration,
                                include_debug=True)
            samples.append(float(res["meta"]["elapsed_ms"]))
        results[f"{wid}|{s}"] = res
        timings[(wid, s)] = round(statistics.median(samples), 3)
        if verbose and n % 3 == 0:
            print(f"  已生成 {n}/{len(pairs)} 组（{res['title']} 等）")

    full = {
        "meta": {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "code_version": __version__,
            "data_fingerprint": fs.data_fingerprint,
            "n_works": fs.size,
            "k": k,
            "exploration": exploration,
            "strategy_labels": STRATEGY_LABELS,
            "elapsed_note": "elapsed_ms 为一次两栏推荐的总耗时中位数；未单独测量分栏耗时。",
            "source_xlsx": str(xlsx_path),
        },
        "seeds": work_cards,
        "results": results,
        "timings": {f"{a}|{b}": t for (a, b), t in timings.items()},
    }
    write_json(ev / "推荐结果_四种子.json", full)

    # --- 匿名展示清单 / 记录员清单 / 工作簿辅助列 ---
    participant_rows: list[dict[str, Any]] = []
    recorder_rows: list[dict[str, Any]] = []
    workbook_rows: list[dict[str, Any]] = []
    groups: dict[str, dict[str, Any]] = {}
    for r in schedule:
        participant, wid, order = r["participant"], r["seed"], r["order"]
        s, lane = r["strategy"], r["lane"]
        res = results[f"{wid}|{s}"]
        items = res["lanes"][lane]["items"][:k]
        elapsed = timings[(wid, s)]
        groups.setdefault(participant, {"seed": wid, "lists": {}})
        groups[participant]["lists"].setdefault(order, {})
        display_items: list[dict[str, Any]] = []
        for it in items:
            card = it.get("work") or svc.get_work(it["work_id"])
            row = {
                "参与者": participant, "列表编号": f"列表 {order}",
                "推荐栏": LANE_LABEL[lane], "位次": it["rank"],
                "work_id": it["work_id"], "作品": it["title"],
                "类别": it["category"], "年份": card.get("year") or "",
                "IMDb评分": _imdb(card), "推荐理由": it["reason"],
                "作品简介": _short(card.get("synopsis", ""), 160),
            }
            participant_rows.append(row)
            recorder_rows.append({**row, "方案（仅记录员）": r["label"],
                                  "策略码": s, "推荐分": it["score"],
                                  "相关度": it["relevance"],
                                  "证据条数": len(it.get("evidence", [])),
                                  "双栏总耗时ms": elapsed})
            display_items.append({
                "rank": it["rank"], "title": it["title"], "category": it["category"],
                "year": card.get("year") or "", "imdb": _imdb(card),
                "reason": it["reason"], "synopsis": _short(card.get("synopsis", ""), 160),
            })
        groups[participant]["lists"][order][lane] = display_items
        workbook_rows.append({
            "参与者": participant, "种子作品ID": wid, "顺序": order,
            "方案（仅记录员）": r["label"], "策略码": s,
            "推荐栏": r["lane_label"],
            "F列_展示数": len(items),
            "J列_耗时ms": "",
            "K列_展示作品ID（按序）": " ".join(it["work_id"] for it in items),
            "双栏总耗时ms（方案级分析用）": elapsed,
            "备注": (f"仅测得该方案一次双栏总耗时 {elapsed} ms，分栏耗时未单独测量；"
                     "J 列按 A 的规则留空。"),
        })

    write_csv(ev / "展示清单_参与者.csv", participant_rows)
    write_csv(ev / "展示清单_记录员.csv", recorder_rows)
    write_csv(ev / "工作簿辅助列.csv", workbook_rows)
    mapping = {p: {"seed": g["seed"], "lists": {
        o: {"strategy": next((r["strategy"] for r in schedule
                              if r["participant"] == p and r["order"] == o), ""),
            "label": next((r["label"] for r in schedule
                           if r["participant"] == p and r["order"] == o), "")}
        for o in sorted(g["lists"])}} for p, g in groups.items()}
    write_json(ev / "方案映射_仅记录员.json", {
        "_note": "仅 A（记录员）汇总时查看，请勿提供给评测参与者。",
        "participants": mapping,
    })

    html_meta = {
        "k": k,
        "data_fingerprint": fs.data_fingerprint,
        "generated_at": full["meta"]["generated_at"],
        "n_participants": len(groups),
    }
    (ev / "评测展示.html").write_text(
        render_display_html(groups, work_cards, html_meta), encoding="utf-8")
    if verbose:
        print("[2/5] 匿名展示清单与展示网页已生成")

    # --- 三方案对比表（便于 A/B 做案例分析） ---
    compare_rows = []
    for wid in seeds:
        for s in ("baseline", "vector", "diverse"):
            res = results[f"{wid}|{s}"]
            for lane in ("same", "cross"):
                for it in res["lanes"][lane]["items"][:k]:
                    compare_rows.append({
                        "种子ID": wid, "种子作品": res["title"],
                        "方案": STRATEGY_LABELS[s], "策略码": s,
                        "推荐栏": LANE_LABEL[lane], "位次": it["rank"],
                        "work_id": it["work_id"], "作品": it["title"],
                        "类别": it["category"], "推荐分": it["score"],
                        "相关度": it["relevance"], "推荐理由": it["reason"],
                        "证据": " | ".join(f"{e['type']}:{e['label']}"
                                       for e in it.get("evidence", [])),
                        "双栏总耗时ms": timings[(wid, s)],
                    })
    write_csv(ev / "三方案对比_四种子.csv", compare_rows)
    write_json(ev / "种子作品.json", work_cards)

    # --- manifest ---
    manifest = {
        **full["meta"],
        "n_participants": len(groups),
        "n_schedule_rows": len(schedule),
        "seeds": seeds,
        "strategies": ["baseline", "vector", "diverse"],
        "lanes": ["same", "cross"],
        "timings_ms": {f"{a}|{b}": t for (a, b), t in timings.items()},
        "xlsx_sha256": hashlib.sha256(xlsx_path.read_bytes()).hexdigest(),
        "config_snapshot": {
            "data.path": get(cfg, "data.path"),
            "text.tokenizer": get(cfg, "text.tokenizer"),
            "representation.backend": get(cfg, "representation.backend"),
            "category.same_fields": get(cfg, "category.same_fields"),
            "rerank.exploration": exploration,
            "recall.per_lane_k": k,
            "recall.candidate_pool": get(cfg, "recall.candidate_pool"),
            "reason.polish_provider": get(cfg, "reason.polish_provider"),
        },
        "reproduce": [
            "python -m recsys validate",
            "python -m recsys build",
            "python -m recsys deliver",
            "python -m recsys experiment",
        ],
    }
    copied = collect_experiment_outputs(root, cfg)
    manifest["bundled_outputs"] = copied
    write_readme(root, manifest, copied, cfg)
    write_json(ev / "delivery_manifest.json", manifest)
    if verbose:
        print(f"[4/5] 交付包已收拢 {len(copied)} 份实验产物，README 已生成")
    return {"manifest": manifest, "paths": {
        "root": str(root), "evaluation": str(ev),
        "display_html": str(ev / "评测展示.html"),
        "results": str(ev / "推荐结果_四种子.json"),
    }}


def main(argv: list[str] | None = None, cfg: dict[str, Any] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生成 B 同学正式交付包")
    ap.add_argument("--out", default="")
    ap.add_argument("--xlsx", default="")
    ap.add_argument("--k", type=int, default=None)
    ap.add_argument("--exploration", type=float, default=None)
    ap.add_argument("--repeat", type=int, default=3)
    args = ap.parse_args(argv)
    out = build_delivery(cfg, out_dir=args.out or None, xlsx=args.xlsx or None,
                         k=args.k, exploration=args.exploration, repeat=args.repeat)
    m = out["manifest"]
    print(f"\n交付包生成完成：{out['paths']['root']}")
    print(f"  参与者 {m['n_participants']} 位 | 排期 {m['n_schedule_rows']} 行 | "
          f"种子 {len(m['seeds'])} 个 | 每栏 {m['k']} 部")
    print(f"  匿名展示页：{out['paths']['display_html']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
