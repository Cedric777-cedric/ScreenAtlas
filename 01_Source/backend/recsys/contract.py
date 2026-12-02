"""数据契约（Data Contract）——小组三方唯一需要共同遵守的约定。

本模块只定义「类型」与「字段名」，不做任何 I/O 或业务逻辑，
因此 A（数据）、B（算法）、C（展示）都可以直接 import 而不产生循环依赖。

设计原则
--------
1. 作品 ID 全局统一：work_id 为字符串，搜索 / 详情 / 推荐结果 / 网页跳转全部复用。
2. 三个维度严格分离，禁止混淆：
     form          作品形态：电影 / 剧集
     presentation  表现形式：真人 / 动画
     genres        内容类型：科幻 / 悬疑 / 爱情 ...
   「动画电影」「真人剧集」是 form × presentation 的组合，不是第三个维度。
3. 所有字段可缺失：缺失统一落到空值，程序绝不因此抛异常。
4. 保留来源信息用于推荐理由与口碑展示的可追溯性。
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

SCHEMA_VERSION = "1.0.0"

UNKNOWN = "未知"
FORM_MOVIE = "电影"
FORM_SERIES = "剧集"
PRES_LIVE = "真人"
PRES_ANIMATED = "动画"

LANE_SAME = "same"      # 同类推荐
LANE_CROSS = "cross"    # 跨类推荐
LANES = (LANE_SAME, LANE_CROSS)

STRATEGY_BASELINE = "baseline"   # 方案一：标签/关键词相似度
STRATEGY_VECTOR = "vector"       # 方案二：文本向量（LSA 语义）
STRATEGY_DIVERSE = "diverse"     # 方案三：向量 + 多样性重排
STRATEGIES = (STRATEGY_BASELINE, STRATEGY_VECTOR, STRATEGY_DIVERSE)

STRATEGY_LABELS = {
    STRATEGY_BASELINE: "基础相似推荐",
    STRATEGY_VECTOR: "文本向量推荐",
    STRATEGY_DIVERSE: "向量 + 多样性重排",
}


# ---------------------------------------------------------------------------
# 字段别名表：A 同学的数据列名可以五花八门，这里统一收敛到规范字段名。
# 小写后比较，忽略空格/下划线/连字符差异。
# ---------------------------------------------------------------------------
FIELD_ALIASES: dict[str, list[str]] = {
    "work_id": ["work_id", "workid", "id", "作品id", "作品编号", "编号", "movie_id",
                "item_id", "itemid", "title_id", "fid", "uuid", "douban_id", "tmdb_id"],
    "title": ["title", "name", "作品名称", "名称", "片名", "标题", "中文名", "原名", "标题名"],
    "aliases": ["aliases", "alias", "别名", "又名", "其他名称", "alternate_titles", "aka", "原名"],
    "form": ["form", "作品形态", "形态", "类型_形态", "work_form",
             "movie_or_series", "category_form", "is_series"],
    "presentation": ["presentation", "表现形式", "表现", "真人动画", "演出形式",
                     "work_presentation", "is_animation", "category_presentation", "medium"],
    "category": ["category", "组合类别", "展示类别", "display_category", "类别标签"],
    "genres": ["genres", "genre", "内容类型", "内容题材", "题材", "类型", "分类",
               "categories", "tags_genre", "genretype"],
    "external_id": ["imdb_id", "tmdb_id", "外部id", "外部编号", "外部标识", "external_id"],
    "synopsis": ["synopsis", "简介", "剧情简介", "故事简介", "描述", "梗概", "内容简介",
                 "description", "overview", "plot", "summary", "intro", "abstract"],
    "keywords": ["keywords", "keyword", "关键词", "标签", "主题词", "tags", "tag", "topics"],
    "year": ["year", "年份", "上映年份", "首播年份", "发行年份", "release_year", "date",
             "release_date", "上映时间", "首播时间"],
    "region": ["region", "地区", "国家", "国家地区", "产地", "country", "area", "countries"],
    "language": ["language", "语言", "语种", "lang", "languages"],
    "director": ["director", "导演", "监督", "导演名单", "directors"],
    "writer": ["writer", "编剧", "脚本", "原作", "writers", "screenplay"],
    "cast": ["cast", "主演", "演员", "演员表", "配音", "声优", "starring", "actors"],
    "producer": ["producer", "制片", "制作团队", "制作公司", "出品", "studio", "production"],
    "rating": ["rating", "评分", "来源评分", "口碑评分", "score", "rate", "douban_score",
               "imdb_rating", "average_rating", "rating_value"],
    "rating_votes": ["rating_votes", "评分人数", "评价人数", "votes", "vote_count", "rating_count"],
    "rating_scale": ["rating_scale", "评分制", "满分", "scale"],
    "source_name": ["source_name", "来源名称", "来源", "数据源", "source", "platform", "site"],
    "source_id": ["source_id", "来源id", "原始id", "原始编号", "origin_id", "raw_id"],
    "source_url": ["source_url", "来源链接", "链接", "url", "link", "href", "detail_url"],
    "fetched_at": ["fetched_at", "获取时间", "采集时间", "抓取时间", "crawl_time",
                   "updated_at", "retrieved_at", "retrieved_time", "snapshot_time"],
    "series": ["series", "系列", "所属系列", " franchise", "franchise", "collection", "saga"],
    "runtime": ["runtime", "时长", "片长", "集数", "集数时长", "duration", "episodes"],
    "poster_url": ["poster_url", "海报", "封面", "图片", "poster", "image", "cover", "img"],
}

# 列表型字段（分隔符字符串会被自动切开）
LIST_FIELDS = ("aliases", "genres", "keywords", "director", "writer", "cast", "producer")

# 推荐结果最小字段集（协作约定第 3 条）
RECOMMENDATION_REQUIRED_FIELDS = ("work_id", "score", "reason")


@dataclass
class Rating:
    """单条来源评分。不同来源分别保存，不预先混合。"""
    source: str = ""
    score: float | None = None       # 统一归一化到 0-10
    raw_score: str = ""              # 原始值，保留以便核验
    scale: float = 10.0
    votes: int | None = None
    url: str = ""


@dataclass
class Source:
    """来源与追溯信息。"""
    name: str = ""
    source_id: str = ""
    url: str = ""
    fetched_at: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Work:
    """一部作品（整部作品为单位，首版不推荐单集）。"""
    work_id: str
    title: str
    aliases: list[str] = field(default_factory=list)
    form: str = UNKNOWN
    presentation: str = UNKNOWN
    genres: list[str] = field(default_factory=list)
    synopsis: str = ""
    keywords: list[str] = field(default_factory=list)
    year: int | None = None
    region: str = ""
    language: str = ""
    people: dict[str, list[str]] = field(default_factory=dict)
    ratings: list[Rating] = field(default_factory=list)
    source: Source = field(default_factory=Source)
    series: str = ""
    runtime: str = ""
    poster_url: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    # ---- 派生属性（不持久化） ----
    @property
    def all_people(self) -> list[str]:
        out: list[str] = []
        for names in self.people.values():
            out.extend(names)
        return out

    @property
    def best_rating(self) -> float | None:
        vals = [r.score for r in self.ratings if r.score is not None]
        return round(sum(vals) / len(vals), 2) if vals else None

    @property
    def display_category(self) -> str:
        """展示类别 = 作品形态 × 表现形式，例如「动画剧集」「真人电影」。

        两栏规则也基于这两个维度，保证分类口径与展示口径完全一致。
        """
        f = self.form if self.form != UNKNOWN else "未标注形态"
        p = self.presentation if self.presentation != UNKNOWN else "未标注形式"
        return p + f

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Work":
        d = dict(d)
        people = d.pop("people", {}) or {}
        ratings = [Rating(**r) if isinstance(r, dict) else r
                   for r in (d.pop("ratings", []) or [])]
        source = d.pop("source", {}) or {}
        source = Source(**source) if isinstance(source, dict) else source
        known = {f for f in Work.__dataclass_fields__}  # type: ignore[attr-defined]
        extra = d.pop("extra", {}) or {}
        for k in list(d):
            if k not in known:
                extra[k] = d.pop(k)
        return Work(people=people, ratings=ratings, source=source, extra=extra, **d)


@dataclass
class Evidence:
    """推荐理由的一条可追溯证据。C 同学可据此做「点击查看理由」。"""
    type: str                 # shared_keyword / shared_genre / shared_people / shared_concept / category_shift / meta / score
    label: str                # 展示用短标签，如「悬疑」
    detail: str = ""          # 展示用说明
    weight: float = 0.0       # 该证据对得分的贡献（0-1）
    source_field: str = ""    # 来自哪个真实字段，保证可追溯


@dataclass
class Recommendation:
    """单条推荐结果。至少包含 work_id / score / reason（协作约定）。"""
    work_id: str
    title: str
    score: float
    reason: str
    lane: str = LANE_SAME
    rank: int = 0
    relevance: float = 0.0
    diversity_gain: float = 0.0
    category: str = ""
    evidence: list[Evidence] = field(default_factory=list)
    work: dict[str, Any] = field(default_factory=dict)  # 精简卡片信息，供前端直接渲染
    debug: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
