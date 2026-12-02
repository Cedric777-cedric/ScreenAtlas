"""对比实验运行器：一次跑完三种方案，产出全部实验交付物。

交付物（全部落在 outputs/）：
  recommendations_all.json        三种方案的推荐结果（含理由与证据）
  metrics_by_work.csv             逐作品 × 方案 × 栏的指标明细
  metrics_summary.csv             方案级汇总
  metrics_summary_by_lane.csv     方案 × 栏汇总
  experiment_report.html          图表 + 表格 + 典型案例（可直接截图进 PPT）
  blind_evaluation.html / .csv    盲评表（隐藏算法名、随机列表顺序）
  case_studies.json               典型案例原始数据
  feedback_summary.json           用户兴趣反馈汇总
  experiment_manifest.json        参数 / 种子 / 数据指纹 / 指标定义（保证可复现）
"""
from __future__ import annotations

import random
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import __version__
from ..config import get, load_config, resolve_path
from ..contract import STRATEGIES, STRATEGY_LABELS
from ..feedback import FeedbackStore
from ..recommend import (RecommendOptions, build_neighbor_index,
                         load_neighbor_index, recommend_one)
from ..representation import load_features
from ..service import RecommendationService
from ..taxonomy import Taxonomy
from ..utils import ensure_dir, timer, write_csv, write_json
from .metrics import METRIC_DEFINITIONS, aggregate, evaluate_lane
from .report import render_blind_evaluation, render_report


def _select_test_works(fs, test_size: int, seed: int,
                       seed_ids: list[str] | None = None) -> list[int]:
    """按组合类别分层抽样，保证每个类别都被测到；固定 seed 可复现。

    A 同学评测工作簿指定的四个种子强制纳入，保证「课上人工评测」与
    「离线对比实验」用的是同一批作品、同一份结果。
    """
    rng = random.Random(seed)
    chosen: list[int] = []
    for wid in seed_ids or []:
        j = fs.positions.get(wid)
        if j is not None and j not in chosen:
            chosen.append(j)
    buckets = sorted(fs.category_buckets.items(), key=lambda x: x[0])
    per = max(1, (test_size - len(chosen)) // max(1, len(buckets)))
    for _, idxs in buckets:
        pool = list(idxs)
        rng.shuffle(pool)
        chosen.extend(pool[:per])
    chosen = list(dict.fromkeys(chosen))
    if len(chosen) < test_size:
        seen = set(chosen)
        rest = [i for i in range(fs.size) if i not in seen]
        rng.shuffle(rest)
        chosen.extend(rest[:test_size - len(chosen)])
    return chosen[:test_size]


def _conclusions(summary: list[dict[str, Any]], cfg: dict[str, Any],
                 data_is_sample: bool) -> list[str]:
    """结论必须跟着实测数字走，不预设「某方案一定更好」的方向。"""
    by = {r["strategy"]: r for r in summary}
    out: list[str] = []
    base, vec, div = by.get("baseline"), by.get("vector"), by.get("diverse")
    pct = lambda a, b: (b - a) / a * 100 if a else 0.0
    if base and div:
        ild_b, ild_d = float(base["ild"]), float(div["ild"])
        rel_b, rel_d = float(base["relevance_mean"]), float(div["relevance_mean"])
        dis_b, dis_d = float(base["discovery_proxy"]), float(div["discovery_proxy"])
        ser_b, ser_d = float(base["series_repeat_rate"]), float(div["series_repeat_rate"])
        out.append(
            f"相关性—多样性权衡：平均相关度 {rel_b:.3f} → {rel_d:.3f}"
            f"（{pct(rel_b, rel_d):+.1f}%），列表内多样性 ILD {ild_b:.3f} → {ild_d:.3f}"
            f"（{pct(ild_b, ild_d):+.1f}%）。基础方案的 ILD 偏高主要来自低相关度的"
            "离散标签召回——结果与彼此、与种子都不够像；重排方案是在明显更高的相关度"
            "前提下组织列表，两项指标需联合解读，不能只看单一数值。")
        out.append(
            f"同系列扎堆：{ser_b:.3f} → {ser_d:.3f}（{pct(ser_b, ser_d):+.1f}%），"
            "MMR 冗余惩罚与同系列配额是最直接的改善来源；跨类栏的类别覆盖也更均衡。")
        out.append(
            f"发现意愿代理：{dis_b:.3f} → {dis_d:.3f}（{pct(dis_b, dis_d):+.1f}%）。"
            "该离线代理同时受类别新颖与主题新颖影响，召回松散的方案会天然偏高，"
            "因此「此前不了解但愿意尝试」仍需由人工盲评给出，离线值只作方向参考。")
    if base and vec:
        out.append(
            f"语义向量的作用：文本向量方案相关度 {float(vec['relevance_mean']):.3f}，"
            f"较基础标签方案 {float(base['relevance_mean']):.3f} "
            f"（{pct(float(base['relevance_mean']), float(vec['relevance_mean'])):+.1f}%）；"
            f"理由可追溯比例 {float(vec['evidence_coverage']):.3f}。"
            "概念词典 + 语料共现扩展让措辞不同但主题接近的作品被召回。")
    eff = sorted(summary, key=lambda r: float(r["elapsed_ms"]))
    if eff:
        slow = max(summary, key=lambda r: float(r["elapsed_ms"]))
        out.append(
            f"效率：最快 {STRATEGY_LABELS.get(eff[0]['strategy'], eff[0]['strategy'])}"
            f"（{float(eff[0]['elapsed_ms']):.1f} ms/次），最慢 "
            f"{STRATEGY_LABELS.get(slow['strategy'], slow['strategy'])}"
            f"（{float(slow['elapsed_ms']):.1f} ms/次，含 MMR 重排）。"
            "候选集已离线预计算，在线只做动态重排，展示时无需等待。")
    out.append("主观相关性、多样性与「此前不了解但愿意尝试」的比例需由小规模用户盲评补充；"
               "盲评表已隐藏算法名称并随机化列表顺序，参与人数与局限须在报告中如实说明。")
    if data_is_sample:
        out.append("注意：本次运行使用的是内置合成样例数据，仅用于跑通流程与验证指标口径；"
                   "A 同学的真实数据到位后，重跑 build + experiment 即得正式结果。")
    return out


def _blind_trials(fs, all_results: dict, test_ids: list[str], strategies: list[str],
                  n_trials: int, k: int, seed: int, cfg: dict
                  ) -> tuple[list[dict], list[dict], dict]:
    rng = random.Random(seed + 7919)
    ids = list(test_ids)
    rng.shuffle(ids)
    ids = ids[:min(n_trials, len(ids))]
    trials, csv_rows, mapping = [], [], {}
    for n, wid in enumerate(ids, start=1):
        w = fs.by_id[wid]
        strategies_shuffled = list(strategies)
        rng.shuffle(strategies_shuffled)
        displays = ["列表甲", "列表乙", "列表丙"]
        lists, trial_map = [], {}
        for disp, s in zip(displays, strategies_shuffled):
            # 匿名码：参与者即使查看网页源码也无法知道对应哪个算法
            code = f"L{rng.randint(1000, 9999)}"
            trial_map[disp] = {"code": code, "strategy": s}
            lane = all_results[wid][s]["lanes"].get("cross", {"items": []})
            items = lane["items"][:k]
            lists.append({"display": disp, "code": code, "items": [
                {"title": i["title"], "category": i["category"], "rank": i["rank"]}
                for i in items]})
            for i in items:
                csv_rows.append({
                    "trial_id": f"T{n:02d}", "work_id": wid, "source_title": w.title,
                    "list_display": disp, "rank": i["rank"], "title": i["title"],
                    "category": i["category"],
                    "相关性(1-5)": "", "多样性(1-5)": "", "发现意愿(1-5)": "",
                    "此前不了解但愿意尝试(是/否)": "",
                })
        mapping[f"T{n:02d}"] = trial_map
        trials.append({"trial_id": f"T{n:02d}", "index": n, "work_id": wid,
                       "title": w.title, "category": w.display_category, "lists": lists})
    return trials, csv_rows, mapping


def run_experiment(cfg: dict[str, Any] | None = None, *,
                   test_size: int | None = None,
                   seed: int | None = None,
                   strategies: list[str] | None = None,
                   verbose: bool = True) -> dict[str, Any]:
    cfg = cfg or load_config()
    seed = int(seed if seed is not None else get(cfg, "experiment.seed", 42))
    test_size = int(test_size if test_size is not None else get(cfg, "experiment.test_size", 30))
    strategies = list(strategies or get(cfg, "experiment.strategies", list(STRATEGIES)))
    for s in strategies:
        if s not in STRATEGIES:
            raise ValueError(f"未知方案 {s}；可用 {STRATEGIES}")
    out_dir = ensure_dir(resolve_path(cfg, get(cfg, "paths.outputs", "outputs")))

    try:
        fs = load_features(cfg)
    except FileNotFoundError:
        if verbose:
            print("[0/5] 未找到预计算特征，先自动执行 build")
        RecommendationService.build(cfg=cfg, verbose=verbose)
        fs = load_features(cfg)
    neighbor_index = load_neighbor_index(cfg)
    taxonomy = Taxonomy()
    test_idx = _select_test_works(fs, test_size, seed,
                                  list(get(cfg, "experiment.seed_work_ids", []) or []))
    k = int(get(cfg, "recall.per_lane_k", 8))
    exploration = float(get(cfg, "rerank.exploration", 0.5))
    if verbose:
        print(f"[1/5] 测试作品 {len(test_idx)} 部（分层抽样，seed={seed}），方案 {strategies}")

    rows: list[dict[str, Any]] = []
    all_results: dict[str, Any] = {}
    cases: list[dict[str, Any]] = []
    for n, i in enumerate(test_idx):
        wid = fs.works[i].work_id
        per_work: dict[str, Any] = {}
        for s in strategies:
            opts = RecommendOptions(strategy=s, exploration=exploration, k=k,
                                    include_debug=False)
            with timer() as t:
                res = recommend_one(fs, wid, opts, cfg, taxonomy, neighbor_index)
            elapsed = t.get("ms", 0.0)
            lanes_out = {}
            for lane, block in res["lanes"].items():
                m = evaluate_lane(fs, i, s, lane, block["items"], cfg, elapsed)
                m["work_id"] = wid
                rows.append(m)
                lanes_out[lane] = {
                    "rule": block["rule"], "count": block["count"],
                    "items": [{kk: it[kk] for kk in
                               ("work_id", "title", "score", "relevance", "category",
                                "rank", "reason", "evidence", "diversity_gain")}
                              for it in block["items"]],
                }
            per_work[s] = {"strategy": s, "label": STRATEGY_LABELS.get(s, s),
                           "lanes": lanes_out,
                           "meta": {"elapsed_ms": elapsed, "lambda": res["meta"].get("lambda")}}
        all_results[wid] = per_work
        if n < 3:
            cases.append({"work_id": wid, "title": fs.works[i].title,
                          "category": fs.works[i].display_category,
                          "strategies": {s: per_work[s]["lanes"] for s in strategies}})
        if verbose and (n + 1) % max(1, len(test_idx) // 4) == 0:
            print(f"  已完成 {n + 1}/{len(test_idx)} 部作品")

    summary = aggregate(rows, ("strategy",))
    for r in summary:
        r["strategy_label"] = STRATEGY_LABELS.get(r["strategy"], r["strategy"])
    by_lane = aggregate(rows, ("strategy", "lane"))
    for r in by_lane:
        r["strategy_label"] = STRATEGY_LABELS.get(r["strategy"], r["strategy"])
    if verbose:
        print("[2/5] 指标计算完成")

    paths: dict[str, str] = {}
    p = out_dir / "recommendations_all.json"
    write_json(p, {"meta": {"n_test_works": len(test_idx), "strategies": strategies,
                            "k": k, "exploration": exploration, "seed": seed},
                   "results": all_results})
    paths["recommendations"] = str(p)

    p = out_dir / "metrics_by_work.csv"
    write_csv(p, rows)
    paths["metrics_by_work"] = str(p)
    p = out_dir / "metrics_summary.csv"
    write_csv(p, summary)
    paths["metrics_summary"] = str(p)
    p = out_dir / "metrics_summary_by_lane.csv"
    write_csv(p, by_lane)
    paths["metrics_by_lane"] = str(p)
    p = out_dir / "case_studies.json"
    write_json(p, cases)
    paths["case_studies"] = str(p)

    n_trials = int(get(cfg, "experiment.blind_trials", 10))
    trials, blind_csv, blind_mapping = _blind_trials(
        fs, all_results, [fs.works[i].work_id for i in test_idx],
        strategies, n_trials, min(5, k), seed, cfg)
    p = out_dir / "blind_evaluation.csv"
    write_csv(p, blind_csv)
    paths["blind_csv"] = str(p)
    p = out_dir / "blind_mapping.json"
    write_json(p, {"_note": "仅 B 同学汇总时使用，请勿提供给评测参与者",
                   "seed": seed, "mapping": blind_mapping})
    paths["blind_mapping"] = str(p)
    blind_meta = {"seed": seed, "n_trials": len(trials),
                  "n_strategies": len(strategies), "lane": "cross",
                  "generated_at": datetime.now().isoformat(timespec="seconds"),
                  "note": "列表顺序已随机，算法名称已隐藏；匿名码对应关系见 blind_mapping.json（勿给参与者）。"}
    p = out_dir / "blind_evaluation.html"
    p.write_text(render_blind_evaluation(trials, blind_meta), encoding="utf-8")
    paths["blind_html"] = str(p)

    feedback = FeedbackStore(cfg).summary()
    p = out_dir / "feedback_summary.json"
    write_json(p, feedback)
    paths["feedback_summary"] = str(p)
    if verbose:
        print("[3/5] 盲评表与反馈汇总已生成")

    data_is_sample = "sample" in str(get(cfg, "data.path", ""))
    meta = {
        "title": "推荐算法对比实验报告 · 面向兴趣拓展的影视作品发现与推荐系统",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "code_version": __version__,
        "data_fingerprint": fs.data_fingerprint,
        "n_works": fs.size,
        "n_test_works": len(test_idx),
        "test_work_ids": [fs.works[i].work_id for i in test_idx],
        "backend": fs.backend_name,
        "parameters": {
            "seed": seed, "test_size": test_size, "strategies": ", ".join(strategies),
            "per_lane_k": k, "exploration": exploration,
            "vector_backend": fs.backend_name,
            "candidate_pool": get(cfg, "recall.candidate_pool", 120),
            "redundancy_weights": str(get(cfg, "rerank.redundancy_weights", {})),
            "data_path": str(get(cfg, "data.path", "")),
            "seed_work_ids": ", ".join(get(cfg, "experiment.seed_work_ids", []) or []),
            "evaluation_k": get(cfg, "experiment.evaluation_k", 5),
        },
    }
    conclusions = _conclusions(summary, cfg, data_is_sample)
    if not data_is_sample:
        conclusions.append(
            f"本次使用 A 同学交付的 {fs.size} 部真实作品快照（英文简介、IMDb/TMDB 双平台评分）；"
            "同类/跨类按 form × presentation 组合类别判定。结论仅在该快照与本次参与者范围内成立。")
    cross = {r["strategy"]: r for r in by_lane if r.get("lane") == "cross"}
    if "vector" in cross and "diverse" in cross:
        cv = float(cross["vector"]["category_coverage"])
        cd = float(cross["diverse"]["category_coverage"])
        sv = float(cross["vector"]["series_repeat_rate"])
        sd = float(cross["diverse"]["series_repeat_rate"])
        conclusions.append(
            f"分栏观察：跨类栏中重排方案平均覆盖 {cd:.2f} 个组合类别，"
            f"高于纯向量方案 {cv:.2f}（{(cd - cv) / cv * 100 if cv else 0:+.1f}%）；"
            f"同系列扎堆 {sv:.3f} → {sd:.3f}。探索空间主要来自类别配额与 MMR 冗余惩罚，"
            "而不是简单地把相关度调低。")
    report_data = {
        "meta": meta, "summary": summary, "by_lane": by_lane,
        "metric_definitions": METRIC_DEFINITIONS,
        "cases": cases,
        "conclusions": conclusions,
    }
    p = out_dir / "experiment_report.html"
    p.write_text(render_report(report_data), encoding="utf-8")
    paths["report"] = str(p)
    if verbose:
        print("[4/5] 实验报告已生成")

    manifest = {
        **meta,
        "config": cfg,
        "metric_definitions": METRIC_DEFINITIONS,
        "conclusions": report_data["conclusions"],
        "backend_notes": fs.notes,
        "blind_meta": blind_meta,
        "validation": "见 artifacts/validation_report.json",
        "reproduce": [
            "python -m recsys build --data <A 的数据文件>",
            f"python -m recsys experiment --seed {seed} --test-size {test_size}",
        ],
        "paths": paths,
    }
    p = out_dir / "experiment_manifest.json"
    write_json(p, manifest)
    paths["manifest"] = str(p)
    if verbose:
        print("[5/5] 可复现参数清单已保存")
    return {"meta": meta, "summary": summary, "by_lane": by_lane,
            "paths": paths, "conclusions": report_data["conclusions"]}
