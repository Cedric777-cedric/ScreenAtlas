"""多样性重排：MMR + 类别配额 + 同系列抑制 + 探索程度调节。

对应任务书「多样性重排」阶段：在相关性基础上减少重复内容、增加其他类别的探索，
并支持现场演示时「调整探索程度，观察推荐结果与推荐理由的变化」。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..config import get
from ..contract import Work
from ..representation.backends import similarity
from ..representation.features import FeatureSet
from ..utils import clamp, jaccard


@dataclass
class Selection:
    idx: int
    relevance: float
    final_score: float
    diversity_gain: float = 0.0
    penalties: dict[str, float] = field(default_factory=dict)


def redundancy(fs: FeatureSet, i: int, j: int, weights: dict[str, float]) -> dict[str, float]:
    """两部作品的「内容冗余度」分项，用于 MMR 与实验指标。"""
    a: Work = fs.works[i]
    b: Work = fs.works[j]
    parts = {
        "lsa": max(0.0, similarity(fs.vectors[i], fs.vectors[j], fs.dense)),
        "genre": jaccard(a.genres, b.genres),
        "keyword": jaccard(a.keywords, b.keywords),
        "series": 1.0 if (a.series and a.series == b.series) else 0.0,
        "people": jaccard(a.all_people, b.all_people),
    }
    total = sum(float(weights.get(k, 0.0)) * v for k, v in parts.items())
    parts["total"] = clamp(total)
    return parts


def exploration_to_lambda(exploration: float, cfg: dict[str, Any]) -> float:
    e = clamp(float(exploration))
    l0 = float(get(cfg, "rerank.lambda_at_zero_exploration", 0.95))
    l1 = float(get(cfg, "rerank.lambda_at_one_exploration", 0.45))
    return l0 - e * (l0 - l1)


def _quota_penalty(fs: FeatureSet, chosen: list[int], j: int, lane: str,
                   cfg: dict[str, Any]) -> tuple[float, dict[str, float]]:
    """返回 (扣减分, 各项超额标记)。hard_filter=False 时为软约束。"""
    r = fs.cfg.get("rerank", {})
    max_series = int(get(cfg, "rerank.max_per_series", 1))
    max_cat = int(get(cfg, "rerank.max_per_category_cross", 2))
    max_genre = int(get(cfg, "rerank.max_per_genre", 0))
    w = fs.works[j]
    chosen_works = [fs.works[i] for i in chosen]
    exceed: dict[str, float] = {}
    if max_series > 0 and w.series:
        n = sum(1 for x in chosen_works if x.series == w.series)
        if n >= max_series:
            exceed["series"] = 1.0
    if lane == "cross" and max_cat > 0:
        key = "|".join(fs.category_of[w.work_id])
        n = sum(1 for x in chosen_works if "|".join(fs.category_of[x.work_id]) == key)
        if n >= max_cat:
            exceed["category"] = 1.0
    if max_genre > 0 and w.genres:
        g = w.genres[0]
        n = sum(1 for x in chosen_works if x.genres and x.genres[0] == g)
        if n >= max_genre:
            exceed["genre"] = 1.0
    penalty = 0.35 * sum(exceed.values())
    return penalty, exceed


def mmr_select(fs: FeatureSet, src_idx: int,
               candidates: list[tuple[int, float]], k: int,
               exploration: float, lane: str,
               cfg: dict[str, Any] | None = None) -> list[Selection]:
    """最大边际相关（MMR）选择。

    score = λ · 归一化相关度 − (1−λ) · 与已选结果的最大冗余度 − 配额软惩罚
    exploration 越大 λ 越小，越鼓励探索；λ 的上下界在配置里可调。
    """
    cfg = cfg or fs.cfg
    if not candidates or k <= 0:
        return []
    lam = exploration_to_lambda(exploration, cfg)
    weights = dict(get(cfg, "rerank.redundancy_weights", {}) or {})
    hard = bool(get(cfg, "rerank.enforce_constraints_as_hard_filter", False))
    # 候选内 min-max 归一化，让 λ 的含义在不同作品间稳定
    rels = [r for _, r in candidates]
    lo, hi = min(rels), max(rels)
    span = (hi - lo) or 1.0

    pool = list(candidates)
    selected: list[Selection] = []
    cache: dict[int, dict[str, float]] = {}
    for _ in range(min(k, len(pool))):
        best: Selection | None = None
        best_key = -1e9
        for pos, (j, rel) in enumerate(pool):
            rel_n = (rel - lo) / span
            max_red = 0.0
            for s in selected:
                if s.idx == j:
                    continue
                pair = (min(j, s.idx), max(j, s.idx))
                if pair not in cache:
                    cache[pair] = {"total": redundancy(fs, pair[0], pair[1], weights)["total"]}
                max_red = max(max_red, cache[pair]["total"])
            penalty, exceed = _quota_penalty(fs, [s.idx for s in selected], j, lane, cfg)
            if hard and exceed:
                continue
            score = lam * rel_n - (1.0 - lam) * max_red - penalty
            if score > best_key:
                best_key = score
                best = Selection(idx=j, relevance=rel, final_score=score,
                                 diversity_gain=1.0 - max_red, penalties=exceed)
        if best is None:
            break
        selected.append(best)
        pool = [(j, r) for j, r in pool if j != best.idx]
    return selected


def intra_list_diversity(fs: FeatureSet, indices: list[int],
                         weights: dict[str, float] | None = None) -> float:
    """ILD = 1 − 平均两两冗余度，实验指标之一。"""
    if len(indices) < 2:
        return 0.0
    w = weights or dict(get(fs.cfg, "rerank.redundancy_weights", {}) or {})
    tot, cnt = 0.0, 0
    for a in range(len(indices)):
        for b in range(a + 1, len(indices)):
            tot += redundancy(fs, indices[a], indices[b], w)["total"]
            cnt += 1
    return 1.0 - tot / cnt if cnt else 0.0
