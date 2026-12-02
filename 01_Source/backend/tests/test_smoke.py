"""端到端自测（标准库 unittest，零第三方依赖）。

运行：python -m unittest discover -s tests -v
测试全部在临时目录构建产物，不会污染 artifacts/ 与 outputs/。
"""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

from recsys.config import get, load_config, set_path  # noqa: E402
from recsys.datasource import load_records, normalize_records  # noqa: E402
from recsys.datasource.normalize import map_columns, parse_rating, parse_year  # noqa: E402
from recsys.experiment import run_experiment  # noqa: E402
from recsys.server import make_handler  # noqa: E402
from recsys.service import RecommendationService  # noqa: E402
from recsys.taxonomy import Taxonomy  # noqa: E402


def temp_cfg(tmp: str, data_path: Path) -> dict:
    cfg = load_config()
    set_path(cfg, "data.path", str(data_path))
    set_path(cfg, "paths.artifacts", str(Path(tmp) / "artifacts"))
    set_path(cfg, "paths.outputs", str(Path(tmp) / "outputs"))
    set_path(cfg, "paths.feedback", str(Path(tmp) / "outputs" / "feedback.jsonl"))
    set_path(cfg, "experiment.test_size", 6)
    set_path(cfg, "experiment.blind_trials", 3)
    return cfg


class TestDataContract(unittest.TestCase):
    def test_column_alias_mapping(self):
        cols = ["作品ID", "片名", "剧情简介", "类型", "豆瓣评分", "上映时间",
                "导演", "主演", "国家", "some_unknown_column"]
        mapping, unmapped = map_columns(cols)
        self.assertEqual(mapping["作品ID"], "work_id")
        self.assertEqual(mapping["片名"], "title")
        self.assertEqual(mapping["剧情简介"], "synopsis")
        self.assertEqual(mapping["类型"], "genres")
        self.assertEqual(mapping["豆瓣评分"], "rating")
        self.assertEqual(mapping["上映时间"], "year")
        self.assertEqual(mapping["导演"], "director")
        self.assertEqual(mapping["主演"], "cast")
        self.assertEqual(mapping["国家"], "region")
        self.assertIn("some_unknown_column", unmapped)

    def test_scalar_parsers(self):
        self.assertEqual(parse_year("2019-05-01"), 2019)
        self.assertEqual(parse_year("首播于 2008 年"), 2008)
        self.assertIsNone(parse_year("未知"))
        self.assertAlmostEqual(parse_rating("8.5").score, 8.5)
        self.assertAlmostEqual(parse_rating("8.5/10").score, 8.5)
        self.assertAlmostEqual(parse_rating("85%").score, 8.5)
        self.assertIsNone(parse_rating(""))

    def test_dimension_separation_and_missing(self):
        tax = Taxonomy()
        rows = [
            {"作品ID": "X1", "名称": "测试片A", "作品形态": "动画电影",
             "内容类型": "科幻、动画", "简介": "", "年份": ""},
            {"作品ID": "X2", "名称": "测试片B", "表现形式": "真人",
             "简介": "一个关于记忆与身份的故事", "来源评分": "8.5/10",
             "评分人数": "12.3万", "别名": "原名A、Alias B"},
            {"名称": "无ID作品", "简介": "讲述一段旅行的故事"},
        ]
        works, rep = normalize_records(rows, tax, load_config())
        self.assertEqual(len(works), 3)
        self.assertEqual(rep.n_works, 3)
        self.assertEqual(rep.errors, [])
        self.assertEqual(works[0].form, "电影")
        self.assertEqual(works[0].presentation, "动画")
        self.assertNotIn("动画", works[0].genres)   # 维度词不得混入内容类型
        self.assertTrue(all(w.work_id for w in works))  # 缺失 ID 有稳定兜底
        self.assertGreaterEqual(rep.warnings_total, 1)
        self.assertAlmostEqual(works[1].ratings[0].score, 8.5)
        self.assertEqual(works[1].ratings[0].votes, 123000)
        self.assertIn("原名A", works[1].aliases)
        self.assertEqual(works[1].presentation, "真人")
        self.assertIn("synopsis", rep.field_coverage)

    def test_multi_format_sources(self):
        tmp = tempfile.mkdtemp()
        p = Path(tmp)
        rows = [{"work_id": "F1", "title": "格式测试片", "简介": "关于太空探索的作品",
                 "作品形态": "电影", "表现形式": "动画", "内容类型": "科幻"}]
        (p / "a.json").write_text(json.dumps({"works": rows}, ensure_ascii=False), encoding="utf-8")
        (p / "b.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows),
                                   encoding="utf-8")
        (p / "c.csv").write_text("work_id,title,简介\nF1,格式测试片,关于太空探索的作品\n",
                                 encoding="utf-8-sig")
        for f in ("a.json", "b.jsonl", "c.csv"):
            recs, desc = load_records(p / f, None)
            self.assertEqual(len(recs), 1, f)
            self.assertEqual(recs[0]["work_id"], "F1")
        merged, _ = load_records(p, None)
        self.assertEqual(len(merged), 3)
        mem, _ = load_records(None, rows)
        self.assertEqual(len(mem), 1)


class TestRecommendation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        data = ROOT / "data" / "sample" / "works.csv"
        if not data.exists():
            from scripts.make_sample_data import main as gen
            import sys
            sys.argv = ["make_sample_data", "--n", "80"]
            gen()
        cls.cfg = temp_cfg(cls.tmp.name, data)
        RecommendationService.build(cfg=cls.cfg, with_neighbors=True, verbose=False)
        cls.svc = RecommendationService(cfg=cls.cfg, auto_build=False)
        cls.wid = cls.svc.fs.works[0].work_id

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_three_strategies_two_lanes(self):
        for s in ("baseline", "vector", "diverse"):
            res = self.svc.recommend(self.wid, strategy=s, k=5)
            self.assertEqual(set(res["lanes"]), {"same", "cross"})
            for lane, block in res["lanes"].items():
                self.assertEqual(len(block["items"]), 5, f"{s}/{lane}")
                for it in block["items"]:
                    for f in ("work_id", "score", "reason"):
                        self.assertIn(f, it)
                    self.assertNotEqual(it["work_id"], self.wid)  # 排除当前作品
                    self.assertTrue(it["evidence"])
                    self.assertTrue(all(e["source_field"] for e in it["evidence"]))
                    self.assertEqual(it["lane"], lane)
            # 同类栏类别必须一致，跨类栏必须不同
            src_cat = "|".join(self.svc.fs.category_of[self.wid])
            for it in res["lanes"]["same"]["items"]:
                self.assertEqual("|".join(self.svc.fs.category_of[it["work_id"]]), src_cat)
            for it in res["lanes"]["cross"]["items"]:
                self.assertNotEqual("|".join(self.svc.fs.category_of[it["work_id"]]), src_cat)

    def test_exploration_changes_ranking(self):
        a = self.svc.recommend(self.wid, strategy="diverse", exploration=0.0, k=6)
        b = self.svc.recommend(self.wid, strategy="diverse", exploration=1.0, k=6)
        self.assertAlmostEqual(a["meta"]["lambda"], 0.95)
        self.assertAlmostEqual(b["meta"]["lambda"], 0.45)
        self.assertNotEqual(a["meta"]["lambda"], b["meta"]["lambda"])
        la = [i["work_id"] for i in a["lanes"]["cross"]["items"]]
        lb = [i["work_id"] for i in b["lanes"]["cross"]["items"]]
        self.assertNotEqual(la, lb, "调整探索程度应改变跨类推荐结果")

    def test_search_explain_categories_feedback(self):
        w = self.svc.fs.works[0]
        hits = self.svc.search(w.title, limit=3)
        self.assertTrue(hits)
        self.assertEqual(hits[0]["work_id"], w.work_id)
        rec = self.svc.recommend(w.work_id, k=3)["lanes"]["cross"]["items"][0]
        ex = self.svc.explain(w.work_id, rec["work_id"], lane="cross")
        self.assertTrue(ex["reason"])
        self.assertTrue(ex["evidence"])
        cats = self.svc.categories()
        self.assertGreaterEqual(len(cats["categories"]), 2)
        self.assertIn("same", cats["rule"])
        listed = self.svc.list_works(form="电影", limit=5)
        self.assertGreater(listed["total"], 0)
        self.svc.record_feedback(work_id=w.work_id, rec_work_id=rec["work_id"],
                                 interested=True, lane="cross", strategy="diverse",
                                 session="unit-test", score=5)
        summary = self.svc.feedback_summary()
        self.assertEqual(summary["n_records"], 1)
        self.assertEqual(summary["by_strategy"]["diverse"]["interest_rate"], 1.0)

    def test_experiment_outputs(self):
        out = run_experiment(self.cfg, test_size=6, seed=7, verbose=False)
        self.assertEqual(len(out["summary"]), 3)
        by = {r["strategy"]: r for r in out["summary"]}
        self.assertGreater(by["diverse"]["ild"], by["baseline"]["ild"])
        self.assertLess(by["diverse"]["series_repeat_rate"],
                        by["baseline"]["series_repeat_rate"])
        for key in ("report", "manifest", "recommendations", "metrics_summary",
                    "blind_html", "blind_mapping"):
            self.assertTrue(Path(out["paths"][key]).exists(), key)
        html = Path(out["paths"]["report"]).read_text(encoding="utf-8")
        self.assertIn("<svg", html)
        self.assertIn("主要结论", html)

    def test_health(self):
        h = self.svc.health()
        self.assertEqual(h["status"], "ok")
        self.assertTrue(h["n_works"] > 0)
        self.assertTrue(h["neighbor_index"])


class TestHTTP(unittest.TestCase):
    def test_endpoints(self):
        tmp = tempfile.TemporaryDirectory()
        data = ROOT / "data" / "sample" / "works.csv"
        cfg = temp_cfg(tmp.name, data)
        RecommendationService.build(cfg=cfg, with_neighbors=True, verbose=False)
        svc = RecommendationService(cfg=cfg, auto_build=False)
        outputs = Path(tmp.name) / "outputs"
        outputs.mkdir(exist_ok=True)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(svc, cfg, outputs))
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        try:
            def get(path):
                with urllib.request.urlopen(base + path, timeout=10) as r:
                    return json.loads(r.read().decode("utf-8"))
            self.assertTrue(get("/api/health")["data"]["n_works"] > 0)
            wid = svc.fs.works[0].work_id
            rec = get(f"/api/recommend?id={wid}&strategy=diverse&exploration=0.8&k=3")
            self.assertTrue(rec["ok"])
            self.assertEqual(rec["data"]["exploration"], 0.8)
            self.assertEqual(len(rec["data"]["lanes"]["same"]["items"]), 3)
            self.assertTrue(get("/api/categories")["ok"])
            self.assertTrue(get("/api/strategies")["ok"])
        finally:
            httpd.shutdown()
            httpd.server_close()
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main(verbosity=2)
