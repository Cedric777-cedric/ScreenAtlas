"""两栏推荐流水线：候选召回 -> 策略选择 -> 理由生成 -> 统一结果格式。

同时负责「提前计算并保存候选集合」：build_neighbor_index() 离线生成每个作品的
baseline / vector 候选池，在线按 exploration 动态做重排，兼顾展示速度与现场可调节。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import get, resolve_path
from ..contract import (LANES, LANE_CROSS, LANE_SAME, STRATEGY_BASELINE,
                        STRATEGY_LABELS, STRATEGY_VECTOR, Recommendation, Work)
from ..representation.features import FeatureSet, recall_candidates
from ..taxonomy import Taxonomy
from ..utils import timer, write_json
from .reason import build_reason
from .strategies import StrategyResult, get_strategy, strategy_label


class WorkNotFound(KeyError):
    pass


@dataclass
class RecommendOptions:
    strategy: str = "diverse"
    exploration: float = 0.5
    k: int = 8
    lanes: tuple[str, ...] = LANES
    pool: int | None = None
    include_debug: bool = False
    include_work_card: bool = True

    @classmethod
    def from_dict(cls, d: dict[str, Any], cfg: dict[str, Any]) -> "RecommendOptions":
        return cls(
            strategy=str(d.get("strategy") or "diverse"),
            exploration=float(d.get("exploration", get(cfg, "rerank.exploration", 0.5))),
            k=int(d.get("k") or get(cfg, "recall.per_lane_k", 8)),
            lanes=tuple(d.get("lanes") or LANES),
            pool=d.get("pool"),
            include_debug=bool(d.get("include_debug", False)),
        )


def category_rule(cfg: dict[str, Any], taxonomy: Taxonomy | None = None) -> dict[str, str]:
    fields = list(get(cfg, "category.same_fields", ["form", "presentation"]))
    names = {"form": "作品形态", "presentation": "表现形式", "primary_genre": "主内容类型"}
    desc = " + ".join(names.get(f, f) for f in fields)
    extra = ""
    if get(cfg, "category.cross_require_shared_dimension", False):
        extra = "，且至少共享一个维度"
    return {
        "same": f"同类 = {desc} 均相同（组合类别一致）",
        "cross": f"跨类 = 组合类别不同{extra}；按主题/内容关联度排序",
        "dimensions": "作品形态、表现形式、内容类型分开存储，不混用",
    }


def work_card(w: Work, fs: FeatureSet | None = None, short: int = 120) -> dict[str, Any]:
    syn = w.synopsis
    if len(syn) > short:
        syn = syn[:short].rstrip() + "…"
    return {
        "work_id": w.work_id,
        "title": w.title,
        "aliases": w.aliases,
        "category": w.display_category,
        "form": w.form,
        "presentation": w.presentation,
        "genres": w.genres,
        "keywords": w.keywords[:8],
        "year": w.year,
        "region": w.region,
        "rating": w.best_rating,
        "ratings": [r.__dict__ for r in w.ratings],
        "source": {"name": w.source.name, "url": w.source.url,
                   "source_id": w.source.source_id, "fetched_at": w.source.fetched_at},
        "synopsis_short": syn,
        "synopsis": w.synopsis,
        "people": w.people,
        "series": w.series,
        "poster_url": w.poster_url,
    }


def _candidate_pool(fs: FeatureSet, src_idx: int, base_strategy: str, lane: str,
                    opts: RecommendOptions, neighbor_index: dict | None,
                    cfg: dict[str, Any]) -> tuple[list[tuple[int, float]], str]:
    pool = int(opts.pool or get(cfg, "recall.candidate_pool", 120))
    if neighbor_index:
        entry = neighbor_index.get("data", {}).get(fs.works[src_idx].work_id, {})
        raw = entry.get(base_strategy, {}).get(lane)
        if raw is not None:
            out = []
            # 新格式存作品下标（更快更小）；兼容早期存 work_id 的索引文件
            for item in raw[:pool]:
                key, rel = item[0], item[1]
                j = key if isinstance(key, int) else fs.positions.get(key)
                if j is not None and 0 <= j < fs.size:
                    out.append((j, float(rel)))
            return out, "neighbor_index"
    return recall_candidates(fs, src_idx, base_strategy, lane, pool=pool, cfg=cfg), "realtime"


def recommend_one(fs: FeatureSet, work_id: str, opts: RecommendOptions,
                  cfg: dict[str, Any] | None = None,
                  taxonomy: Taxonomy | None = None,
                  neighbor_index: dict | None = None) -> dict[str, Any]:
    cfg = cfg or fs.cfg
    src_idx = fs.positions.get(work_id) or fs.positions.get(str(work_id))
    if src_idx is None:
        raise WorkNotFound(f"找不到作品 ID: {work_id}")
    strategy = get_strategy(opts.strategy)
    base_strategy = STRATEGY_BASELINE if opts.strategy == STRATEGY_BASELINE else STRATEGY_VECTOR
    src = fs.works[src_idx]
    rules = category_rule(cfg, taxonomy)
    result: dict[str, Any] = {
        "work_id": work_id,
        "title": src.title,
        "category": src.display_category,
        "strategy": opts.strategy,
        "strategy_label": STRATEGY_LABELS.get(opts.strategy, strategy.label),
        "exploration": float(opts.exploration),
        "lanes": {},
        "rules": rules,
        "notices": [],
        "meta": {},
    }
    sources: set[str] = set()
    picked: StrategyResult | None = None
    with timer() as t:
        for lane in opts.lanes:
            if lane not in LANES:
                continue
            cands, src_kind = _candidate_pool(fs, src_idx, base_strategy, lane,
                                              opts, neighbor_index, cfg)
            sources.add(src_kind)
            picked: StrategyResult = strategy.select(
                fs, src_idx, cands, opts.k, opts.exploration, lane, cfg)
            items: list[dict[str, Any]] = []
            for rank, sel in enumerate(picked.selections, start=1):
                cand = fs.works[sel.idx]
                reason, ev, detail = build_reason(
                    fs, src_idx, sel.idx, lane, sel.relevance, cfg,
                    # 第一条没有「已选作品」可比，不附加多样性说明
                    diversity_gain=(sel.diversity_gain
                                    if opts.strategy == "diverse" and rank > 1 else 0.0),
                    exploration=(opts.exploration if opts.strategy == "diverse" else 0.0))
                rec = Recommendation(
                    work_id=cand.work_id,
                    title=cand.title,
                    score=round(sel.final_score, 6),
                    reason=reason,
                    lane=lane,
                    rank=rank,
                    relevance=round(sel.relevance, 6),
                    diversity_gain=round(sel.diversity_gain, 6),
                    category=cand.display_category,
                    evidence=ev,
                    work=work_card(cand, fs) if opts.include_work_card else {},
                    debug={
                        "final_score": round(sel.final_score, 6),
                        "penalties": sel.penalties,
                        "reason_detail": detail,
                    } if opts.include_debug else {"reason_detail": detail},
                )
                items.append(rec.to_dict())
            label = "同类推荐" if lane == LANE_SAME else "跨类推荐"
            result["lanes"][lane] = {
                "label": label,
                "rule": rules["same" if lane == LANE_SAME else "cross"],
                "count": len(items),
                "candidate_pool_size": len(cands),
                "items": items,
            }
            if len(cands) == 0:
                result["notices"].append(
                    f"{label}：当前数据集中没有符合条件的候选作品，请更换作品或扩充数据。")
            elif len(items) < opts.k:
                result["notices"].append(
                    f"{label}：候选仅 {len(items)} 部（请求 {opts.k} 部），已按实际数量返回。")
    result["meta"] = {
        "backend": fs.backend_name,
        "dense_vectors": fs.dense,
        "candidate_source": "+".join(sorted(sources)) or "none",
        "elapsed_ms": t.get("ms", 0.0),
        "lambda": picked.lambda_value if picked else None,
        "strategy_notes": picked.notes if picked else "",
        "n_works": fs.size,
        "data_fingerprint": fs.data_fingerprint,
    }
    return result


# ---------------------------------------------------------------------------
# 候选池预计算与持久化
# ---------------------------------------------------------------------------
def build_neighbor_index(fs: FeatureSet, cfg: dict[str, Any] | None = None,
                         strategies: tuple[str, ...] = (STRATEGY_BASELINE, STRATEGY_VECTOR),
                         progress_every: int = 0) -> dict[str, Any]:
    cfg = cfg or fs.cfg
    pool = int(get(cfg, "recall.candidate_pool", 120))
    data: dict[str, Any] = {}
    for i, w in enumerate(fs.works):
        per_work: dict[str, Any] = {}
        for s in strategies:
            per_work[s] = {}
            for lane in LANES:
                cands = recall_candidates(fs, i, s, lane, pool=pool, cfg=cfg)
                per_work[s][lane] = [[j, round(rel, 4)] for j, rel in cands]
        data[w.work_id] = per_work
        if progress_every and (i + 1) % progress_every == 0:
            print(f"  已预计算候选 {i + 1}/{fs.size}", flush=True)
    return {
        "meta": {
            "n_works": fs.size,
            "strategies": list(strategies),
            "lanes": list(LANES),
            "pool": pool,
            "encoding": "index",
            "backend": fs.backend_name,
            "data_fingerprint": fs.data_fingerprint,
            "built_at": fs.built_at,
        },
        "data": data,
    }


def save_neighbor_index(index: dict[str, Any], cfg: dict[str, Any]) -> Path:
    out = resolve_path(cfg, get(cfg, "paths.artifacts", "artifacts")) / "neighbors.json"
    # 4000 部 × 4 组候选约 160 万条，紧凑写入避免百 MB 级缩进开销
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(index, f, ensure_ascii=False, separators=(",", ":"))
    return out


def load_neighbor_index(cfg: dict[str, Any]) -> dict[str, Any] | None:
    p = resolve_path(cfg, get(cfg, "paths.artifacts", "artifacts")) / "neighbors.json"
    if not p.exists():
        return None
    try:
        with p.open("r", encoding="utf-8") as f:
            idx = json.load(f)
        if idx.get("meta", {}).get("data_fingerprint") != load_features_fingerprint(cfg):
            return None  # 数据换了，索引失效，自动走实时召回
        return idx
    except Exception:
        return None


def load_features_fingerprint(cfg: dict[str, Any]) -> str:
    p = resolve_path(cfg, get(cfg, "paths.artifacts", "artifacts")) / "feature_meta.json"
    if not p.exists():
        return ""
    try:
        with p.open("r", encoding="utf-8") as f:
            return json.load(f).get("data_fingerprint", "")
    except Exception:
        return ""
