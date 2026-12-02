"""导出一组「固定样例响应」给 C 同学。

任务书协作约定第 4 条：A 先给几十条样例，B 先返回固定结果，C 据此搭页面。
真实数据到位后本脚本改用 A 的 works.json（4000 部），并固定到评测种子
Breaking Bad（jw_ts4），同时验证 A 交接说明点名的中文别名搜索。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from recsys import RecommendationService  # noqa: E402
from recsys.config import get  # noqa: E402

OUT = ROOT / "data" / "sample" / "api_samples.json"
PREFERRED_ID = "jw_ts4"          # Breaking Bad / 绝命毒师，A 的评测种子之一
SEED_IDS = ["jw_tm92641", "jw_ts4", "jw_tm134967", "jw_ts11188"]


def slim(result: dict, k: int = 3) -> dict:
    """保留结构，裁剪每条列表长度，便于前端示例阅读。"""
    out = json.loads(json.dumps(result, ensure_ascii=False))
    for lane in out.get("lanes", {}).values():
        lane["items"] = lane["items"][:k]
        lane["count"] = len(lane["items"])
    return out


def main() -> None:
    svc = RecommendationService()
    cfg = svc.cfg
    wid = PREFERRED_ID if PREFERRED_ID in svc.fs.by_id else svc.fs.works[0].work_id
    title = svc.fs.by_id[wid].title
    base = svc.recommend(wid, strategy="diverse", exploration=0.5, k=5)
    rec_id = base["lanes"]["cross"]["items"][0]["work_id"]
    compare = svc.compare(wid, k=5)
    compare_slim = {
        "work_id": compare["work_id"], "title": compare["title"],
        "rules": compare["rules"],
        "strategies": {s: {"label": b["label"],
                           "lanes": {lane: {"items": blk["items"][:3]}
                                     for lane, blk in b["lanes"].items()}}
                       for s, b in compare["strategies"].items()},
    }
    payload = {
        "meta": {
            "description": "B 同学接口的固定样例响应，字段结构与真实接口完全一致，可直接用于前端开发",
            "schema_version": "1.0.0",
            "source": str(get(cfg, "data.path", "")),
            "dataset": "A 同学交付的 works.json（Netflix / JustWatch 历史快照，4000 部真实作品）",
            "n_works": svc.fs.size,
            "data_fingerprint": svc.fs.data_fingerprint,
            "category_distribution": {k: len(v) for k, v in
                                      svc.fs.category_buckets.items()},
            "evaluation_seed_ids": [x for x in SEED_IDS if x in svc.fs.by_id],
            "note": "items 数组已按 rank 排好序；score 为最终排序分，relevance 为原始内容相关度，量纲不同，请勿用 score 二次排序。",
            "work_id": wid,
        },
        "health": svc.health(),
        "GET /api/search?q=<标题>": {"query": title, "results": svc.search(title, limit=5)},
        "GET /api/search?q=绝命毒师（中文别名）": {
            "query": "绝命毒师", "results": svc.search("绝命毒师", limit=5),
            "expect": "结果首条应为 Breaking Bad（jw_ts4），与 A 的交接说明一致"},
        "GET /api/works/<id>": svc.get_work(wid),
        "GET /api/categories": svc.categories(),
        "GET /api/recommend?id=<id>&strategy=diverse&exploration=0.5&k=5": slim(base, 5),
        "GET /api/recommend?...exploration=0.0": slim(
            svc.recommend(wid, strategy="diverse", exploration=0.0, k=5), 5),
        "GET /api/recommend?...exploration=1.0": slim(
            svc.recommend(wid, strategy="diverse", exploration=1.0, k=5), 5),
        "GET /api/recommend/compare?id=<id>": compare_slim,
        "GET /api/explain?id=<id>&rec_id=<id>&lane=cross": svc.explain(
            wid, rec_id, lane="cross", relevance=base["lanes"]["cross"]["items"][0]["relevance"]),
        "POST /api/feedback 请求体示例": {
            "work_id": wid, "rec_work_id": rec_id, "interested": True,
            "lane": "cross", "strategy": "diverse", "session": "demo", "score": 5,
        },
        "前端固定档位探索程度": [
            {"value": 0.0, "label": "只看相似"},
            {"value": 0.3, "label": "轻微拓展"},
            {"value": 0.6, "label": "均衡探索"},
            {"value": 1.0, "label": "大胆发现"},
        ],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已导出固定样例响应: {OUT}")
    print(f"  示例作品: {title} ({wid})，含 {len(payload)} 组接口样例")


if __name__ == "__main__":
    main()
