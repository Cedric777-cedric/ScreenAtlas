"""TF-IDF 与倒排索引。纯标准库，支持 2000-5000 部作品的离线预计算。"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any

from ..config import get
from ..utils import cosine_sparse


class TfidfModel:
    """加权词袋 -> L2 归一化的稀疏 TF-IDF 向量。"""

    def __init__(self, cfg: dict[str, Any]):
        self.min_df = int(get(cfg, "representation.min_df", 1))
        self.max_df_ratio = float(get(cfg, "representation.max_df_ratio", 0.85))
        self.sublinear = bool(get(cfg, "representation.sublinear_tf", True))
        self.max_features = int(get(cfg, "text.max_features", 30000))
        self.idf: dict[str, float] = {}
        self.df: dict[str, int] = {}
        self.vocab: list[str] = []
        self.vocab_index: dict[str, int] = {}
        self.n_docs = 0

    def fit(self, documents: list[dict[str, float]]) -> list[dict[str, float]]:
        n = len(documents)
        self.n_docs = n
        df: Counter[str] = Counter()
        for doc in documents:
            df.update(doc.keys())
        max_df = max(1, int(n * self.max_df_ratio))
        terms = [t for t, c in df.items() if c >= self.min_df and c <= max_df]
        if len(terms) > self.max_features:
            terms.sort(key=lambda t: (-df[t], t))
            terms = terms[:self.max_features]
        self.vocab = sorted(terms)
        self.vocab_index = {t: i for i, t in enumerate(self.vocab)}
        self.df = {t: df[t] for t in terms}
        self.idf = {t: math.log((1 + n) / (1 + df[t])) + 1.0 for t in terms}
        return [self.transform(doc) for doc in documents]

    def transform(self, doc: dict[str, float]) -> dict[str, float]:
        vec: dict[str, float] = {}
        for term, raw in doc.items():
            if term not in self.idf:
                continue
            tf = (1.0 + math.log(raw)) if (self.sublinear and raw > 0) else raw
            if tf > 0:
                vec[term] = tf * self.idf[term]
        norm = math.sqrt(sum(v * v for v in vec.values()))
        if norm:
            vec = {t: v / norm for t, v in vec.items()}
        return vec

    def keywords(self, doc: dict[str, float], top_n: int = 10) -> list[tuple[str, float]]:
        return sorted(self.transform(doc).items(), key=lambda x: -x[1])[:top_n]


def build_inverted(vectors: list[dict[str, float]],
                   max_postings: int = 0) -> dict[str, list[tuple[int, float]]]:
    """词项 -> [(作品下标, 权重)]。用于稀疏召回，避免 N² 全量两两计算。"""
    inv: dict[str, list[tuple[int, float]]] = defaultdict(list)
    for i, vec in enumerate(vectors):
        for term, w in vec.items():
            if w > 0:
                inv[term].append((i, w))
    if max_postings:
        for term in inv:
            if len(inv[term]) > max_postings:
                inv[term] = sorted(inv[term], key=lambda x: -x[1])[:max_postings]
    return dict(inv)


def recall_by_inverted(inverted: dict[str, list[tuple[int, float]]],
                       query: dict[str, float],
                       limit: int = 500,
                       min_shared: int = 1) -> list[tuple[int, float]]:
    """按共享词项累加粗排分，返回 limit 个候选下标。"""
    accum: dict[int, float] = defaultdict(float)
    shared: Counter[int] = Counter()
    for term, w in query.items():
        posting = inverted.get(term)
        if not posting:
            continue
        for j, wj in posting:
            accum[j] += w * wj
            shared[j] += 1
    cands = [(j, s) for j, s in accum.items() if shared[j] >= min_shared]
    cands.sort(key=lambda x: -x[1])
    return cands[:limit]


def sparse_similarity_matrix_rows(vectors: list[dict[str, float]],
                                  query_idx: int,
                                  candidates: list[int]) -> list[tuple[int, float]]:
    out = []
    q = vectors[query_idx]
    for j in candidates:
        out.append((j, cosine_sparse(q, vectors[j])))
    return out


def tag_idf(tag_docs: list[dict[str, float]]) -> dict[str, float]:
    n = max(1, len(tag_docs))
    df: Counter[str] = Counter()
    for d in tag_docs:
        df.update(d.keys())
    return {t: math.log((1 + n) / (1 + c)) + 1.0 for t, c in df.items()}
