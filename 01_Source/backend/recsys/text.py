"""文本层：可插拔分词、字段加权文档构建、停用词与概念词典增强。

对外只暴露两件事：
    build_document(work, ctx) -> dict[token, weight]   用于文本向量方案
    build_tag_vector(work, ctx) -> dict[tag, weight]   用于基础标签相似度方案
_ctx 由 representation/features.py 构造并注入，算法层不直接依赖具体分词实现。
"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any, Iterable

from .contract import Work
from .taxonomy import Taxonomy
from .utils import norm_text, normalize_key, try_import

_CJK_RUN = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]+")
_LATIN_RUN = re.compile(r"[A-Za-z][A-Za-z0-9_\-']*")
_DIGIT_RUN = re.compile(r"\d{2,4}")


class Tokenizer(ABC):
    name = "base"

    @abstractmethod
    def tokenize(self, text: str) -> list[str]:
        ...

    def tokenize_many(self, texts: Iterable[str]) -> list[str]:
        out: list[str] = []
        for t in texts:
            out.extend(self.tokenize(t))
        return out


class CharBigramTokenizer(Tokenizer):
    """默认分词器：中文单字 + 相邻双字 + 英文词 + 数字。

    零第三方依赖，对中文短文本（简介/标签）稳定；双字组合能保留大部分词义，
    且天然容忍「机器人 / 机械人」这类未登录词。
    """

    name = "char_bigram"

    def tokenize(self, text: str) -> list[str]:
        if not text:
            return []
        out: list[str] = []
        for run in _CJK_RUN.findall(text):
            out.extend(run)
            if len(run) >= 2:
                out.extend(run[i:i + 2] for i in range(len(run) - 1))
                if len(run) >= 3:
                    out.extend(run[i:i + 3] for i in range(len(run) - 2))
        for w in _LATIN_RUN.findall(text):
            if len(w) >= 2:
                out.append(w.lower())
        for d in _DIGIT_RUN.findall(text):
            out.append(d)
        return out


class EnglishAwareTokenizer(Tokenizer):
    """中英混合分词器（真实英文简介场景的默认选择）。

    中文走单字 + 双字 + 三字组合（容忍未登录词）；英文走整词 + 轻量词干
    （复数 / -ing / -ed / -ly），让 dragons / dragon、powers / power 落在同一维。
    纯标准库、无模型、可复现，且对中文数据的行为与原分词器完全一致。
    """

    name = "english"

    @staticmethod
    def _stem(w: str) -> str:
        if len(w) <= 4:
            return w
        for suf, rep in (("ies", "y"), ("ing", ""), ("ed", ""),
                         ("es", ""), ("s", ""), ("ly", "")):
            if w.endswith(suf) and len(w) - len(suf) >= 3:
                stem = w[: -len(suf)] + rep
                # running -> runn -> run；保留 ss/ll 这类合法双写
                if (len(stem) > 4 and stem[-1] == stem[-2]
                        and stem[-1] not in "aeioulsw"):
                    stem = stem[:-1]
                return stem
        return w

    def tokenize(self, text: str) -> list[str]:
        if not text:
            return []
        out: list[str] = []
        for run in _CJK_RUN.findall(text):
            out.extend(run)
            if len(run) >= 2:
                out.extend(run[i:i + 2] for i in range(len(run) - 1))
                if len(run) >= 3:
                    out.extend(run[i:i + 3] for i in range(len(run) - 2))
        for w in _LATIN_RUN.findall(text):
            w = w.lower().strip("-'")
            if len(w) >= 3:
                out.append(self._stem(w))
        for d in _DIGIT_RUN.findall(text):
            out.append(d)
        return out


class JiebaTokenizer(Tokenizer):
    """可选分词器：安装 jieba 后自动可用，效果优于字符 n-gram。"""

    name = "jieba"

    def __init__(self):
        jieba = try_import("jieba")
        if jieba is None:
            raise ImportError("使用 jieba 分词器需要先安装: pip install jieba")
        self._jieba = jieba

    def tokenize(self, text: str) -> list[str]:
        if not text:
            return []
        return [t.strip().lower() for t in self._jieba.cut(text)
                if t.strip() and not t.strip().isspace()]


class WhitespaceTokenizer(Tokenizer):
    """英文/已分好词的数据可选用。"""

    name = "whitespace"

    def tokenize(self, text: str) -> list[str]:
        return [w.lower() for w in re.split(r"\s+", text or "") if len(w) >= 2]


TOKENIZERS: dict[str, type[Tokenizer]] = {
    CharBigramTokenizer.name: CharBigramTokenizer,
    EnglishAwareTokenizer.name: EnglishAwareTokenizer,
    JiebaTokenizer.name: JiebaTokenizer,
    WhitespaceTokenizer.name: WhitespaceTokenizer,
}


def register_tokenizer(name: str, cls: type[Tokenizer]) -> None:
    """可拓展点：注册自定义分词器，然后在 config.text.tokenizer 里指定名字。"""
    TOKENIZERS[name] = cls


def build_tokenizer(cfg: dict[str, Any]) -> Tokenizer:
    from .config import get
    name = get(cfg, "text.tokenizer", "char_bigram")
    cls = TOKENIZERS.get(name)
    if cls is None:
        raise ValueError(f"未知分词器 {name}；可用: {sorted(TOKENIZERS)}")
    try:
        return cls()
    except ImportError as exc:
        # 可选依赖缺失时静默降级，保证「可独立运行」
        return CharBigramTokenizer()


@dataclass
class TextContext:
    """算法各层共享的上下文，避免在多个函数间反复传参。"""
    taxonomy: Taxonomy
    tokenizer: Tokenizer
    cfg: dict[str, Any]
    idf: dict[str, float] | None = None
    tag_idf: dict[str, float] | None = None
    concept_of: dict[str, list[str]] = None  # work_id -> 命中概念

    def weight(self, field: str) -> float:
        from .config import get
        return float(get(self.cfg, f"text.field_weights.{field}", 1.0))


def _stop(ctx: TextContext, tok: str) -> bool:
    return normalize_key(tok) in ctx.taxonomy.stopwords


def field_texts(work: Work) -> list[tuple[str, str]]:
    """把作品拆成带字段名的文本片段，权重在 config.text.field_weights 配置。"""
    return [
        ("title", work.title),
        ("aliases", " ".join(work.aliases)),
        ("synopsis", work.synopsis),
        ("genres", " ".join(work.genres)),
        ("keywords", " ".join(work.keywords)),
        ("people", " ".join(work.all_people)),
        ("region", work.region),
        ("series", work.series),
    ]


def build_document(work: Work, ctx: TextContext) -> dict[str, float]:
    """字段加权词袋：不同字段的同一个词权重累加。"""
    doc: dict[str, float] = defaultdict(float)
    for field, text in field_texts(work):
        w = ctx.weight(field)
        if not text or w <= 0:
            continue
        for tok in ctx.tokenizer.tokenize(text):
            # 结构化标签字段不过停用词：genre「家庭」/ 概念词本身有信号价值
            if field not in ("genres", "keywords") and _stop(ctx, tok):
                continue
            doc[tok] += w
    # 概念增强：把「措辞不同但主题相同」的词映射到同一个可解释概念 token
    from .config import get
    if get(ctx.cfg, "text.use_concept_alias", True):
        full_text = " ".join(t for _, t in field_texts(work))
        boost = float(get(ctx.cfg, "text.concept_boost", 1.5))
        for concept in ctx.taxonomy.concept_hits(full_text):
            doc[ctx.taxonomy.concept_token(concept)] += boost
    return dict(doc)


def extract_synopsis_keywords(work: Work, ctx: TextContext, top_n: int = 12) -> list[str]:
    """从简介中按 IDF 抽取关键词，供基础方案使用（任务书明确要求）。"""
    if not work.synopsis or not ctx.idf:
        return []
    counts: Counter[str] = Counter()
    for tok in ctx.tokenizer.tokenize(work.synopsis):
        if _stop(ctx, tok):
            continue
        counts[tok] += 1
    ranked = sorted(counts, key=lambda t: (ctx.idf.get(t, 1.0) * (1 + counts[t]), t), reverse=True)
    # 只保留 2 字以上的实词感 token，过滤纯单字噪声
    out = [t for t in ranked if len(t) >= 2][:top_n]
    if len(out) < top_n // 2:
        out += [t for t in ranked if len(t) == 1][:top_n - len(out)]
    return out


def build_tag_vector(work: Work, ctx: TextContext,
                     synopsis_keywords: list[str] | None = None) -> dict[str, float]:
    """基础方案的离散特征向量：标签 / 关键词 / 简介关键词 / 主创 / 元信息。"""
    from .config import get
    baseline = ctx.cfg.get("baseline", {})
    vec: dict[str, float] = defaultdict(float)
    tag_idf = ctx.tag_idf or {}
    power = float(baseline.get("tag_idf_power", 1.0))

    def add(prefix: str, values: Iterable[str], base: float = 1.0) -> None:
        for v in values:
            v = norm_text(v)
            if not v:
                continue
            key = f"{prefix}:{normalize_key(v)}"
            vec[key] += base * (tag_idf.get(key, 1.0) ** power)

    add("genre", work.genres, 1.0)
    add("kw", work.keywords, 1.2)
    if baseline.get("use_synopsis_keywords", True):
        add("syn", synopsis_keywords or [], 0.8)
    if baseline.get("use_people", True):
        add("person", work.all_people, 0.6)
    if baseline.get("use_meta", True):
        meta_w = float(baseline.get("meta_weight", 0.15))
        if work.year:
            add("decade", [f"{work.year // 10 * 10}s"], meta_w)
        if work.region:
            add("region", [work.region], meta_w)
        if work.form and work.form != "未知":
            add("form", [work.form], meta_w)
        if work.presentation and work.presentation != "未知":
            add("pres", [work.presentation], meta_w)
        if work.series:
            add("series", [work.series], meta_w)
    # 概念作为离散标签也是可解释的强特征
    for concept in (ctx.concept_of or {}).get(work.work_id, []):
        add("concept", [concept], 1.1)
    return dict(vec)
