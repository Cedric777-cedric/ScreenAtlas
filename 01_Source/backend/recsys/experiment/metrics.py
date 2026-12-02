"""实验指标定义（离线客观指标 + 用户评测代理指标）。

对应任务书「至少比较三种方案」的四类评估维度：
  相关性  relevance_mean / relevance_top3 / evidence_coverage
          用户主观相关性由盲评表收集，离线用相关度与「理由可追溯比例」作代理
  多样性  intra_list_diversity(ILD) / genre_coverage / concept_coverage /
          category_coverage / series_repeat_rate
  发现意愿 discovery_proxy / cross_novel_ratio / rare_ratio
          真实发现意愿需用户评测；离线代理 = 类别新颖 + 主题新颖 + 内容距离
  效率    elapsed_ms（单次推荐）/ 特征构建耗时（manifest 中）
所有指标的定义写进 experiment_manifest.json，保证可复现、可解释。
"""
from __future__ import annotations

from collections import Counter
from typing import Any

from ..config import get
from ..contract import LANE_CROSS
from ..representation.features import FeatureSet
from ..recommend.rerank import intra_list_diversity, redundancy

METRIC_DEFINITIONS = {
    "relevance_mean": "该栏推荐结果平均内容相关度（0-1，越高越相关）",
    "relevance_top3": "前 3 条推荐的平均相关度",
    "evidence_coverage": "推荐理由含至少一条真实共享特征证据的比例（可追溯性代理）",
    "ild": "列表内多样性 = 1 − 平均两两内容冗余度（越高越多样）",
    "genre_coverage": "结果覆盖的不同内容类型数量",
    "concept_coverage": "结果覆盖的不同主题概念数量",
    "category_coverage": "结果覆盖的不同组合类别数量（跨类栏重点）",
    "series_repeat_rate": "同系列扎堆比例（越低越好）",
    "discovery_proxy": "发现意愿离线代理 = 0.4×类别新颖 + 0.3×主题新颖 + 0.3×内容距离",
    "cross_novel_ratio": "跨类且主题不完全重合的结果占比",
    "rare_ratio": "评分人数低于全库中位数的结果占比（冷门作品比例）",
    "elapsed_ms": "单次两栏推荐生成总耗时（毫秒）；分栏表中重复展示该总耗时，不做求和",
}


def _mean(xs: list[float]) -> float:
    return round(sum(xs) / len(xs), 6) if xs else 0.0


def median_votes(fs: FeatureSet) -> int | None:
    vals = []
    for w in fs.works:
        for r in w.ratings:
            if r.votes:
                vals.append(r.votes)
    if not vals:
        return None
    vals.sort()
    return vals[len(vals) // 2]


def evaluate_lane(fs: FeatureSet, src_idx: int, strategy: str, lane: str,
                  items: list[dict[str, Any]], cfg: dict[str, Any],
                  elapsed_ms: float) -> dict[str, Any]:
    """评价一次「某作品 × 某方案 × 某栏」的结果。"""
    idxs = [fs.positions[i["work_id"]] for i in items if i["work_id"] in fs.positions]
    src = fs.works[src_idx]
    src_concepts = set(fs.concept_of.get(src.work_id, []))
    src_cat = "|".join(fs.category_of[src.work_id])
    weights = dict(get(cfg, "rerank.redundancy_weights", {}) or {})
    med = median_votes(fs)

    rels = [float(i.get("relevance", 0.0)) for i in items]
    genres: set[str] = set()
    concepts: set[str] = set()
    cats: set[str] = set()
    series_list: list[str] = []
    evidence_hit = 0
    discovery: list[float] = []
    cross_novel = 0
    rare = 0
    n_rated = 0
    for i in items:
        j = fs.positions.get(i["work_id"])
        if j is None:
            continue
        w = fs.works[j]
        genres.update(w.genres)
        concepts.update(fs.concept_of.get(w.work_id, []))
        cats.add("|".join(fs.category_of[w.work_id]))
        if w.series:
            series_list.append(w.series)
        ev = i.get("evidence", [])
        if any(e.get("type", "").startswith("shared_") or
               e.get("type") in ("category_shift", "content_similarity") for e in ev):
            evidence_hit += 1
        shared = len(src_concepts & set(fs.concept_of.get(w.work_id, [])))
        theme_novelty = 1.0 - (shared / len(src_concepts)) if src_concepts else 0.5
        new_cat = 1.0 if "|".join(fs.category_of[w.work_id]) != src_cat else 0.0
        distance = 1.0 - redundancy(fs, src_idx, j, weights)["total"]
        discovery.append(0.4 * new_cat + 0.3 * theme_novelty + 0.3 * distance)
        if new_cat and theme_novelty > 0.3:
            cross_novel += 1
        votes = [r.votes for r in w.ratings if r.votes]
        if med and votes:
            n_rated += 1
            if min(votes) < med:
                rare += 1

    n = max(1, len(items))
    return {
        "strategy": strategy,
        "lane": lane,
        "n_items": len(items),
        "relevance_mean": _mean(rels),
        "relevance_top3": _mean(rels[:3]),
        "evidence_coverage": round(evidence_hit / n, 6),
        "ild": round(intra_list_diversity(fs, idxs, weights), 6),
        "genre_coverage": len(genres),
        "concept_coverage": len(concepts),
        "category_coverage": len(cats),
        "series_repeat_rate": round(1 - len(set(series_list)) / len(series_list), 6)
                              if series_list else 0.0,
        "discovery_proxy": _mean(discovery),
        "cross_novel_ratio": round(cross_novel / n, 6),
        "rare_ratio": round(rare / n_rated, 6) if n_rated else 0.0,
        "elapsed_ms": round(elapsed_ms, 3),
    }


NUMERIC_KEYS = [
    "n_items", "relevance_mean", "relevance_top3", "evidence_coverage", "ild",
    "genre_coverage", "concept_coverage", "category_coverage",
    "series_repeat_rate", "discovery_proxy", "cross_novel_ratio", "rare_ratio",
    "elapsed_ms",
]


def aggregate(rows: list[dict[str, Any]], keys: tuple[str, ...] = ("strategy",)) -> list[dict[str, Any]]:
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for r in rows:
        k = tuple(r[x] for x in keys)
        groups.setdefault(k, []).append(r)
    out = []
    for k, group in sorted(groups.items(), key=lambda x: str(x[0])):
        rec = {key: val for key, val in zip(keys, k)}
        rec["n_samples"] = len(group)
        for m in NUMERIC_KEYS:
            vals = [float(g.get(m, 0.0)) for g in group]
            rec[m] = round(sum(vals) / len(vals), 6) if vals else 0.0
        out.append(rec)
    return out
