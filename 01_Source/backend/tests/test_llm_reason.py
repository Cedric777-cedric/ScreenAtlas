"""大模型润色理由的自测：全部用本地 mock 服务，不联网、不消耗密钥。

覆盖：OpenAI 兼容请求/响应解析、防幻觉校验、离线批量预生成、缓存命中、
无密钥降级、在线只读缓存、旧版两参数润色器签名兼容、默认链路零影响。
"""
from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

from recsys.config import load_config, set_path  # noqa: E402
from recsys.recommend.polish import (ReasonPolisher, cache_key, make_context,  # noqa: E402
                                     parse_batch, polish_batch, validate_polish)
from recsys.recommend.reason import build_reason, register_polisher  # noqa: E402
from recsys.service import RecommendationService  # noqa: E402

GOOD_TEXT = "两部作品都围绕「人工智能」展开，适合作为同一兴趣方向的延伸尝试。"
TEMPLATE = "两部作品均包含「人工智能」和「悬疑推理」元素，但推荐作品采用动画剧集形式。"


class MockHandler(BaseHTTPRequestHandler):
    text: str | None = GOOD_TEXT   # None 表示「回声模式」：按每条依据生成合规文案
    calls = 0
    last_body: dict = {}

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        MockHandler.last_body = json.loads(self.rfile.read(length).decode("utf-8"))
        MockHandler.calls += 1
        content = MockHandler.text
        if content is None:
            texts = _echo_texts(MockHandler.last_body)
            if len(texts) > 1 or "输入：\n" in MockHandler.last_body["messages"][-1]["content"]:
                content = json.dumps(texts, ensure_ascii=False)   # 批量模式返回 JSON 数组
            else:
                content = texts[0] if texts else ""               # 单条模式返回纯文本
        payload = {"choices": [{"message": {"content": content}}],
                   "usage": {"prompt_tokens": 10, "completion_tokens": 10,
                             "total_tokens": 20}}
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def _echo_texts(body: dict) -> list[str]:
    """模拟一个「守规矩」的模型：只重述模板里的主题词，不新增事实。"""
    import re
    user = body["messages"][-1]["content"]
    if "输入：\n" in user:                       # 批量模式：JSON 数组
        contexts = json.loads(user.split("输入：\n", 1)[1])
    else:                                        # 单条模式：单个 JSON 对象
        i, j = user.find("{"), user.rfind("}")
        contexts = [json.loads(user[i:j + 1])] if i >= 0 and j > i else []
    out = []
    for c in contexts:
        template = c.get("待改写模板") or ""
        topics = re.findall(r"「(.+?)」", template)
        if topics:
            joined = "、".join(topics[:2])
            out.append(f"两部作品都在{joined}上彼此呼应，适合作为同一兴趣方向的延伸尝试。")
        else:
            out.append(template)
    return out


def ctx(template: str = TEMPLATE) -> dict:
    return make_context(
        src={"work_id": "A1", "title": "源作品", "category": "真人电影"},
        cand={"work_id": "B1", "title": "候选作品", "category": "动画剧集"},
        lane="cross", relevance=0.42, exploration=0.5,
        evidence_labels=["人工智能", "悬疑推理"],
        evidence_details=["两部作品都涉及「人工智能」主题", "内容类型都属于「悬疑推理」"],
        template=template, allowed_titles=["人工智能", "悬疑推理"],
    )


class TestPolishValidation(unittest.TestCase):
    def test_accepts_clean_rewrite(self):
        ok, text = validate_polish("  " + GOOD_TEXT + "  ", ctx(), 120)
        self.assertTrue(ok)
        self.assertEqual(text, GOOD_TEXT)

    def test_allows_known_work_title_only(self):
        self.assertTrue(validate_polish(
            "《候选作品》与《源作品》都涉及「人工智能」，适合延伸观看。", ctx(), 120)[0])
        ok, why = validate_polish("《另一部没出现过的电影》也值得一看。", ctx(), 120)
        self.assertFalse(ok)
        self.assertIn("作品名", why)

    def test_blocks_new_numbers_and_markup(self):
        for bad in ("本片评分 9.9 分，非常值得一看。", "```json\n" + GOOD_TEXT + "\n```",
                    "详见 https://example.com 的说明。"):
            ok, _ = validate_polish(bad, ctx(), 120)
            self.assertFalse(ok, bad)

    def test_number_inside_allowed_title_is_fine(self):
        """作品名自带数字（Victim Number 8）不算新增事实。"""
        c = make_context(
            src={"work_id": "A1", "title": "Breaking Bad", "category": "真人剧集"},
            cand={"work_id": "B1", "title": "Victim Number 8", "category": "真人剧集"},
            lane="same", relevance=0.3, exploration=0.5,
            evidence_labels=["悬疑推理", "犯罪与正义"],
            evidence_details=["两部作品都涉及「悬疑推理」主题"],
            template="与《Breaking Bad》同属真人剧集，均涉及「悬疑推理」和「犯罪与正义」。",
            allowed_titles=["悬疑推理", "犯罪与正义"])
        ok, text = validate_polish(
            "《Victim Number 8》与《Breaking Bad》同属真人剧集，都涉及「悬疑推理」。", c, 120)
        self.assertTrue(ok, text)
        # 但凭空多出来的数字仍要拦
        self.assertFalse(validate_polish(
            "《Victim Number 8》共 8 季，评分 9.5，都涉及「悬疑推理」。", c, 120)[0])

    def test_blocks_hollow_rewrite(self):
        ok, why = validate_polish(
            "两部作品在主题上彼此呼应，适合作为同一兴趣方向的延伸尝试。", ctx(), 120)
        self.assertFalse(ok)
        self.assertIn("主题词", why)

    def test_length_and_empty(self):
        self.assertFalse(validate_polish("", ctx(), 120)[0])
        self.assertFalse(validate_polish(GOOD_TEXT * 5, ctx(), 120)[0])

    def test_parse_batch(self):
        raw = "```json\n" + json.dumps(
            [GOOD_TEXT, "第二条同样围绕「人工智能」展开的文案内容足够长"],
            ensure_ascii=False) + "\n```"
        self.assertEqual(parse_batch(raw, 3),
                         [GOOD_TEXT, "第二条同样围绕「人工智能」展开的文案内容足够长", ""])


class TestPolishIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cfg = load_config()
        set_path(cfg, "paths.artifacts", str(Path(cls.tmp.name) / "artifacts"))
        set_path(cfg, "paths.outputs", str(Path(cls.tmp.name) / "outputs"))
        set_path(cfg, "paths.feedback", str(Path(cls.tmp.name) / "feedback.jsonl"))
        RecommendationService.build(cfg=cfg, with_neighbors=False, verbose=False)
        cls.base_cfg = cfg
        cls.wid = RecommendationService(cfg=cfg, auto_build=False).fs.works[0].work_id
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.endpoint = f"http://127.0.0.1:{cls.httpd.server_address[1]}/v1/chat/completions"

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def setUp(self):
        MockHandler.calls = 0
        MockHandler.text = GOOD_TEXT
        MockHandler.last_body = {}
        os.environ["RECSYS_LLM_TEST_KEY"] = "sk-test"

    def tearDown(self):
        os.environ.pop("RECSYS_LLM_TEST_KEY", None)

    def _llm_cfg(self, name: str, **flags) -> dict:
        cfg = copy.deepcopy(self.base_cfg)
        set_path(cfg, "reason.polish_provider", "llm")
        set_path(cfg, "reason.cache_file", str(Path(self.tmp.name) / (name + ".json")))
        set_path(cfg, "reason.llm.usage_file", str(Path(self.tmp.name) / (name + "_usage.json")))
        set_path(cfg, "reason.llm.endpoint", self.endpoint)
        set_path(cfg, "reason.llm.model", "mock-model")
        set_path(cfg, "reason.llm.api_key_env", "RECSYS_LLM_TEST_KEY")
        for k, v in flags.items():
            set_path(cfg, "reason." + k, v)
        return cfg

    def test_default_provider_keeps_template(self):
        svc = RecommendationService(cfg=copy.deepcopy(self.base_cfg), auto_build=False)
        res = svc.recommend(self.wid, k=2)
        for lane, block in res["lanes"].items():
            for it in block["items"]:
                detail = it["debug"]["reason_detail"]
                self.assertEqual(detail["reason_source"], "template")
                self.assertEqual(detail["polished_by"], "none")
                self.assertTrue(it["evidence"])
        self.assertEqual(MockHandler.calls, 0)

    def test_live_call_then_cache_hit(self):
        cfg = self._llm_cfg("live", allow_online_call=True)
        MockHandler.text = None          # 回声模式：按每条依据生成文案
        svc = RecommendationService(cfg=cfg, auto_build=False)
        first = svc.recommend(self.wid, k=2)
        items = [it for b in first["lanes"].values() for it in b["items"]]
        self.assertTrue(items)
        reasons = []
        for it in items:
            self.assertEqual(it["debug"]["reason_detail"]["reason_source"], "llm_live")
            self.assertTrue(it["evidence"])  # 证据链不受润色影响
            self.assertNotEqual(it["reason"].rstrip("。"), "") 
            reasons.append(it["reason"])
        self.assertTrue(all("延伸尝试" in r for r in reasons), reasons)
        body = MockHandler.last_body
        self.assertEqual(body["model"], "mock-model")
        self.assertEqual(body["messages"][0]["role"], "system")
        self.assertIn("待改写模板", body["messages"][1]["content"])
        calls_after_first = MockHandler.calls
        self.assertGreater(calls_after_first, 0)

        second = svc.recommend(self.wid, k=2)
        second_reasons = []
        for b in second["lanes"].values():
            for it in b["items"]:
                self.assertEqual(it["debug"]["reason_detail"]["reason_source"], "llm_cache")
                second_reasons.append(it["reason"])
        self.assertEqual(second_reasons, reasons, "缓存命中应返回与首次完全一致的文案")
        self.assertEqual(MockHandler.calls, calls_after_first, "第二次应全部命中缓存")

    def test_hallucination_falls_back_to_template(self):
        MockHandler.text = "《没出现过的片子》评分 9.9，绝对不容错过的神作。"
        cfg = self._llm_cfg("halluc", allow_online_call=True)
        svc = RecommendationService(cfg=cfg, auto_build=False)
        res = svc.recommend(self.wid, k=1)
        for b in res["lanes"].values():
            for it in b["items"]:
                self.assertNotIn("9.9", it["reason"])
                self.assertEqual(it["debug"]["reason_detail"]["reason_source"], "template")

    def test_no_key_never_calls_network(self):
        os.environ.pop("RECSYS_LLM_TEST_KEY", None)
        cfg = self._llm_cfg("nokey", allow_online_call=True)
        svc = RecommendationService(cfg=cfg, auto_build=False)
        res = svc.recommend(self.wid, k=1)
        for b in res["lanes"].values():
            for it in b["items"]:
                self.assertEqual(it["debug"]["reason_detail"]["reason_source"], "template")
        self.assertEqual(MockHandler.calls, 0)
        polisher = ReasonPolisher(cfg)
        self.assertFalse(polisher.client.available()[0])

    def test_online_cache_only_reads_pregenerated(self):
        cfg = self._llm_cfg("cacheonly")  # allow_online_call 默认 false
        polisher = ReasonPolisher(cfg)
        c = ctx()
        key = cache_key(c, polisher.client.model)
        polisher.client.cache_set(key, "预生成好的文案：主题呼应，适合延伸观看。")
        polisher.client.save_cache()
        text, source = polisher.polish_one(c["template"], [], c)
        self.assertEqual(source, "llm_cache")
        self.assertIn("预生成好的文案", text)
        miss, source2 = polisher.polish_one("另一条完全不同的模板理由内容。", [], c)
        self.assertEqual(source2, "template")
        self.assertEqual(MockHandler.calls, 0)

    def test_batch_pregeneration(self):
        MockHandler.text = json.dumps(
            [GOOD_TEXT, "第二条同样围绕「人工智能」展开的文案足够长", "《编造的电影》9.9 分"],
            ensure_ascii=False)
        cfg = self._llm_cfg("batch")
        polisher = ReasonPolisher(cfg)
        pairs = []
        for i in range(3):
            c = ctx(f"第 {i + 1} 条模板：两部作品均包含「人工智能」元素。")
            pairs.append({"key": cache_key(c, polisher.client.model),
                          "base": c["template"], "context": c})
        results = polish_batch(polisher, pairs, batch_size=3)
        status = [r["status"] for r in results]
        self.assertEqual(status.count("polished"), 2)
        self.assertEqual(status.count("fallback"), 1)
        self.assertEqual(polisher.client.call_count, 1, "三条应合并为一次请求")
        self.assertEqual(len(polisher.client.cache), 2)
        self.assertEqual(polish_batch(polisher, pairs, batch_size=3)[0]["status"], "cached")

    def test_legacy_two_argument_polisher(self):
        register_polisher("legacy_test", lambda base, ev: "【旧接口】" + base)
        cfg = copy.deepcopy(self.base_cfg)
        set_path(cfg, "reason.polish_provider", "legacy_test")
        svc = RecommendationService(cfg=cfg, auto_build=False)
        i = svc.fs.positions[self.wid]
        j = (i + 1) % svc.fs.size
        text, ev, detail = build_reason(svc.fs, i, j, "same", 0.3, cfg)
        self.assertTrue(text.startswith("【旧接口】"))
        self.assertEqual(detail["reason_source"], "polisher")
        self.assertTrue(ev)


if __name__ == "__main__":
    unittest.main(verbosity=2)
