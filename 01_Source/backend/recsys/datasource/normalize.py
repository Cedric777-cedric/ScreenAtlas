"""字段归一 + 清洗 + 校验报告：把 A 同学的任意表结构收敛成 list[Work]。

关键容错（对应 A 的验收标准「缺失信息有统一处理方式，不会导致程序报错」）：
- 列名中英文/别名/多余符号自动映射，未识别列进 extra 不丢弃；
- 列表字段支持 list、JSON 字符串、以及「、,，;；/|」分隔的字符串；
- 评分支持 8.5 / 8.5分 / 8.5/10 / 85% / 百分制，多来源分别保存；
- 年份从任意日期字符串提取；
- form / presentation / genres 三维混用会自动拆分、纠正并给出警告；
- 任何一条记录解析失败都只记录、不中断。
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import get
from ..contract import (FIELD_ALIASES, LIST_FIELDS, PRES_LIVE, UNKNOWN,
                        Rating, Source, Work)
from ..taxonomy import Taxonomy
from ..utils import norm_text, normalize_key, stable_hash, fingerprint

_SPLIT_RE = re.compile(r"[、,，;；/|｜\n\r\t]+")
_YEAR_RE = re.compile(r"(1[89]\d{2}|20\d{2}|21\d{2})")
_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")
_JSON_LIST_HINT = re.compile(r"^\s*[\[{]")
# 需要原样保留到 Work.extra 的字段（C 用于作品核验、双平台评分展示与来源追溯）
_KEEP_RAW_KEYS = {normalize_key(x) for x in (
    "detail_url", "imdb_id", "imdb_score", "imdb_votes", "tmdb_score",
    "source_url", "source_name", "source_id", "retrieved_at",
    "regions", "languages", "directors", "cast", "medium", "category", "aliases",
)}

# 先到先得地建立 别名 -> 规范字段 索引（避免「原名」这类多义别名被覆盖）
_ALIAS_INDEX: dict[str, str] = {}
for _canon, _aliases in FIELD_ALIASES.items():
    for _a in _aliases:
        _k = normalize_key(_a)
        if _k and _k not in _ALIAS_INDEX:
            _ALIAS_INDEX[_k] = _canon
_ALIAS_BY_LEN = sorted(_ALIAS_INDEX, key=len, reverse=True)

CANONICAL_FIELDS = list(FIELD_ALIASES.keys()) + ["people", "ratings", "source", "concepts", "category"]


def map_columns(columns: list[str]) -> tuple[dict[str, str], list[str]]:
    """返回 (原始列名 -> 规范字段名, 未识别列名列表)。"""
    mapping: dict[str, str] = {}
    unmapped: list[str] = []
    for col in columns:
        k = normalize_key(col)
        if not k:
            continue
        hit = _ALIAS_INDEX.get(k)
        if hit is None:
            # 二级匹配：列名里包含别名（如「评分(豆瓣)」「作品ID_主键」）
            for alias in _ALIAS_BY_LEN:
                if len(alias) >= 2 and alias in k:
                    hit = _ALIAS_INDEX[alias]
                    break
        if hit:
            mapping[col] = hit
        else:
            unmapped.append(col)
    return mapping, unmapped


def infer_dimension_columns(records: list[dict[str, Any]], colmap: dict[str, str],
                            taxonomy: Taxonomy) -> tuple[dict[str, str], list[str]]:
    """按取值内容判定含混列到底属于哪个维度。

    典型场景：A 的 ``medium`` 存的是「真人/动画」（表现形式），但别的来源可能用
    ``medium`` 存「电影/剧集」；``category`` 可能是组合类别「动画剧集」，
    也可能其实就是内容类型。仅凭列名猜会破坏三维分离，因此抽样按值域判定，
    修正结果写进校验报告，可人工复核。
    """
    notes: list[str] = []
    for col, canon in list(colmap.items()):
        if canon not in ("form", "presentation", "category", "genres"):
            continue
        vals: list[str] = []
        for rec in records[:200]:
            for x in _as_list(rec.get(col))[:3]:
                k = normalize_key(x)
                if k and k not in vals:
                    vals.append(k)
            if len(vals) >= 24:
                break
        if len(vals) < 2:
            continue
        n_form = sum(1 for v in vals if taxonomy.form(v) != UNKNOWN)
        n_pres = sum(1 for v in vals if taxonomy.presentation(v) != UNKNOWN)
        n_genre = sum(1 for v in vals if v in taxonomy.genre_map)
        new = canon
        if canon == "presentation" and n_form >= 2 and n_form > n_pres * 2:
            new = "form"
        elif canon == "form" and n_pres >= 2 and n_pres > n_form * 2:
            new = "presentation"
        elif canon == "category" and n_genre >= 2 and n_genre > max(n_form, n_pres):
            new = "genres"
        elif canon == "genres" and (n_form + n_pres) >= 2 \
                and (n_form + n_pres) > len(vals) * 0.8:
            new = "presentation" if n_pres >= n_form else "form"
        if new != canon:
            colmap[col] = new
            notes.append(f"列「{col}」按取值判定为 {new}（原按列名映射为 {canon}）")
    return colmap, notes


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        out = []
        for v in value:
            if isinstance(v, dict):
                v = v.get("name") or v.get("value") or v.get("tag") or ""
            out.extend(_as_list(v))
        return [norm_text(x) for x in out if norm_text(x)]
    if isinstance(value, dict):
        return [norm_text(v) for v in value.values() if norm_text(v)]
    s = norm_text(value)
    if not s or s.lower() in ("nan", "none", "null", "n/a", "无", "-", "未知"):
        return []
    if _JSON_LIST_HINT.match(s):
        try:
            return _as_list(json.loads(s))
        except (json.JSONDecodeError, TypeError):
            pass
    return [norm_text(x) for x in _SPLIT_RE.split(s) if norm_text(x)]


def _first(buckets: dict[str, list[tuple[str, Any]]], key: str) -> Any:
    for _, v in buckets.get(key, []):
        if v is not None and norm_text(v):
            return v
    return None


def _all(buckets: dict[str, list[tuple[str, Any]]], key: str) -> list[tuple[str, Any]]:
    return buckets.get(key, [])


def _merge_list(buckets, key: str) -> list[str]:
    out: list[str] = []
    for _, v in _all(buckets, key):
        for x in _as_list(v):
            if x not in out:
                out.append(x)
    return out


def parse_year(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, int) and 1800 <= value <= 2200:
        return value
    m = _YEAR_RE.search(str(value))
    return int(m.group(1)) if m else None


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    if not s:
        return None
    m = _NUM_RE.search(s)
    return float(m.group()) if m else None


def parse_votes(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    s = str(value).replace(",", "").strip()
    m = _NUM_RE.search(s)
    if not m:
        return None
    n = float(m.group())
    if "万" in s:
        n *= 10000
    elif "亿" in s:
        n *= 100000000
    elif "k" in s.lower():
        n *= 1000
    return int(n)


def parse_rating(raw: Any, source: str = "", scale_hint: float = 10.0,
                 votes: int | None = None, url: str = "") -> Rating | None:
    """把任意写法的评分归一到 0-10，同时保留原始字符串便于核验。"""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    if isinstance(raw, dict):
        return Rating(
            source=norm_text(raw.get("source") or raw.get("来源") or source),
            score=_to_float(raw.get("score") or raw.get("评分") or raw.get("value")),
            raw_score=norm_text(raw.get("raw") or raw.get("value") or raw),
            scale=float(raw.get("scale") or raw.get("满分") or scale_hint),
            votes=parse_votes(raw.get("votes") or raw.get("评分人数")),
            url=norm_text(raw.get("url") or url),
        )
    s = norm_text(raw)
    val = _to_float(s.split("/")[0])
    if val is None:
        return None
    scale = scale_hint
    if "/" in s:
        tail = _to_float(s.split("/", 1)[1])
        if tail and tail > 0:
            scale = tail
    if "%" in s:
        scale = 100.0
    if "分制" in s or "满分" in s:
        m = _NUM_RE.search(s.split("/")[-1])
        if m and 2 <= float(m.group()) <= 1000:
            scale = float(m.group())
    score = val / scale * 10.0 if scale != 10.0 else val
    if score > 10 and val <= 100:      # 未标注的百分制兜底
        score = val / 10.0
    score = max(0.0, min(10.0, score))
    return Rating(source=source or "默认来源", score=round(score, 2),
                  raw_score=s, scale=scale, votes=votes, url=url)


def _rating_label(col: Any, source_name: str) -> str:
    """把评分列名转成可读来源名，保证 IMDb / TMDB 双平台分数分别展示。"""
    c = normalize_key(col)
    for token, label in (("imdb", "IMDb"), ("tmdb", "TMDB"),
                         ("douban", "豆瓣"), ("rottentomatoes", "烂番茄"),
                         ("metacritic", "Metacritic")):
        if token in c:
            return label
    return source_name


@dataclass
class ValidationReport:
    source: str = ""
    fingerprint: str = ""
    generated_at: str = ""
    n_records: int = 0
    n_works: int = 0
    field_coverage: dict[str, dict[str, Any]] = field(default_factory=dict)
    category_distribution: dict[str, int] = field(default_factory=dict)
    form_distribution: dict[str, int] = field(default_factory=dict)
    presentation_distribution: dict[str, int] = field(default_factory=dict)
    top_genres: list[list[Any]] = field(default_factory=list)
    column_mapping: dict[str, str] = field(default_factory=dict)
    unmapped_columns: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    warnings_total: int = 0
    errors: list[str] = field(default_factory=list)
    duplicate_ids: list[str] = field(default_factory=list)
    duplicate_titles: list[str] = field(default_factory=list)
    unknown_category_count: int = 0
    dimension_tokens_removed: int = 0
    column_inferences: list[str] = field(default_factory=list)

    def warn(self, msg: str) -> None:
        self.warnings_total += 1
        if len(self.warnings) < 200:
            self.warnings.append(msg)

    def to_dict(self) -> dict[str, Any]:
        from dataclasses import asdict
        return asdict(self)

    def summary(self) -> str:
        cats = "，".join(f"{k} {v}" for k, v in self.category_distribution.items())
        return (f"记录 {self.n_records} 条 -> 作品 {self.n_works} 部 | "
                f"类别分布: {cats or '无'} | 警告 {self.warnings_total} 条 | "
                f"错误 {len(self.errors)} 条 | 维度未标注 {self.unknown_category_count} 部")


_SERIES_TAIL = re.compile(
    r"\s+(?:part|chapter|season|volume|vol\.?|episode)\s*[\divx]{1,4}$"
    r"|\s+[\divx]{1,4}$"
    r"|[:：]\s*.+$"
    r"|\s+[-–—]\s*.+$", re.IGNORECASE)


def _series_base(title: str) -> str:
    """从「续集编号 / 冒号副标题」推断系列名；无续集特征则返回空。"""
    t = norm_text(title)
    m = _SERIES_TAIL.search(t)
    if not m:
        return ""
    base = t[:m.start()].strip(" -:：,，")
    return base if len(base) >= 5 else ""


def derive_series(works: list[Work], cfg: dict[str, Any] | None = None) -> int:
    """A 未提供 series 字段时，按标题保守派生，供同系列抑制与「系列扎堆」指标使用。

    只有当至少两部作品共享同一 base 时才赋值，避免把单部作品误标成系列；
    已在数据中显式给出 series 的作品一律不覆盖。
    """
    if not get(cfg or {}, "data.derive_series", True):
        return 0
    bases = {w.work_id: b for w in works
             if not w.series and (b := _series_base(w.title))}
    counts = Counter(normalize_key(b) for b in bases.values())
    # 「续集标题」与「无编号的原作标题」也构成同系列（如 Dragon 2 / Dragon）
    title_keys = {normalize_key(w.title) for w in works}
    n = 0
    for w in works:
        if w.series or w.work_id not in bases:
            continue
        key = normalize_key(bases[w.work_id])
        if counts[key] >= 2 or key in title_keys:
            w.series = bases[w.work_id]
            n += 1
    return n


def normalize_records(records: list[dict[str, Any]], taxonomy: Taxonomy,
                      cfg: dict[str, Any] | None = None,
                      source_path: str | Path | None = None) -> tuple[list[Work], ValidationReport]:
    cfg = cfg or {}
    strict = bool(get(cfg, "data.strict", False))
    id_fallback = get(cfg, "data.id_fallback", "title_norm")

    columns: list[str] = []
    for r in records[:200]:
        for k in r:
            if k not in columns:
                columns.append(k)
    colmap, unmapped = map_columns(columns)
    colmap, inferences = infer_dimension_columns(records, colmap, taxonomy)

    rep = ValidationReport(
        source=str(source_path or "memory"),
        fingerprint=fingerprint(source_path) if source_path else "memory",
        generated_at=datetime.now().isoformat(timespec="seconds"),
        n_records=len(records),
        column_mapping={str(k): v for k, v in colmap.items()},
        unmapped_columns=[str(x) for x in unmapped],
        column_inferences=inferences,
    )
    if unmapped:
        rep.warn("未识别列（已保留到 extra，不影响推荐）: " + "、".join(map(str, unmapped[:20])))
    for note in inferences:
        rep.warn("维度判定: " + note)

    works: list[Work] = []
    seen_ids: set[str] = set()
    seen_titles: dict[tuple[str, int | None], str] = {}
    coverage: dict[str, int] = defaultdict(int)

    for idx, rec in enumerate(records):
        try:
            buckets: dict[str, list[tuple[str, Any]]] = defaultdict(list)
            extras: dict[str, Any] = {}
            for col, val in rec.items():
                canon = colmap.get(col)
                if canon:
                    buckets[canon].append((str(col), val))
                elif col is not None:
                    extras[str(col)] = val

            # --- 基础字段 ---
            title = norm_text(_first(buckets, "title"))
            if not title:
                title = f"未命名作品-{idx + 1}"
                rep.warn(f"第 {idx + 1} 条缺少名称，已用占位标题代替")
            aliases = _merge_list(buckets, "aliases")
            synopsis = norm_text(_first(buckets, "synopsis"))
            if len(synopsis) < 5:
                rep.warn(f"「{title}」简介过短或缺失，文本特征将主要依赖标签与关键词")

            genres_raw = _merge_list(buckets, "genres")
            keywords = _merge_list(buckets, "keywords")
            form_raw = _first(buckets, "form")
            pres_raw = _first(buckets, "presentation")
            # 组合类别（如「动画剧集」）只作维度推断依据，绝不混进内容类型
            category_raw = " ".join(_merge_list(buckets, "category"))

            # --- 分类维度：拆分混合值、纠正维度混用 ---
            genres_clean, dim_warns = taxonomy.clean_dimension("genres", genres_raw)
            for msg in dim_warns:
                if "混入了维度词" in msg:
                    rep.dimension_tokens_removed += 1
                else:
                    rep.warn(f"「{title}」{msg}")
            # 「动画剧集」「真人电影」这类组合类别值：从内容类型里取出，用作类别推断依据
            combo_categories: list[str] = []
            kept_genres: list[str] = []
            for g in genres_clean:
                # 已归一到受控题材词表的值（如「真人秀」）绝不因含「真人」二字
                # 被误判成组合类别，否则内容类型会被错误清空
                if normalize_key(g) in taxonomy.genre_map:
                    kept_genres.append(g)
                    continue
                f2, p2 = taxonomy.split_form_presentation(g)
                k = normalize_key(g)
                if (f2 != UNKNOWN or p2 != UNKNOWN) and any(t in k for t in taxonomy.dimension_tokens):
                    combo_categories.append(g)
                else:
                    kept_genres.append(g)
            genres_clean = kept_genres
            fallback = " ".join([category_raw] + combo_categories + [title] + genres_raw[:3])
            form, presentation, cat_warns = taxonomy.resolve_category(form_raw, pres_raw, fallback)
            for msg in cat_warns:
                rep.warn(f"「{title}」{msg}")
            # 从被移除的维度词 / 组合类别里补回缺失的形态与表现形式
            for g in genres_raw + combo_categories:
                if normalize_key(g) in taxonomy.dimension_tokens or g in combo_categories:
                    f2, p2 = taxonomy.split_form_presentation(g)
                    if form == UNKNOWN and f2 != UNKNOWN:
                        form = f2
                    if presentation == UNKNOWN and p2 != UNKNOWN:
                        presentation = p2
            if form == UNKNOWN or presentation == UNKNOWN:
                rep.unknown_category_count += 1

            # --- 人员 ---
            people: dict[str, list[str]] = {}
            for col in ("director", "writer", "cast", "producer"):
                vals = _merge_list(buckets, col)
                if vals:
                    people[col] = vals
            for _, v in _all(buckets, "people"):
                if isinstance(v, dict):
                    src = v
                elif isinstance(v, str) and _JSON_LIST_HINT.match(v):
                    try:
                        src = json.loads(v)
                    except json.JSONDecodeError:
                        continue
                else:
                    continue
                if isinstance(src, dict):
                    for role, names in src.items():
                        canon_role = taxonomy.role(role)
                        people.setdefault(canon_role, [])
                        for n in _as_list(names):
                            if n not in people[canon_role]:
                                people[canon_role].append(n)

            # --- 评分：不同来源分别保存 ---
            ratings: list[Rating] = []
            rating_pairs = _all(buckets, "rating")
            vote_map: dict[str, int | None] = {}
            for col, v in _all(buckets, "rating_votes"):
                vote_map[str(col)] = parse_votes(v)
            source_name = norm_text(_first(buckets, "source_name")) or "默认来源"
            source_url = norm_text(_first(buckets, "source_url"))
            scale_hint = _to_float(_first(buckets, "rating_scale")) or 10.0
            for col, raw in rating_pairs:
                votes = vote_map.get(str(col))
                if votes is None and vote_map:
                    votes = next(iter(vote_map.values()))
                # A 的交付口径：票数只与 IMDb 分数配对，TMDB 分数不继承票数
                if "tmdb" in normalize_key(col):
                    votes = None
                r = parse_rating(raw, source=_rating_label(col, source_name),
                                 scale_hint=scale_hint,
                                 votes=votes, url=source_url)
                if r:
                    ratings.append(r)
            for _, v in _all(buckets, "ratings"):
                items = v
                if isinstance(v, str):
                    try:
                        items = json.loads(v)
                    except json.JSONDecodeError:
                        items = [v]
                if isinstance(items, dict):
                    items = [items]
                for item in items or []:
                    if isinstance(item, dict):
                        ratings.append(parse_rating(item, source=source_name) or Rating())
                    else:
                        r = parse_rating(item, source=source_name)
                        if r:
                            ratings.append(r)

            # --- 来源 ---
            src = Source(name=source_name,
                         source_id=norm_text(_first(buckets, "source_id")),
                         url=source_url,
                         fetched_at=norm_text(_first(buckets, "fetched_at")))
            for _, v in _all(buckets, "source"):
                if isinstance(v, dict):
                    src.name = norm_text(v.get("name") or src.name)
                    src.source_id = norm_text(v.get("source_id") or src.source_id)
                    src.url = norm_text(v.get("url") or src.url)
                    src.fetched_at = norm_text(v.get("fetched_at") or src.fetched_at)
                    src.extra = {k: val for k, val in v.items()
                                 if k not in ("name", "source_id", "url", "fetched_at")}

            # --- ID：全局统一，缺失时稳定兜底 ---
            wid = norm_text(_first(buckets, "work_id"))
            if not wid:
                if id_fallback == "source" and (src.name or src.source_id):
                    wid = stable_hash(src.name, src.source_id)
                else:
                    wid = "w_" + stable_hash(normalize_key(title), parse_year(_first(buckets, "year")) or "")
                rep.warn(f"「{title}」缺少 work_id，已生成稳定 ID {wid}")
            if wid in seen_ids:
                rep.duplicate_ids.append(wid)
                rep.warn(f"重复 work_id「{wid}」，保留首条")
                continue
            seen_ids.add(wid)

            year = parse_year(_first(buckets, "year"))
            tk = (normalize_key(title), year)
            if tk in seen_titles:
                rep.duplicate_titles.append(f"{title} ({year})")
                rep.warn(f"疑似重复作品「{title}」，与 {seen_titles[tk]} 同名同年，已保留两条并标记")
            else:
                seen_titles[tk] = wid

            # 数组型地区/语言：取首个标准值展示，空数组收敛为空字符串（不产生假覆盖率）
            region_vals = _merge_list(buckets, "region")
            language_vals = _merge_list(buckets, "language")
            region = taxonomy.region(region_vals[0]) if region_vals else ""
            language = "、".join(language_vals[:3])
            # 保留原始核验字段，供 C 展示「数据集入口 / IMDb 作品页 / 双平台分数」
            for col, val in rec.items():
                if normalize_key(col) in _KEEP_RAW_KEYS:
                    extras.setdefault(str(col), val)
            ext_id = norm_text(_first(buckets, "external_id"))
            if ext_id:
                extras.setdefault("external_id", ext_id)

            work = Work(
                work_id=wid, title=title, aliases=aliases,
                form=form, presentation=presentation,
                genres=[taxonomy.genre(g) for g in genres_clean],
                synopsis=synopsis, keywords=keywords,
                year=year,
                region=region,
                language=language,
                people=people, ratings=ratings, source=src,
                series=norm_text(_first(buckets, "series")),
                runtime=norm_text(_first(buckets, "runtime")),
                poster_url=norm_text(_first(buckets, "poster_url")),
                extra=extras,
            )
            works.append(work)

            # 覆盖率统计
            for fld, ok in (
                ("title", bool(title)), ("aliases", bool(aliases)), ("synopsis", len(synopsis) >= 5),
                ("form", form != UNKNOWN), ("presentation", presentation != UNKNOWN),
                ("genres", bool(work.genres)), ("keywords", bool(keywords)),
                ("year", year is not None), ("region", bool(work.region)),
                ("language", bool(work.language)), ("people", bool(people)),
                ("ratings", bool(ratings)), ("source_url", bool(src.url)),
                ("source_id", bool(src.source_id)), ("series", bool(work.series)),
                ("poster_url", bool(work.poster_url)),
            ):
                if ok:
                    coverage[fld] += 1
        except Exception as exc:  # 单条记录失败不影响整体
            rep.errors.append(f"第 {idx + 1} 条解析失败: {type(exc).__name__}: {exc}")
            if strict:
                raise

    derived = derive_series(works, cfg)
    # series 派生发生在逐条解析之后，覆盖率需按最终结果重算
    coverage["series"] = sum(1 for w in works if w.series)
    if derived:
        rep.warn(f"数据源未提供 series；已从标题保守派生 {derived} 部作品的系列归属"
                 "（供同系列抑制与「系列扎堆」指标使用）")
    if rep.dimension_tokens_removed:
        rep.warn(f"内容类型中检测到维度词共 {rep.dimension_tokens_removed} 处，"
                 "已按三维分离规则移出（属既定口径差异，非数据错误）")

    n = max(1, len(works))
    rep.n_works = len(works)
    rep.field_coverage = {
        f: {"present": coverage[f], "missing": len(works) - coverage[f],
            "ratio": round(coverage[f] / n, 4)}
        for f in ("title", "aliases", "synopsis", "form", "presentation", "genres",
                  "keywords", "year", "region", "language", "people", "ratings",
                  "source_url", "source_id", "series", "poster_url")
    }
    rep.category_distribution = dict(Counter(w.display_category for w in works).most_common())
    rep.form_distribution = dict(Counter(w.form for w in works).most_common())
    rep.presentation_distribution = dict(Counter(w.presentation for w in works).most_common())
    rep.top_genres = [[g, c] for g, c in Counter(g for w in works for g in w.genres).most_common(25)]
    return works, rep
