"""门面 API：C 同学（网站）与实验脚本唯一的调用入口。

    from recsys import RecommendationService
    svc = RecommendationService()                 # 自动加载/构建 artifacts
    svc.search("千与千寻")
    svc.recommend("w_xxx", strategy="diverse", exploration=0.7)

所有返回都是纯 dict/list（可直接 json.dumps），不暴露内部对象。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .config import get, load_config, resolve_path
from .contract import (LANES, STRATEGIES, STRATEGY_LABELS, Work)
from .datasource import ValidationReport, load_records, normalize_records
from .feedback import FeedbackStore
from .recommend import (RecommendOptions, WorkNotFound, build_neighbor_index,
                        category_rule, load_neighbor_index, recommend_one,
                        save_neighbor_index, work_card)
from .recommend.reason import build_reason
from .representation import (FeatureSet, build_features, load_features,
                             save_features)
from .taxonomy import Taxonomy
from .utils import ensure_dir, normalize_key, write_json


def _bigrams(s: str) -> set[str]:
    k = normalize_key(s)
    if len(k) < 2:
        return {k} if k else set()
    return {k[i:i + 2] for i in range(len(k) - 1)}


class RecommendationService:
    def __init__(self, cfg: dict[str, Any] | None = None, *,
                 config_file: str | Path | None = None,
                 overrides: list[str] | None = None,
                 taxonomy_path: str | Path | None = None,
                 auto_build: bool = True):
        self.cfg = cfg or load_config(config_file, overrides)
        self.taxonomy = Taxonomy(taxonomy_path)
        self.feedback = FeedbackStore(self.cfg)
        self.neighbor_index: dict[str, Any] | None = None
        self.build_notes: list[str] = []
        try:
            self.fs = load_features(self.cfg)
        except FileNotFoundError:
            if not auto_build:
                raise
            self._auto_build()
        self.neighbor_index = load_neighbor_index(self.cfg)
        # 启用 LLM 润色时，把客户端导入与缓存读取放到服务初始化阶段，
        # 避免首个请求承担约 100ms 的一次性冷启动开销（热路径仍需 <40ms）。
        if str(get(self.cfg, "reason.polish_provider", "none")) == "llm":
            try:
                from .recommend.polish import ensure_installed
                _ = ensure_installed(self.cfg).client.cache
            except Exception:
                pass  # 预加载失败不影响推荐，后续逐条自动降级模板

    # ------------------------------------------------------------------
    # 构建（离线，一次）
    # ------------------------------------------------------------------
    def _auto_build(self) -> None:
        data_path = resolve_path(self.cfg, get(self.cfg, "data.path", "data/sample/works.csv"))
        self.build_notes.append(f"未找到预计算特征，自动从 {data_path} 构建")
        self.build(data_path=data_path, cfg=self.cfg, taxonomy=self.taxonomy)
        self.fs = load_features(self.cfg)

    @classmethod
    def build(cls, *, data_path: str | Path | None = None,
              records: list[dict[str, Any]] | None = None,
              cfg: dict[str, Any] | None = None,
              config_file: str | Path | None = None,
              overrides: list[str] | None = None,
              taxonomy_path: str | Path | None = None,
              with_neighbors: bool = True,
              verbose: bool = True) -> dict[str, Any]:
        """从 A 的数据构建全部离线产物。返回 manifest（含校验报告摘要）。"""
        cfg = cfg or load_config(config_file, overrides)
        taxonomy = Taxonomy(taxonomy_path)
        path = resolve_path(cfg, data_path or get(cfg, "data.path", "data/sample/works.csv"))
        raw, source_desc = load_records(
            path if records is None else None, records,
            fmt=get(cfg, "data.format", "auto"),
            encoding=get(cfg, "data.encoding", "utf-8-sig"),
            table=get(cfg, "data.table", "works"),
            query=get(cfg, "data.query", ""))
        if verbose:
            print(f"[1/4] 读取 {source_desc}: {len(raw)} 条记录")
        works, report = normalize_records(raw, taxonomy, cfg, source_path=path)
        if verbose:
            print(f"[2/4] 清洗完成 | {report.summary()}")
        fs = build_features(works, cfg, taxonomy, path)
        if verbose:
            print(f"[3/4] 特征构建完成 | 后端={fs.backend_name} | 词表={len(fs.vocab)}")
            for n in fs.notes:
                print(f"       {n}")
        paths = save_features(fs, cfg)
        write_json(resolve_path(cfg, paths["validation"]), report.to_dict())
        if with_neighbors:
            idx = build_neighbor_index(fs, cfg,
                                       progress_every=(max(1, fs.size // 5) if verbose else 0))
            paths["neighbors"] = str(save_neighbor_index(idx, cfg))
            if verbose:
                print(f"[4/4] 候选集预计算完成 | {idx['meta']['n_works']} 部作品")
        manifest = {
            "schema_version": get(cfg, "schema_version", "1.0.0"),
            "source": str(path) if records is None else "memory",
            "source_description": source_desc,
            "data_fingerprint": fs.data_fingerprint,
            "built_at": fs.built_at,
            "n_works": fs.size,
            "backend": fs.backend_name,
            "backend_notes": fs.notes,
            "config": cfg,
            "validation_summary": report.summary(),
            "validation": report.to_dict(),
            "paths": {k: str(v) for k, v in paths.items()},
        }
        out = resolve_path(cfg, get(cfg, "paths.artifacts", "artifacts")) / "build_manifest.json"
        write_json(out, manifest)
        manifest["manifest_path"] = str(out)
        return manifest

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------
    def search(self, query: str, limit: int = 20, *,
               form: str = "", presentation: str = "") -> list[dict[str, Any]]:
        q = normalize_key(query)
        if not q:
            return []
        qbg = _bigrams(query)
        scored: list[tuple[float, Work, str]] = []
        for w in self.fs.works:
            if form and w.form != form:
                continue
            if presentation and w.presentation != presentation:
                continue
            names = [w.title] + w.aliases
            best, field = 0.0, ""
            for i, name in enumerate(names):
                nk = normalize_key(name)
                if not nk:
                    continue
                if nk == q:
                    s, f = 100.0, ("title" if i == 0 else "aliases")
                elif q in nk:
                    s, f = 80.0 - min(20, nk.index(q)), ("title" if i == 0 else "aliases")
                else:
                    overlap = len(qbg & _bigrams(name)) / max(1, len(qbg | _bigrams(name)))
                    s, f = 45.0 * overlap, "fuzzy"
                    if any(g and normalize_key(g) == q for g in w.genres + w.keywords):
                        s += 8.0
                        f = "genres/keywords"
                if s > best:
                    best, field = s, f
            if best > 0:
                scored.append((best, w, field))
        scored.sort(key=lambda x: (-x[0], x[1].title))
        return [{"match_score": round(s, 3), "matched_field": f, **work_card(w, self.fs)}
                for s, w, f in scored[:limit]]

    def get_work(self, work_id: str) -> dict[str, Any]:
        w = self.fs.by_id.get(str(work_id))
        if w is None:
            raise WorkNotFound(f"找不到作品 ID: {work_id}")
        return {**work_card(w, self.fs),
                "concepts": self.fs.concept_of.get(w.work_id, []),
                "synopsis_keywords": self.fs.synopsis_keywords.get(w.work_id, []),
                "category_key": list(self.fs.category_of[w.work_id])}

    def list_works(self, *, form: str = "", presentation: str = "", genre: str = "",
                   region: str = "", year_from: int | None = None,
                   year_to: int | None = None, keyword: str = "",
                   limit: int = 50, offset: int = 0) -> dict[str, Any]:
        rows = []
        kw = normalize_key(keyword)
        for w in self.fs.works:
            if form and w.form != form:
                continue
            if presentation and w.presentation != presentation:
                continue
            if genre and genre not in w.genres:
                continue
            if region and region != w.region:
                continue
            if year_from and (w.year or 0) < year_from:
                continue
            if year_to and (w.year or 9999) > year_to:
                continue
            if kw and kw not in normalize_key(w.title + " " + " ".join(w.genres + w.keywords)):
                continue
            rows.append(work_card(w, self.fs))
        return {"total": len(rows), "offset": offset, "limit": limit,
                "items": rows[offset:offset + limit]}

    def categories(self) -> dict[str, Any]:
        from collections import Counter
        return {
            "rule": category_rule(self.cfg, self.taxonomy),
            "categories": [{"key": k, "label": self.taxonomy.category_label(tuple(k.split("|"))),
                            "count": len(v)}
                           for k, v in sorted(self.fs.category_buckets.items(),
                                              key=lambda x: -len(x[1]))],
            "forms": dict(Counter(w.form for w in self.fs.works)),
            "presentations": dict(Counter(w.presentation for w in self.fs.works)),
            "genres": dict(Counter(g for w in self.fs.works for g in w.genres).most_common(30)),
        }

    # ------------------------------------------------------------------
    # 推荐
    # ------------------------------------------------------------------
    def recommend(self, work_id: str, *, strategy: str = "diverse",
                  exploration: float | None = None, k: int | None = None,
                  lanes: tuple[str, ...] | list[str] = LANES,
                  include_debug: bool = False) -> dict[str, Any]:
        opts = RecommendOptions.from_dict({
            "strategy": strategy,
            "exploration": exploration if exploration is not None
                           else get(self.cfg, "rerank.exploration", 0.5),
            "k": k or get(self.cfg, "recall.per_lane_k", 8),
            "lanes": list(lanes),
            "include_debug": include_debug,
        }, self.cfg)
        return recommend_one(self.fs, str(work_id), opts, self.cfg,
                             self.taxonomy, self.neighbor_index)

    def recommend_by_title(self, title: str, **kwargs) -> dict[str, Any]:
        hits = self.search(title, limit=1)
        if not hits:
            raise WorkNotFound(f"搜索不到作品: {title}")
        return self.recommend(hits[0]["work_id"], **kwargs)

    def compare(self, work_id: str, *, exploration: float | None = None,
                k: int | None = None, lanes: tuple[str, ...] = LANES) -> dict[str, Any]:
        """一次返回三种方案的结果，用于对比展示 / 盲评 / 实验。"""
        out = {}
        for s in STRATEGIES:
            out[s] = self.recommend(work_id, strategy=s, exploration=exploration,
                                    k=k, lanes=lanes)
        return {"work_id": work_id, "title": out[STRATEGIES[0]]["title"],
                "strategies": {s: {"label": STRATEGY_LABELS.get(s, s),
                                   "lanes": out[s]["lanes"]} for s in STRATEGIES},
                "rules": out[STRATEGIES[0]]["rules"]}

    def explain(self, work_id: str, rec_work_id: str, *, lane: str = "same",
                relevance: float = 0.0) -> dict[str, Any]:
        i, j = self.fs.positions.get(str(work_id)), self.fs.positions.get(str(rec_work_id))
        if i is None or j is None:
            raise WorkNotFound("作品 ID 不存在")
        reason, ev, detail = build_reason(self.fs, i, j, lane, relevance, self.cfg)
        return {"work_id": work_id, "rec_work_id": rec_work_id,
                "lane": lane, "reason": reason,
                "evidence": [e.__dict__ for e in ev], "detail": detail}

    def record_feedback(self, **kwargs) -> dict[str, Any]:
        return self.feedback.add(**kwargs)

    def feedback_summary(self) -> dict[str, Any]:
        return self.feedback.summary()

    # ------------------------------------------------------------------
    def health(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "n_works": self.fs.size,
            "backend": self.fs.backend_name,
            "dense_vectors": self.fs.dense,
            "neighbor_index": bool(self.neighbor_index),
            "data_fingerprint": self.fs.data_fingerprint,
            "built_at": self.fs.built_at,
            "strategies": list(STRATEGIES),
            "category_rule": category_rule(self.cfg, self.taxonomy),
            "notes": self.build_notes + self.fs.notes,
        }
