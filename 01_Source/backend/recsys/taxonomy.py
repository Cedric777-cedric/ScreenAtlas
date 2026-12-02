"""分类规则引擎 + 领域词典。

职责：
1. 把 A 同学五花八门的取值归一到受控词表（电影/剧集、真人/动画、标准题材）。
2. 明确「同类 / 跨类」判定：默认同类 = form 与 presentation 均相同；
   跨类 = 组合类别不同。规则由 config.category.same_fields 驱动，可改。
3. 检测维度混用（例如把「动画」写进 genres，或 form 写成「科幻电影」）。
4. 概念词典：把措辞不同但主题相同的词映射到同一概念，用于语义增强与推荐理由。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable

from .config import DEFAULT_TAXONOMY
from .contract import (FORM_MOVIE, FORM_SERIES, PRES_ANIMATED, PRES_LIVE,
                       UNKNOWN, Work)
from .utils import normalize_key, norm_text

_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
_WORD_RE = re.compile(r"[a-z0-9]+")


class Taxonomy:
    def __init__(self, path: str | Path | None = None):
        with Path(path or DEFAULT_TAXONOMY).open("r", encoding="utf-8") as f:
            raw = json.load(f)
        self.raw = raw
        self.form_map = self._build_lookup(raw.get("form", {}))
        self.pres_map = self._build_lookup(raw.get("presentation", {}))
        self.genre_map = self._build_lookup(raw.get("genre_aliases", {}))
        self.region_map = self._build_lookup(raw.get("region_aliases", {}))
        self.role_map = self._build_lookup(raw.get("people_roles", {}))
        self.dimension_tokens = [normalize_key(x) for x in raw.get("dimension_tokens", [])]
        self.concepts: dict[str, list[str]] = raw.get("concept_aliases", {})
        # 中英文停用词合并为统一口径，并回写 raw 供理由层 / 产物元信息复用
        self.stopwords = set(normalize_key(x) for x in raw.get("stopwords", []))
        self.stopwords |= set(normalize_key(x) for x in raw.get("stopwords_en", []))
        self.raw["stopwords"] = sorted(self.stopwords)
        # 概念别名 -> 概念名 的反查表（保留原始词，便于在文本中匹配）
        self._alias_index: dict[str, str] = {}
        for concept, aliases in self.concepts.items():
            for a in [concept] + list(aliases):
                key = normalize_key(a)
                if key:
                    self._alias_index[key] = concept
        # 按长度降序，优先匹配长词，避免「人工智能」被「人工」截断
        self._alias_sorted = sorted(self._alias_index, key=len, reverse=True)

    @staticmethod
    def _build_lookup(mapping: dict[str, list[str]]) -> dict[str, str]:
        out: dict[str, str] = {}
        for canonical, aliases in mapping.items():
            out[normalize_key(canonical)] = canonical
            for a in aliases or []:
                out[normalize_key(a)] = canonical
        return out

    # ---------------- 归一 ----------------
    def form(self, value: Any) -> str:
        return self.form_map.get(normalize_key(value), UNKNOWN)

    def presentation(self, value: Any) -> str:
        return self.pres_map.get(normalize_key(value), UNKNOWN)

    def genre(self, value: Any) -> str:
        v = norm_text(value)
        if not v:
            return ""
        return self.genre_map.get(normalize_key(v), v)

    def region(self, value: Any) -> str:
        return self.region_map.get(normalize_key(value), norm_text(value))

    def role(self, value: Any) -> str:
        return self.role_map.get(normalize_key(value), norm_text(value) or "cast")

    def split_form_presentation(self, value: Any) -> tuple[str, str]:
        """从「动画电影」「真人剧集」「TV 动画」这类混合值里同时拆出两个维度。"""
        key = normalize_key(value)
        f, p = UNKNOWN, UNKNOWN
        for token, canonical in self.form_map.items():
            if token and token in key:
                f = canonical
                break
        for token, canonical in self.pres_map.items():
            if token and token in key:
                p = canonical
                break
        return f, p

    def resolve_category(self, form_raw: Any, pres_raw: Any,
                         fallback_text: str = "") -> tuple[str, str, list[str]]:
        """返回 (form, presentation, 警告列表)。

        兼容三种常见脏数据：
        - form 写成「动画电影」 -> 自动拆出 form=电影, presentation=动画
        - presentation 缺失但 form/标题里带「动画」 -> 从文本推断
        - form 缺失但 genres 里有「电影/剧集」等维度词 -> 移出 genres 并补到 form
        """
        warnings: list[str] = []
        f = self.form(form_raw)
        p = self.presentation(pres_raw)
        if (f == UNKNOWN or p == UNKNOWN) and form_raw:
            f2, p2 = self.split_form_presentation(form_raw)
            f = f if f != UNKNOWN else f2
            p = p if p != UNKNOWN else p2
            if p2 != UNKNOWN:
                warnings.append(f"form 字段为混合值「{norm_text(form_raw)}」，已拆分为 {f}/{p}")
        if (f == UNKNOWN or p == UNKNOWN) and pres_raw:
            f2, p2 = self.split_form_presentation(pres_raw)
            f = f if f != UNKNOWN else f2
            p = p if p != UNKNOWN else p2
        if f == UNKNOWN or p == UNKNOWN:
            f2, p2 = self.split_form_presentation(fallback_text)
            if f == UNKNOWN and f2 != UNKNOWN:
                f = f2
            if p == UNKNOWN and p2 != UNKNOWN:
                p = p2
        # 「真人」是默认表现形式：形态明确但未标注时按真人处理（并给出提示）
        if p == UNKNOWN and f != UNKNOWN:
            p = PRES_LIVE
            warnings.append("表现形式缺失，按「真人」兜底")
        return f, p, warnings

    def clean_dimension(self, dim: str, values: Iterable[str]) -> tuple[list[str], list[str]]:
        """检测并移出「混进内容类型的维度词」，返回 (干净值, 警告)。"""
        out, warns = [], []
        for v in values:
            k = normalize_key(v)
            if k in self.dimension_tokens:
                warns.append(f"内容类型中混入了维度词「{v}」，已移除（应由 form/presentation 表达）")
                continue
            out.append(self.genre(v))
        return _dedupe(out), warns

    # ---------------- 类别规则 ----------------
    def category_key(self, work: Work, same_fields: list[str] | None = None) -> tuple[str, ...]:
        fields = same_fields or ["form", "presentation"]
        vals = []
        for fld in fields:
            if fld == "form":
                vals.append(work.form)
            elif fld == "presentation":
                vals.append(work.presentation)
            elif fld in ("primary_genre", "genre"):
                vals.append(work.genres[0] if work.genres else UNKNOWN)
            else:
                vals.append(str(getattr(work, fld, UNKNOWN)))
        return tuple(vals)

    def category_label(self, key: tuple[str, ...], unknown_bucket: str = UNKNOWN) -> str:
        return " / ".join(x if x and x != UNKNOWN else unknown_bucket for x in key)

    def shared_dimensions(self, a: Work, b: Work, fields: list[str] | None = None) -> list[str]:
        fields = fields or ["form", "presentation"]
        return [f for f in fields if self._dim_value(a, f) == self._dim_value(b, f)
                and self._dim_value(a, f) != UNKNOWN]

    @staticmethod
    def _dim_value(w: Work, fld: str) -> str:
        if fld == "form":
            return w.form
        if fld == "presentation":
            return w.presentation
        if fld in ("primary_genre", "genre"):
            return w.genres[0] if w.genres else UNKNOWN
        return str(getattr(w, fld, UNKNOWN))

    # ---------------- 概念 ----------------
    def concept_hits(self, text: str) -> list[str]:
        """在一段文本里找出命中的概念（用于语义增强与推荐理由）。

        中文别名按子串匹配（保留原有对未登录词的容忍度）；
        拉丁别名按「整词 / 相邻双词」匹配，避免 war 命中 toward、
        ai 命中 said 这类英文子串误判。真实英文简介下这条规则很关键。
        """
        if not text:
            return []
        low = normalize_key(text)
        words = _WORD_RE.findall(str(text).casefold())
        tokens = set(words)
        tokens.update(a + b for a, b in zip(words, words[1:]))
        found: list[str] = []
        for alias in self._alias_sorted:
            if len(alias) < 2:
                continue
            if _CJK_RE.search(alias):
                hit = alias in low
            else:
                hit = alias in tokens or (len(alias) >= 6 and alias in low)
            if hit:
                c = self._alias_index[alias]
                if c not in found:
                    found.append(c)
        return found

    def concept_token(self, concept: str) -> str:
        return "\u0001concept:" + concept  # 私有前缀，避免与真实词冲突


def _dedupe(seq: Iterable[str]) -> list[str]:
    seen, out = set(), []
    for x in seq:
        k = normalize_key(x)
        if k and k not in seen:
            seen.add(k)
            out.append(x)
    return out
