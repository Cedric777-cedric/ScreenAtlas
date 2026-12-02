"""文本向量后端（可拓展点）。

统一约定：每个后端把一部作品映射成一个向量，稀疏用 dict[str,float]，稠密用 list[float]。
上层只通过 similarity() 打分，因此换后端不影响召回/重排/理由/实验任何一行代码。

内置后端：
  concept      零依赖。TF-IDF + 概念词典 + 语料共现扩展，让「人工智能」与「仿生人」这类
               措辞不同但主题相关的作品被拉近（对应任务书「内容推荐」阶段）。
  lsa          可选 numpy。对 TF-IDF 矩阵做截断 SVD 的 subspace iteration，得到低维潜在语义向量。
  external     OpenAI 兼容 /v1/embeddings 接口，标准库 urllib，自带本地缓存。
  transformer  可选 sentence-transformers 本地模型。
注册新后端：register_backend("my_backend", MyBackend)
"""
from __future__ import annotations

import math
import os
from abc import ABC, abstractmethod
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import combinations
from typing import Any

from ..config import get
from ..contract import Work
from ..text import TextContext
from ..utils import cosine_dense, cosine_sparse, stable_hash, try_import, write_json
from .tfidf import TfidfModel


class BackendUnavailable(RuntimeError):
    """后端依赖缺失或远程调用失败，由上层自动降级到零依赖后端。"""


@dataclass
class EmbeddingResult:
    vectors: list[Any]
    name: str
    dense: bool = False
    term_neighbors: dict[str, list[tuple[str, float]]] = field(default_factory=dict)
    notes: str = ""


def similarity(a: Any, b: Any, dense: bool = False) -> float:
    if dense:
        return cosine_dense(a, b)
    return cosine_sparse(a, b)


class EmbeddingBackend(ABC):
    name = "base"
    dense = False

    @abstractmethod
    def build(self, works: list[Work], documents: list[dict[str, float]],
              tfidf: TfidfModel, ctx: TextContext, cfg: dict[str, Any]) -> EmbeddingResult:
        ...


class ConceptExpansionBackend(EmbeddingBackend):
    """默认后端：语义增强的稀疏文本向量。

    两个来源的「语义」：
    1) 人工可解释的概念词典（config/taxonomy.json 的 concept_aliases）；
    2) 从语料自动学习的词-词共现邻居：经常出现在同一批作品里的词互为语义邻居，
       据此对文档向量做一阶平滑，使措辞不同但内容相关的作品产生非零相似度。
    """

    name = "concept"
    dense = False

    def build(self, works, documents, tfidf, ctx, cfg):
        base = [tfidf.transform(d) for d in documents]
        alpha = float(get(cfg, "representation.expansion_alpha", 0.35))
        k = int(get(cfg, "representation.expansion_neighbors", 4))
        top_terms = int(get(cfg, "representation.expansion_top_terms", 30))
        neighbors = self._learn_neighbors(base, k, top_terms)
        expanded: list[dict[str, float]] = []
        for vec in base:
            out: dict[str, float] = defaultdict(float)
            for term, w in vec.items():
                out[term] += w
                for nb, s in neighbors.get(term, []):
                    out[nb] += w * s * alpha
            norm = math.sqrt(sum(v * v for v in out.values()))
            expanded.append({t: v / norm for t, v in out.items()} if norm else {})
        return EmbeddingResult(
            vectors=expanded, name=self.name, dense=False,
            term_neighbors=neighbors,
            notes="TF-IDF + 概念词典 + 语料共现一阶扩展；零第三方依赖，向量可解释、可追溯。",
        )

    @staticmethod
    def _learn_neighbors(vectors: list[dict[str, float]], k: int,
                         top_terms: int) -> dict[str, list[tuple[str, float]]]:
        cooc: dict[str, Counter[str]] = defaultdict(Counter)
        freq: Counter[str] = Counter()
        for vec in vectors:
            if not vec:
                continue
            top = sorted(vec.items(), key=lambda x: -x[1])[:top_terms]
            for (a, wa), (b, wb) in combinations(top, 2):
                v = math.sqrt(wa * wb)
                cooc[a][b] += v
                cooc[b][a] += v
            for t, _ in top:
                freq[t] += 1
        out: dict[str, list[tuple[str, float]]] = {}
        for a, counter in cooc.items():
            scored = []
            for b, c in counter.items():
                if b == a:
                    continue
                denom = math.sqrt(freq[a] * freq[b]) or 1.0
                s = c / denom
                if s > 1e-6:
                    scored.append((b, s))
            scored.sort(key=lambda x: -x[1])
            if scored:
                mx = scored[0][1] or 1.0
                out[a] = [(b, s / mx) for b, s in scored[:k]]
        return out


class LsaBackend(EmbeddingBackend):
    """可选后端：真·潜在语义分析（截断 SVD）。需要 numpy，缺失时自动降级。"""

    name = "lsa"
    dense = True

    def build(self, works, documents, tfidf, ctx, cfg):
        np = try_import("numpy")
        if np is None:
            raise BackendUnavailable("lsa 后端需要 numpy（pip install numpy），已自动降级")
        base = [tfidf.transform(d) for d in documents]
        n = len(base)
        terms = tfidf.vocab
        m = len(terms)
        if n < 3 or m < 3:
            raise BackendUnavailable("语料过小，无法做 LSA，已自动降级")
        idx = tfidf.vocab_index
        X = np.zeros((n, m), dtype=np.float32)
        for i, vec in enumerate(base):
            for t, w in vec.items():
                j = idx.get(t)
                if j is not None:
                    X[i, j] = w
        dim = min(int(get(cfg, "representation.lsa_dim", 64)), min(n, m) - 1)
        iters = int(get(cfg, "representation.lsa_iterations", 16))
        seed = int(get(cfg, "representation.lsa_seed", 42))
        rng = np.random.default_rng(seed)
        # 在较小一侧构造 Gram 矩阵，subspace iteration 求前 dim 个特征向量
        if n <= m:
            G = X @ X.T
            U = rng.standard_normal((n, dim)).astype(np.float32)
        else:
            G = X.T @ X
            U = rng.standard_normal((m, dim)).astype(np.float32)
        for _ in range(max(1, iters)):
            U = G @ U
            Q, _ = np.linalg.qr(U)
            U = Q.astype(np.float32)
        lam = np.maximum(np.einsum("ij,ij->j", U, G @ U), 1e-6)
        scale = np.sqrt(lam)
        if n <= m:
            doc_mat = U * scale
        else:
            doc_mat = (X @ U) * scale
        # L2 归一化，使余弦相似度等价于点积
        norms = np.linalg.norm(doc_mat, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        doc_mat = doc_mat / norms
        return EmbeddingResult(
            vectors=[row.tolist() for row in doc_mat], name=self.name, dense=True,
            notes=f"TF-IDF 截断 SVD（dim={dim}, iters={iters}），numpy 加速。",
        )


def _embed_texts(works: list[Work]) -> list[str]:
    """给外部模型用的文本：简介为主，补上类型与关键词，控制长度。"""
    out = []
    for w in works:
        parts = [w.title, " ".join(w.genres), " ".join(w.keywords), w.synopsis[:600]]
        out.append("。".join(p for p in parts if p))
    return out


class ExternalEmbeddingBackend(EmbeddingBackend):
    """可选后端：任意 OpenAI 兼容的 embedding HTTP 接口。"""

    name = "external"
    dense = True

    def build(self, works, documents, tfidf, ctx, cfg):
        import json
        import urllib.error
        import urllib.request

        ext = get(cfg, "representation.external", {}) or {}
        provider = ext.get("provider", "none")
        if provider in ("none", "", None):
            raise BackendUnavailable("未配置 external embedding provider，已自动降级")
        endpoint = ext.get("endpoint") or "https://api.openai.com/v1/embeddings"
        model = ext.get("model", "text-embedding-3-small")
        key = os.environ.get(ext.get("api_key_env", "RECSYS_EMBEDDING_KEY"), "")
        batch = int(ext.get("batch_size", 32))
        texts = _embed_texts(works)
        cache_path = get(cfg, "paths.artifacts", "artifacts")
        from ..config import resolve_path
        cache_file = resolve_path(cfg, str(cache_path)) / "embedding_cache.json"
        cache: dict[str, list[float]] = {}
        if cache_file.exists():
            try:
                cache = json.loads(cache_file.read_text(encoding="utf-8"))
            except Exception:
                cache = {}
        missing = [t for t in texts if stable_hash(model, t) not in cache]
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        for i in range(0, len(missing), batch):
            chunk = missing[i:i + batch]
            payload = json.dumps({"model": model, "input": chunk}).encode("utf-8")
            req = urllib.request.Request(endpoint, data=payload, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                items = sorted(data.get("data", []), key=lambda x: x.get("index", 0))
                if len(items) != len(chunk):
                    raise BackendUnavailable("embedding 返回条数不匹配，已自动降级")
                for t, item in zip(chunk, items):
                    cache[stable_hash(model, t)] = item["embedding"]
            except Exception as exc:
                raise BackendUnavailable(f"embedding 接口调用失败: {exc}，已自动降级") from exc
        write_json(cache_file, cache)
        vectors = [cache.get(stable_hash(model, t), []) for t in texts]
        dim = len(vectors[0]) if vectors and vectors[0] else 0
        if dim == 0 or any(len(v) != dim for v in vectors):
            raise BackendUnavailable("embedding 向量维度异常，已自动降级")
        return EmbeddingResult(vectors=vectors, name=self.name, dense=True,
                               notes=f"外部 embedding：{provider}/{model}，dim={dim}，结果已缓存。")


class TransformerBackend(EmbeddingBackend):
    """可选后端：本地 sentence-transformers 模型（无需联网/密钥）。"""

    name = "transformer"
    dense = True

    def build(self, works, documents, tfidf, ctx, cfg):
        mod = try_import("sentence_transformers")
        if mod is None:
            raise BackendUnavailable("需要 sentence-transformers，已自动降级")
        model_name = get(cfg, "representation.external.model", "") or "all-MiniLM-L6-v2"
        try:
            model = mod.SentenceTransformer(model_name)
            arr = model.encode(_embed_texts(works), normalize_embeddings=True,
                               show_progress_bar=False, batch_size=32)
            return EmbeddingResult(vectors=[a.tolist() for a in arr], name=self.name,
                                   dense=True, notes=f"本地句向量模型 {model_name}。")
        except Exception as exc:
            raise BackendUnavailable(f"句向量模型加载失败: {exc}，已自动降级") from exc


BACKENDS: dict[str, type[EmbeddingBackend]] = {
    ConceptExpansionBackend.name: ConceptExpansionBackend,
    LsaBackend.name: LsaBackend,
    ExternalEmbeddingBackend.name: ExternalEmbeddingBackend,
    TransformerBackend.name: TransformerBackend,
}


def register_backend(name: str, cls: type[EmbeddingBackend]) -> None:
    """可拓展点：注册自定义向量后端，然后在 config.representation.backend 里选择。"""
    BACKENDS[name] = cls


def build_backend(works, documents, tfidf, ctx, cfg) -> tuple[EmbeddingResult, list[str]]:
    """构建向量；首选后端不可用时自动降级到 concept，并返回降级说明。"""
    notes: list[str] = []
    name = get(cfg, "representation.backend", "concept")
    cls = BACKENDS.get(name)
    if cls is None:
        notes.append(f"未知向量后端 {name}，已降级为 concept")
        cls = ConceptExpansionBackend
    order = [cls] + ([ConceptExpansionBackend] if cls is not ConceptExpansionBackend else [])
    last_error = ""
    for candidate in order:
        try:
            result = candidate().build(works, documents, tfidf, ctx, cfg)
            if result.name != name:
                notes.append(f"向量后端 {name} 不可用，已降级为 {result.name}")
            notes.append(result.notes)
            return result, notes
        except BackendUnavailable as exc:
            last_error = str(exc)
            notes.append(last_error)
        except Exception as exc:
            last_error = f"向量后端 {candidate.name} 出错: {type(exc).__name__}: {exc}"
            notes.append(last_error)
    raise RuntimeError("所有向量后端均失败: " + last_error)
