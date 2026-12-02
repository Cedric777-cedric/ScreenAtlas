"""推荐理由的大模型润色层：提示词、防幻觉校验、缓存键、批量预生成。

设计原则（对应验收要求「推荐理由能够追溯到实际信息」）：
1. 大模型只能**重述模板**，不得新增事实；输出经 ``validate_polish`` 校验，
   出现新作品名 / 新数字 / 非文案内容即判失败并回退模板。
2. ``evidence[]`` 由算法生成，润色层完全不改动，前端仍可逐条追溯字段。
3. 默认 ``reason.polish_provider = none``，全链路零网络；
   建议离线批量预生成到缓存，在线只读缓存（``allow_online_call = false``），
   因此在线延迟、可复现性、断网可用性都不受影响。
"""
from __future__ import annotations

import inspect
import json
import re
from typing import Any, Callable

from ..config import get
from ..llm_client import LLMClient, LLMUnavailable
from ..utils import normalize_key, stable_hash

PROMPT_VERSION = "reason-polish-v1"
_TITLE_RE = re.compile(r"《([^》]{1,40})》")
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_BAD_FRAGMENTS = ("```", "http://", "https://", "作为AI", "作为一个AI",
                  "以下是", "润色后", "改写后", "JSON数组", "<", ">")

SYSTEM_SINGLE = """你是影视推荐系统的文案编辑。把给定的「推荐理由模板」改写成更自然、更有吸引力的中文文案。
硬性约束：
1. 只能重述模板中已有的信息，禁止新增任何事实、作品名、人名、年份、评分、数字或推测性评价。
2. 模板中的主题词、内容类型、类别词必须保留原意，不得替换成别的主题，且至少保留一个。
3. 唯一允许的新增：可把「推荐作品」替换成《{cand_title}》。
4. 只输出改写后的文案本身，不要编号、列表、引号、Markdown、解释或前后缀，不超过 80 字。"""

SYSTEM_BATCH = """你是影视推荐系统的文案编辑。逐条改写输入 JSON 数组中每一项的「待改写模板」。
硬性约束：
1. 只能重述该条模板中已有的信息，禁止新增任何事实、作品名、人名、年份、评分、数字或推测性评价。
2. 模板中的主题词、内容类型、类别词必须保留原意，且每条至少保留一个。
3. 唯一允许的新增：可把「推荐作品」替换成该项给出的「推荐作品」标题。
4. 严格输出一个 JSON 数组，长度与输入一致，每个元素是一条改写后的字符串；不要任何额外文字。"""


def make_context(*, src: dict[str, Any], cand: dict[str, Any], lane: str,
                 relevance: float, exploration: float,
                 evidence_labels: list[str], evidence_details: list[str],
                 template: str, diversity_gain: float = 0.0,
                 allowed_titles: list[str] | None = None,
                 lane_label: str = "",
                 data_fingerprint: str = "") -> dict[str, Any]:
    """润色上下文。既用于构造提示词，也用于防幻觉校验与缓存键。"""
    titles = list(allowed_titles or []) + [
        src.get("title", ""), cand.get("title", ""),
        src.get("series", ""), cand.get("series", ""),
    ]
    return {
        "version": PROMPT_VERSION,
        "src": src,
        "cand": cand,
        "lane": lane,
        "lane_label": lane_label or ("同类推荐" if lane == "same" else "跨类推荐"),
        "relevance": float(relevance),
        "exploration": float(exploration),
        "diversity_gain": float(diversity_gain),
        "evidence_labels": list(evidence_labels),
        "evidence_details": list(evidence_details),
        "allowed_titles": [t for t in dict.fromkeys(titles) if t],
        "template": template,
        "data_fingerprint": data_fingerprint,
    }


def cache_key(context: dict[str, Any], model: str) -> str:
    """模板 + 作品对 + 栏位 + 探索程度 + 证据 + 模型 + 数据指纹，任一变化即失效。"""
    return stable_hash(
        PROMPT_VERSION, model, context.get("data_fingerprint", ""),
        context["template"],
        context["src"].get("work_id", ""), context["cand"].get("work_id", ""),
        context["lane"], round(context["exploration"], 2),
        "|".join(context["evidence_labels"]),
    )


def validate_polish(raw: str, context: dict[str, Any], max_chars: int = 120) -> tuple[bool, str]:
    """防幻觉校验：成功返回 ``(True, 清洗后文案)``，失败返回 ``(False, 原因)``。"""
    text = (raw or "").strip()
    for left, right in (('"', '"'), ("“", "”"), ("'", "'"), ("「", "」")):
        if text.startswith(left) and text.endswith(right) and len(text) > 2:
            text = text[len(left):-len(right)].strip()
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) < 10:
        return False, "结果过短或为空"
    if len(text) > max_chars:
        return False, f"结果超过 {max_chars} 字"
    if any(bad in text for bad in _BAD_FRAGMENTS):
        return False, "包含非文案内容"
    allowed = {normalize_key(t) for t in context["allowed_titles"]}
    for title in _TITLE_RE.findall(text):
        if normalize_key(title) not in allowed:
            return False, f"新增了未授权的作品名《{title}》"

    # 数字校验前先剔除合法作品名：标题里的数字（如 Victim Number 8）不算新增事实
    def _strip_titles(s: str) -> str:
        for t in sorted((x for x in context["allowed_titles"] if x), key=len, reverse=True):
            s = s.replace(t, " ")
        return s

    base_nums = set(_NUM_RE.findall(_strip_titles(context["template"])))
    for num in _NUM_RE.findall(_strip_titles(text)):
        if num not in base_nums:
            return False, f"新增了模板中不存在的数字 {num}"
    # 防止「合规但空洞」：文案必须至少保留一个主题词 / 类别词，否则失去可追溯性
    anchors = [normalize_key(x) for x in (
        list(context["evidence_labels"])
        + [context["src"].get("category", ""), context["cand"].get("category", "")]) if x]
    t_norm = normalize_key(text)
    if anchors and not any(a and a in t_norm for a in anchors):
        return False, "丢掉了主题词或类别词，无法追溯到具体依据"
    return True, text


def user_prompt_single(context: dict[str, Any]) -> str:
    payload = {
        "推荐栏": context["lane_label"],
        "当前作品": context["src"].get("title", ""),
        "推荐作品": context["cand"].get("title", ""),
        "当前类别": context["src"].get("category", ""),
        "推荐类别": context["cand"].get("category", ""),
        "可用依据": context["evidence_details"],
        "待改写模板": context["template"],
    }
    return ("请改写下面 JSON 中的「待改写模板」。其余字段仅供理解语境，"
            "不得作为新增事实写入输出：\n" + json.dumps(payload, ensure_ascii=False))


def user_prompt_batch(contexts: list[dict[str, Any]]) -> str:
    items = []
    for n, c in enumerate(contexts, start=1):
        items.append({
            "编号": n,
            "推荐栏": c["lane_label"],
            "当前作品": c["src"].get("title", ""),
            "推荐作品": c["cand"].get("title", ""),
            "当前类别": c["src"].get("category", ""),
            "推荐类别": c["cand"].get("category", ""),
            "可用依据": c["evidence_details"],
            "待改写模板": c["template"],
        })
    return "输入：\n" + json.dumps(items, ensure_ascii=False)


def parse_batch(raw: str, n: int) -> list[str]:
    """从模型响应里稳健地取出长度为 n 的字符串数组。"""
    s = (raw or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    i, j = s.find("["), s.rfind("]")
    if i < 0 or j < i:
        raise LLMUnavailable("批量响应不是 JSON 数组")
    arr = json.loads(s[i:j + 1])
    if not isinstance(arr, list):
        raise LLMUnavailable("批量响应格式错误")
    out: list[str] = []
    for x in arr[:n]:
        if isinstance(x, str):
            out.append(x)
        elif isinstance(x, dict):
            out.append(str(x.get("text", "")))
        else:
            out.append("")
    out += [""] * (n - len(out))
    return out


class ReasonPolisher:
    """在线润色器：默认只读缓存，未命中直接回退模板，绝不阻塞推荐请求。"""

    def __init__(self, cfg: dict[str, Any]):
        self.cfg = cfg
        self.client = LLMClient(cfg)
        self.max_chars = int(get(cfg, "reason.llm.max_chars", 120))
        self.allow_live = bool(get(cfg, "reason.allow_online_call", False))
        self.system_override = str(get(cfg, "reason.llm.system_prompt", "") or "")
        self.signature = stable_hash(
            json.dumps({
                "endpoint": self.client.endpoint, "model": self.client.model,
                "key_env": self.client.api_key_env, "cache": str(self.client.cache_path),
                "allow_live": self.allow_live, "max_chars": self.max_chars,
                "max_tokens": self.client.max_tokens, "temperature": self.client.temperature,
                "rpm": self.client.rpm, "tpm": self.client.tpm,
                "weekly": self.client.weekly_tokens,
                "usage": str(self.client.usage_path),
                "system": self.system_override,
            }, ensure_ascii=False, sort_keys=True, default=str))

    def system_prompt(self, context: dict[str, Any] | None = None) -> str:
        if self.system_override:
            return self.system_override
        if context is None:
            return SYSTEM_BATCH
        return SYSTEM_SINGLE.format(cand_title=context["cand"].get("title", "推荐作品"))

    def polish_one(self, base: str, evidences: list[Any], context: dict[str, Any],
                   *, force_live: bool = False) -> tuple[str, str]:
        """返回 ``(文案, 来源)``，来源 ∈ template / llm_cache / llm_live。"""
        # 缓存键与数字白名单一律以实际待改写文本为准，避免上下文与文本不一致
        context = {**context, "template": base}
        key = cache_key(context, self.client.model)
        hit = self.client.cache_get(key)
        if hit:
            return hit, "llm_cache"
        if not (self.allow_live or force_live):
            return base, "template"
        try:
            raw, source = self.client.chat(
                self.system_prompt(context), user_prompt_single(context),
                cache_key=None, use_cache=False)
            ok, result = validate_polish(raw, context, self.max_chars)
            if not ok:
                return base, "template"
            self.client.cache_set(key, result)
            self.client.save_cache()
            return result, source
        except Exception:
            return base, "template"


_INSTANCES: dict[str, ReasonPolisher] = {}
_INSTALLED_KEY = ""


def get_polisher(cfg: dict[str, Any]) -> ReasonPolisher:
    p = ReasonPolisher(cfg)
    if p.signature not in _INSTANCES:
        _INSTANCES[p.signature] = p
    return _INSTANCES[p.signature]


def ensure_installed(cfg: dict[str, Any]) -> ReasonPolisher:
    """把 ``llm`` provider 注册进 reason._POLISHERS（延迟导入，避免循环引用）。"""
    global _INSTALLED_KEY
    p = get_polisher(cfg)
    if _INSTALLED_KEY != p.signature:
        from .reason import register_polisher
        register_polisher("llm", lambda base, ev, ctx: p.polish_one(base, ev, ctx))
        _INSTALLED_KEY = p.signature
    return p


def _call_polisher(fn: Callable[..., Any], base: str, ev: list[Any],
                   ctx: dict[str, Any]) -> Any:
    """兼容旧的两参数签名 ``fn(base, evidences)`` 与新的三参数签名。"""
    try:
        n_params = len(inspect.signature(fn).parameters)
    except (TypeError, ValueError):
        n_params = 2
    return fn(base, ev, ctx) if n_params >= 3 else fn(base, ev)


def polish_batch(polisher: ReasonPolisher, pairs: list[dict[str, Any]],
                 batch_size: int = 6) -> list[dict[str, Any]]:
    """离线批量预生成：合并多条到一次请求，逐条校验后写入共享缓存。"""
    results: list[dict[str, Any]] = []
    todo: list[dict[str, Any]] = []
    for p in pairs:
        hit = polisher.client.cache_get(p["key"])
        if hit:
            results.append({**p, "text": hit, "status": "cached",
                            "source": "llm_cache", "note": ""})
        else:
            todo.append(p)
    ok, why = polisher.client.available()
    if not ok:
        for p in todo:
            results.append({**p, "text": p["base"], "status": "unavailable",
                            "source": "template", "note": why})
        return results
    for start in range(0, len(todo), max(1, batch_size)):
        chunk = todo[start:start + max(1, batch_size)]
        contexts = [p["context"] for p in chunk]
        note = ""
        texts: list[str] = []
        try:
            raw, _ = polisher.client.chat(
                polisher.system_prompt(None), user_prompt_batch(contexts),
                cache_key=None, use_cache=False)
            texts = parse_batch(raw, len(chunk))
        except Exception as exc:
            note = str(exc)
            texts = [""] * len(chunk)
        for p, raw_text in zip(chunk, texts):
            why_one = note
            ok2, result = validate_polish(raw_text, p["context"], polisher.max_chars)
            if ok2 and not why_one:
                polisher.client.cache_set(p["key"], result)
                results.append({**p, "text": result, "status": "polished",
                                "source": "llm_live", "note": ""})
            else:
                results.append({**p, "text": p["base"], "status": "fallback",
                                "source": "template",
                                "note": why_one or result})
    polisher.client.save_cache()
    return results
