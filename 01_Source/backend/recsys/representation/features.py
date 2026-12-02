"""特征集：离线预计算 + 持久化 + 两栏候选召回。

「为每部作品建立特征，提前计算并保存，减少展示时的等待」——
本模块一次性生成全部作品的特征/向量/倒排索引/类别桶，落盘为 artifacts/features.pkl；
在线服务只加载文件并按作品 ID 取候选，单次推荐在毫秒级。
"""
from __future__ import annotations

import pickle
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import get, resolve_path
from ..contract import Work
from ..taxonomy import Taxonomy
from ..text import (TextContext, build_document, build_tag_vector,
                    build_tokenizer, extract_synopsis_keywords, field_texts)
from ..utils import cosine_sparse, ensure_dir, fingerprint, norm_text, normalize_key, write_json
from .backends import build_backend, similarity
from .tfidf import TfidfModel, build_inverted, recall_by_inverted, tag_idf


@dataclass
class FeatureSet:
    works: list[Work]
    documents: list[dict[str, float]]
    tfidf_vectors: list[dict[str, float]]
    tag_vectors: list[dict[str, float]]
    vectors: list[Any]
    dense: bool
    backend_name: str
    notes: list[str]
    idf: dict[str, float]
    tag_idf: dict[str, float]
    vocab: list[str]
    text_inverted: dict[str, list[tuple[int, float]]]
    tag_inverted: dict[str, list[tuple[int, float]]]
    recall_query_vectors: list[dict[str, float]]
    concept_of: dict[str, list[str]]
    synopsis_keywords: dict[str, list[str]]
    category_of: dict[str, tuple[str, ...]]
    category_buckets: dict[str, list[int]]
    term_neighbors: dict[str, list[tuple[str, float]]]
    cfg: dict[str, Any]
    taxonomy_raw: dict[str, Any]
    data_fingerprint: str
    built_at: str

    # 运行时索引（不参与比较，可随时重建）
    positions: dict[str, int] = field(default_factory=dict)
    by_id: dict[str, Work] = field(default_factory=dict)
    title_keys: dict[str, str] = field(default_factory=dict)

    def __post_init__(self):
        self.reindex()

    def reindex(self) -> None:
        self.positions = {w.work_id: i for i, w in enumerate(self.works)}
        self.by_id = {w.work_id: w for w in self.works}
        self.title_keys = {w.work_id: normalize_key(w.title) for w in self.works}
        # 供「单信号校正」使用的集合视图（只在内存里，不落盘）
        self.genre_set_of = [frozenset(normalize_key(g) for g in w.genres) for w in self.works]
        self.concept_set_of = [frozenset(self.concept_of.get(w.work_id, [])) for w in self.works]
        self.keyword_set_of = [frozenset(normalize_key(k) for k in w.keywords) for w in self.works]
        self.people_set_of = [frozenset(normalize_key(p) for names in w.people.values()
                                        for p in names) for w in self.works]
        self.series_key_of = [normalize_key(w.series) for w in self.works]

    @property
    def size(self) -> int:
        return len(self.works)


def build_features(works: list[Work], cfg: dict[str, Any], taxonomy: Taxonomy,
                   source_path: str | Path | None = None) -> FeatureSet:
    if not works:
        raise ValueError("作品列表为空，无法构建特征。请检查数据源路径与格式。")
    tokenizer = build_tokenizer(cfg)
    concept_of: dict[str, list[str]] = {}
    for w in works:
        concept_of[w.work_id] = taxonomy.concept_hits(" ".join(t for _, t in field_texts(w)))
    ctx = TextContext(taxonomy=taxonomy, tokenizer=tokenizer, cfg=cfg, concept_of=concept_of)

    documents = [build_document(w, ctx) for w in works]
    tfidf = TfidfModel(cfg)
    tfidf_vectors = tfidf.fit(documents)
    ctx.idf = tfidf.idf

    syn_kw: dict[str, list[str]] = {}
    for w in works:
        syn_kw[w.work_id] = extract_synopsis_keywords(
            w, ctx, int(get(cfg, "text.synopsis_keywords", 12)))

    # 离散标签向量：先统计 IDF，再按 IDF 加权重建
    raw_tags = [build_tag_vector(w, ctx, syn_kw[w.work_id]) for w in works]
    ctx.tag_idf = tag_idf(raw_tags)
    tag_vectors: list[dict[str, float]] = []
    for w, raw in zip(works, raw_tags):
        v = build_tag_vector(w, ctx, syn_kw[w.work_id])
        n = sum(x * x for x in v.values()) ** 0.5
        tag_vectors.append({k: x / n for k, x in v.items()} if n else {})

    max_postings = int(get(cfg, "representation.max_postings", 400))
    embedding, notes = build_backend(works, documents, tfidf, ctx, cfg)
    if embedding.dense:
        recall_query = tfidf_vectors
        text_inverted = build_inverted(tfidf_vectors, max_postings=max_postings)
    else:
        recall_query = embedding.vectors
        text_inverted = build_inverted(embedding.vectors, max_postings=max_postings)
    tag_inverted = build_inverted(tag_vectors, max_postings=max_postings)

    same_fields = list(get(cfg, "category.same_fields", ["form", "presentation"]))
    category_of = {w.work_id: taxonomy.category_key(w, same_fields) for w in works}
    buckets: dict[str, list[int]] = defaultdict(list)
    for i, w in enumerate(works):
        buckets["|".join(category_of[w.work_id])].append(i)

    return FeatureSet(
        works=works, documents=documents, tfidf_vectors=tfidf_vectors,
        tag_vectors=tag_vectors, vectors=embedding.vectors, dense=embedding.dense,
        backend_name=embedding.name, notes=notes,
        idf=tfidf.idf, tag_idf=ctx.tag_idf or {}, vocab=tfidf.vocab,
        text_inverted=text_inverted, tag_inverted=tag_inverted,
        recall_query_vectors=recall_query,
        concept_of=concept_of, synopsis_keywords=syn_kw,
        category_of=category_of, category_buckets=dict(buckets),
        term_neighbors=embedding.term_neighbors,
        cfg=cfg, taxonomy_raw=taxonomy.raw,
        data_fingerprint=fingerprint(source_path) if source_path else "memory",
        built_at=datetime.now().isoformat(timespec="seconds"),
    )


# ---------------------------------------------------------------------------
# 持久化
# ---------------------------------------------------------------------------
def artifact_dir(cfg: dict[str, Any]) -> Path:
    return ensure_dir(resolve_path(cfg, get(cfg, "paths.artifacts", "artifacts")))


def save_features(fs: FeatureSet, cfg: dict[str, Any]) -> dict[str, str]:
    out = artifact_dir(cfg)
    paths = {
        "features": str(out / "features.pkl"),
        "works": str(out / "works.json"),
        "meta": str(out / "feature_meta.json"),
        "validation": str(out / "validation_report.json"),
    }
    with open(paths["features"], "wb") as f:
        pickle.dump(fs, f, protocol=pickle.HIGHEST_PROTOCOL)
    write_json(paths["works"], [w.to_dict() for w in fs.works])
    dist = Counter("|".join(fs.category_of[w.work_id]) for w in fs.works)
    write_json(paths["meta"], {
        "built_at": fs.built_at,
        "n_works": fs.size,
        "backend": fs.backend_name,
        "dense": fs.dense,
        "notes": fs.notes,
        "vocab_size": len(fs.vocab),
        "avg_document_terms": round(sum(len(d) for d in fs.documents) / max(1, fs.size), 1),
        "category_distribution": dict(dist.most_common()),
        "data_fingerprint": fs.data_fingerprint,
        "config": cfg,
    })
    return paths


def load_features(cfg: dict[str, Any]) -> FeatureSet:
    p = artifact_dir(cfg) / "features.pkl"
    if not p.exists():
        raise FileNotFoundError(
            f"尚未找到特征文件 {p}。请先运行: python -m recsys build --data <你的数据文件>")
    with p.open("rb") as f:
        fs: FeatureSet = pickle.load(f)
    fs.reindex()
    return fs


# ---------------------------------------------------------------------------
# 候选召回（离线/在线共用）
# ---------------------------------------------------------------------------
def lane_allowed(fs: FeatureSet, src_idx: int, cand_idx: int, lane: str,
                 cfg: dict[str, Any]) -> bool:
    if src_idx == cand_idx:
        return False
    a = fs.category_of[fs.works[src_idx].work_id]
    b = fs.category_of[fs.works[cand_idx].work_id]
    if lane == "same":
        return a == b
    if a == b:
        return False
    if get(cfg, "category.cross_require_shared_dimension", False):
        return any(x == y for x, y in zip(a, b))
    return True


def corroboration_factor(fs: FeatureSet, src_idx: int, cand_idx: int,
                         cfg: dict[str, Any] | None = None) -> float:
    """「单信号校正」：只有一个共享关键词、且没有题材/概念/主创/系列印证时打折。

    真实数据里的关键词是英文原始词，存在一词多义（如 Breaking Bad 的 chemistry
    指化学，约会类节目指两人火花）。这类孤证不应让候选排到第一，因此在相关度上
    乘一个小于 1 的系数；证据链本身仍保留该关键词，可逐条追溯。
    """
    cfg = cfg or fs.cfg
    single = float(get(cfg, "recall.single_signal_penalty", 0.6))
    weak = float(get(cfg, "recall.weak_signal_penalty", 1.0))
    if single >= 1.0 and weak >= 1.0:
        return 1.0
    corroborated = (
        bool(fs.genre_set_of[src_idx] & fs.genre_set_of[cand_idx])
        or bool(fs.concept_set_of[src_idx] & fs.concept_set_of[cand_idx])
        or bool(fs.people_set_of[src_idx] & fs.people_set_of[cand_idx])
        or (fs.series_key_of[src_idx] and fs.series_key_of[src_idx] == fs.series_key_of[cand_idx])
    )
    if corroborated:
        return 1.0
    n_kw = len(fs.keyword_set_of[src_idx] & fs.keyword_set_of[cand_idx])
    if n_kw >= 2:
        return weak
    if n_kw == 1:
        return single
    return 1.0


def recall_candidates(fs: FeatureSet, src_idx: int, strategy: str, lane: str,
                      pool: int = 120, broad_limit: int | None = None,
                      cfg: dict[str, Any] | None = None) -> list[tuple[int, float]]:
    """返回 (作品下标, 相关度) 列表，已按相关度降序、按栏过滤、去掉自身与同名重复。

    baseline 用标签倒排 + 标签向量精排；
    vector / diverse 用文本倒排召回 + 语义向量精排。
    稠密语义向量没有倒排，因此召回阶段用 TF-IDF 倒排，精排阶段仍用语义向量。
    """
    cfg = cfg or fs.cfg
    if strategy == "baseline":
        inverted, query, score_vecs, dense = (
            fs.tag_inverted, fs.tag_vectors[src_idx], fs.tag_vectors, False)
    else:
        inverted, query, score_vecs, dense = (
            fs.text_inverted, fs.recall_query_vectors[src_idx], fs.vectors, fs.dense)

    rough = recall_by_inverted(inverted, query,
                               limit=int(broad_limit or get(cfg, "recall.broad_limit", 800)))
    scored: list[tuple[int, float]] = []
    src_title = fs.title_keys.get(fs.works[src_idx].work_id, "")
    exclude_dup = bool(get(cfg, "recall.exclude_duplicate_titles", True))
    min_score = float(get(cfg, "recall.min_score", 0.0))
    seen_titles: set[str] = set()
    for j, _ in rough:
        if not lane_allowed(fs, src_idx, j, lane, cfg):
            continue
        tj = fs.title_keys.get(fs.works[j].work_id, "")
        if exclude_dup and tj and (tj == src_title or tj in seen_titles):
            continue
        s = similarity(score_vecs[src_idx], score_vecs[j], dense)
        if s <= min_score:
            continue
        s *= corroboration_factor(fs, src_idx, j, cfg)
        if s <= 0:
            continue
        scored.append((j, s))
        if tj:
            seen_titles.add(tj)
    scored.sort(key=lambda x: (-x[1], fs.works[x[0]].work_id))
    return scored[:pool]
