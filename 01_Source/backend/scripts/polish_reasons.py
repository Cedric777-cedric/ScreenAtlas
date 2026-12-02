"""离线批量预生成大模型润色理由（可选功能，默认不运行）。

    # 1) 先构建正式产物
    python -m recsys build
    # 2) 设置密钥（PowerShell: $env:RECSYS_LLM_KEY="sk-..."）
    set RECSYS_LLM_KEY=sk-...
    # 3) 批量预生成，写入 artifacts/reason_cache.json
    python -m recsys polish-reasons --limit 20 --explorations 0.3,0.5,0.7,0.9
    # 4) 在线启用（只读缓存，不联网）
    python -m recsys --set reason.polish_provider=llm recommend --id S0000

无密钥 / 网络失败时脚本会正常退出并给出提示，推荐链路继续用零依赖模板理由。
"""
from __future__ import annotations

import argparse
import copy
from pathlib import Path
from typing import Any

from recsys.config import get, load_config, resolve_path, set_path
from recsys.recommend.pipeline import RecommendOptions, recommend_one
from recsys.recommend.polish import (cache_key, get_polisher, make_context,
                                     polish_batch)
from recsys.service import RecommendationService
from recsys.utils import write_csv, write_json


def collect_pairs(cfg: dict[str, Any], *, work_ids: list[str],
                  strategy: str, explorations: list[float],
                  k: int, polisher_model: str) -> tuple[list[dict[str, Any]], int]:
    """按真实推荐结果收集待润色的模板理由；强制关闭润色以拿到原始模板。"""
    collect_cfg = copy.deepcopy(cfg)
    set_path(collect_cfg, "reason.polish_provider", "none")
    svc = RecommendationService(cfg=collect_cfg, auto_build=False)
    pairs: list[dict[str, Any]] = []
    seen: set[str] = set()
    n_results = 0
    for wid in work_ids:
        for exp in explorations:
            opts = RecommendOptions(strategy=strategy, exploration=exp, k=k)
            res = recommend_one(svc.fs, wid, opts, collect_cfg,
                                svc.taxonomy, svc.neighbor_index)
            for lane, block in res["lanes"].items():
                for it in block["items"]:
                    n_results += 1
                    card = it.get("work") or {}
                    ctx = make_context(
                        src={"work_id": res["work_id"], "title": res["title"],
                             "category": res["category"]},
                        cand={"work_id": it["work_id"], "title": it["title"],
                              "category": it["category"],
                              "series": card.get("series", "")},
                        lane=lane, relevance=it["relevance"], exploration=exp,
                        diversity_gain=it.get("diversity_gain", 0.0),
                        evidence_labels=[e["label"] for e in it["evidence"]],
                        evidence_details=[e["detail"] for e in it["evidence"]],
                        template=it["reason"],
                        allowed_titles=[e["label"] for e in it["evidence"]],
                        lane_label=block["label"],
                        data_fingerprint=svc.fs.data_fingerprint,
                    )
                    key = cache_key(ctx, polisher_model)
                    if key in seen:
                        continue
                    seen.add(key)
                    pairs.append({
                        "key": key, "base": it["reason"], "context": ctx,
                        "work_id": res["work_id"], "src_title": res["title"],
                        "cand_title": it["title"], "lane": lane,
                        "lane_label": block["label"], "rank": it["rank"],
                        "exploration": exp,
                    })
    return pairs, n_results


def run(cfg: dict[str, Any], *, limit: int = 20, work_ids_arg: str = "",
        strategy: str = "diverse", explorations: list[float] | None = None,
        k: int = 5, batch_size: int = 6, dry_run: bool = False,
        review_path: str | None = None) -> dict[str, Any]:
    exps = explorations or [0.3, 0.5, 0.7, 0.9]
    polisher = get_polisher(cfg)
    svc_ids = RecommendationService(cfg=cfg, auto_build=False).fs.works
    if work_ids_arg.strip():
        ids = [x.strip() for x in work_ids_arg.split(",") if x.strip()]
    else:
        ids = [w.work_id for w in svc_ids[:max(1, limit)]]
    pairs, n_results = collect_pairs(cfg, work_ids=ids, strategy=strategy,
                                     explorations=exps, k=k,
                                     polisher_model=polisher.client.model)
    stats: dict[str, Any] = {
        "works": len(ids), "explorations": exps, "strategy": strategy,
        "recommendation_items": n_results, "unique_templates": len(pairs),
        "model": polisher.client.model, "endpoint": polisher.client.endpoint,
        "cache_file": str(polisher.client.cache_path),
        "limits": {"rpm": polisher.client.rpm, "tpm": polisher.client.tpm,
                   "weekly_tokens": polisher.client.weekly_tokens},
    }
    if dry_run:
        stats["dry_run"] = True
        stats["estimated_requests"] = (len(pairs) + max(1, batch_size) - 1) // max(1, batch_size)
        stats["available"] = polisher.client.available()
        stats["usage"] = polisher.client.usage_summary()
        return stats

    results = polish_batch(polisher, pairs, batch_size=batch_size)
    counts: dict[str, int] = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    stats.update({
        "counts": counts,
        "llm_calls": polisher.client.call_count,
        "cache_hits": polisher.client.cache_hits,
        "cached_size": len(polisher.client.cache),
        "last_error": polisher.client.last_error,
        "usage": polisher.client.usage_summary(),
    })
    out = Path(review_path) if review_path else (
        resolve_path(cfg, get(cfg, "paths.outputs", "outputs")) / "reason_polish_review.csv")
    rows = [{
        "作品ID": r["work_id"], "源作品": r["src_title"], "推荐栏": r["lane_label"],
        "位次": r["rank"], "探索程度": r["exploration"], "推荐作品": r["cand_title"],
        "模板理由": r["base"], "最终理由": r["text"], "状态": r["status"],
        "理由来源": r["source"], "说明": r["note"],
        "证据": " | ".join(r["context"]["evidence_labels"]),
    } for r in results]
    write_csv(out, rows)
    stats["review_path"] = str(out)
    meta = resolve_path(cfg, get(cfg, "paths.outputs", "outputs")) / "reason_polish_meta.json"
    write_json(meta, stats)
    stats["meta_path"] = str(meta)
    return stats


def _print_usage(u: dict[str, Any]) -> None:
    if not u:
        return
    print(f"用量台账: 累计 {u['total_calls']} 次请求 / {u['total_tokens']} token "
          f"| 本周 {u['week_tokens']}/{u['weekly_limit'] or '不限'} "
          f"| 当前分钟窗口 {u['minute_tokens']}/{u['tpm_limit'] or '不限'} "
          f"| {u['usage_file']}")


def main(argv: list[str] | None = None, cfg: dict[str, Any] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="polish_reasons",
                                 description="离线批量预生成大模型润色理由（可选）")
    ap.add_argument("--limit", type=int, default=20, help="处理前 N 部作品，默认 20")
    ap.add_argument("--work-ids", default="", help="逗号分隔的作品 ID，指定后忽略 --limit")
    ap.add_argument("--strategy", default="diverse", help="生成模板时使用的方案")
    ap.add_argument("--explorations", default="0.3,0.5,0.7,0.9",
                    help="逗号分隔的探索程度档位，覆盖滑块常用取值")
    ap.add_argument("--k", type=int, default=5, help="每栏预生成条数")
    ap.add_argument("--batch-size", type=int, default=6, help="一次请求合并的理由条数")
    ap.add_argument("--dry-run", action="store_true", help="只统计待生成数量，不调用模型")
    ap.add_argument("--review", default=None, help="审阅表输出路径")
    ap.add_argument("--config", default=None, help="覆盖配置文件（独立运行时）")
    ap.add_argument("--set", action="append", default=[], help="覆盖配置（独立运行时）")
    args = ap.parse_args(argv)
    cfg = cfg or load_config(args.config, args.set)
    exps = [float(x.strip()) for x in args.explorations.split(",") if x.strip()]
    stats = run(cfg, limit=args.limit, work_ids_arg=args.work_ids,
                strategy=args.strategy, explorations=exps, k=args.k,
                batch_size=args.batch_size, dry_run=args.dry_run,
                review_path=args.review)
    print(f"待润色模板 {stats['unique_templates']} 条 "
          f"（{stats['works']} 部作品 × {len(exps)} 档探索程度 × {args.strategy}）")
    lim = stats["limits"]
    print(f"配额: {lim['rpm'] or '不限'} 请求/分钟，{lim['tpm'] or '不限'} token/分钟，"
          f"{lim['weekly_tokens'] or '不限'} token/周")
    if args.dry_run:
        print(f"预估请求数 {stats['estimated_requests']} 次（batch={args.batch_size}）")
        ok, why = stats["available"]
        print(f"服务可用性: {'可用' if ok else '不可用 — ' + why}")
        _print_usage(stats.get("usage", {}))
        return 0
    c = stats["counts"]
    print(f"结果: 新生成 {c.get('polished', 0)} / 命中缓存 {c.get('cached', 0)} / "
          f"回退模板 {c.get('fallback', 0) + c.get('unavailable', 0)} "
          f"| 实际请求 {stats['llm_calls']} 次")
    if c.get("unavailable"):
        print(f"提示: {stats['last_error'] or '未配置密钥'}。"
              f"设置环境变量后重跑即可，推荐功能不受影响。")
    if c.get("fallback"):
        print("部分结果被防幻觉校验拦截并回退模板，详见审阅表「说明」列。")
    print(f"缓存: {stats['cache_file']}（共 {stats['cached_size']} 条）")
    print(f"审阅表: {stats['review_path']}")
    _print_usage(stats.get("usage", {}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
