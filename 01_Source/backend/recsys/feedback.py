"""兴趣反馈记录（首版只记录、不实时更新模型）。

用途：A 组织的小规模用户评测、B 的实验指标、C 的页面「感兴趣/不感兴趣」按钮。
以 JSONL 追加写，字段固定，评测表可直接汇总。
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

from .config import get, resolve_path
from .utils import append_jsonl, read_jsonl


class FeedbackStore:
    def __init__(self, cfg: dict[str, Any], path: str | None = None):
        self.path = resolve_path(cfg, path or get(cfg, "paths.feedback", "outputs/feedback.jsonl"))

    def add(self, *, work_id: str, rec_work_id: str, interested: bool,
            lane: str = "", strategy: str = "", session: str = "",
            score: int | None = None, comment: str = "",
            extra: dict[str, Any] | None = None) -> dict[str, Any]:
        rec = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "work_id": str(work_id),
            "rec_work_id": str(rec_work_id),
            "interested": bool(interested),
            "lane": lane,
            "strategy": strategy,
            "session": session,
            "score": score,
            "comment": comment,
        }
        if extra:
            rec.update(extra)
        append_jsonl(self.path, rec)
        return rec

    def all(self) -> list[dict[str, Any]]:
        return read_jsonl(self.path)

    def summary(self) -> dict[str, Any]:
        rows = self.all()
        by_strategy: dict[str, dict[str, float]] = defaultdict(
            lambda: {"n": 0, "interested": 0, "score_sum": 0.0, "score_n": 0})
        by_lane: dict[str, dict[str, float]] = defaultdict(
            lambda: {"n": 0, "interested": 0})
        for r in rows:
            s = by_strategy[r.get("strategy") or "unknown"]
            s["n"] += 1
            s["interested"] += 1 if r.get("interested") else 0
            if r.get("score") is not None:
                s["score_sum"] += float(r["score"])
                s["score_n"] += 1
            l = by_lane[r.get("lane") or "unknown"]
            l["n"] += 1
            l["interested"] += 1 if r.get("interested") else 0
        out = {}
        for k, v in by_strategy.items():
            out[k] = {
                "n": int(v["n"]),
                "interest_rate": round(v["interested"] / v["n"], 4) if v["n"] else 0.0,
                "avg_score": round(v["score_sum"] / v["score_n"], 3) if v["score_n"] else None,
            }
        lanes = {}
        for k, v in by_lane.items():
            lanes[k] = {"n": int(v["n"]),
                        "interest_rate": round(v["interested"] / v["n"], 4) if v["n"] else 0.0}
        return {"n_records": len(rows), "by_strategy": out, "by_lane": lanes,
                "sessions": len({r.get("session") for r in rows if r.get("session")})}
