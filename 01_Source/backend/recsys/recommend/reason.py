"""推荐理由生成：全部基于真实字段，结构化证据可逐条追溯。

验收标准要求「推荐理由能够追溯到实际信息」，因此每条理由都附带 Evidence：
type / label / detail / weight / source_field，前端点击即可看到依据来自哪个字段。
大模型润色属于可选拓展（config.reason.polish_provider，内置 "llm" provider），
默认关闭：润色只重述模板、不改证据、失败静默回退，基础解释不依赖任何外部服务。
"""
from __future__ import annotations

from typing import Any, Callable

from ..config import get
from ..contract import LANE_SAME, Evidence, Work
from ..representation.features import FeatureSet
from ..taxonomy import Taxonomy
from ..utils import normalize_key

_POLISHERS: dict[str, Callable[..., Any]] = {}


def register_polisher(name: str, fn: Callable[..., Any]) -> None:
    """可拓展点：注册理由润色器。

    支持 ``fn(base, evidences)`` 或 ``fn(base, evidences, context)`` 两种签名；
    返回字符串，或 ``(字符串, 来源标记)``。抛异常会静默回退模板理由。
    内置 ``llm`` provider 见 ``recommend/polish.py``。
    """
    _POLISHERS[name] = fn


def _join(labels: list[str], limit: int = 3) -> str:
    xs = [f"「{x}」" for x in labels[:limit]]
    if not xs:
        return ""
    if len(xs) == 1:
        return xs[0]
    return "、".join(xs[:-1]) + "和" + xs[-1]


def collect_evidence(fs: FeatureSet, src_idx: int, cand_idx: int,
                     lane: str, relevance: float,
                     cfg: dict[str, Any] | None = None) -> list[Evidence]:
    cfg = cfg or fs.cfg
    a, b = fs.works[src_idx], fs.works[cand_idx]
    out: list[Evidence] = []

    def add(t: str, label: str, detail: str, w: float, field: str) -> None:
        out.append(Evidence(type=t, label=label, detail=detail,
                            weight=round(w, 4), source_field=field))

    # 1) 共同概念（主题级，最能解释「跨类但有关联」）
    ca = set(fs.concept_of.get(a.work_id, []))
    cb = set(fs.concept_of.get(b.work_id, []))
    for c in sorted(ca & cb):
        add("shared_concept", c, f"两部作品都涉及「{c}」主题", 0.95,
            "synopsis/genres/keywords（概念词典映射）")

    # 2) 共同关键词 / 内容类型
    for kw in sorted(set(a.keywords) & set(b.keywords)):
        add("shared_keyword", kw, f"关键词都包含「{kw}」", 0.85, "keywords")
    for g in sorted(set(a.genres) & set(b.genres)):
        add("shared_genre", g, f"内容类型都属于「{g}」", 0.80, "genres")

    # 3) 共同制作人员
    for p in sorted(set(a.all_people) & set(b.all_people)):
        add("shared_people", p, f"「{p}」参与了两部作品", 0.75, "people.director/writer/cast/producer")

    # 4) 简介中共有的高区分度词
    sk_a = set(fs.synopsis_keywords.get(a.work_id, []))
    sk_b = set(fs.synopsis_keywords.get(b.work_id, []))
    syn_common = [t for t in sorted(sk_a & sk_b)
                  if len(t) >= 2 and normalize_key(t) not in fs.taxonomy_raw.get("stopwords", [])][:3]
    for t in syn_common:
        add("shared_synopsis_term", t, f"两部作品的简介都提到「{t}」", 0.60, "synopsis")

    # 5) 类别变化（跨类栏的关键解释）
    if lane == "cross":
        shared_form = a.form == b.form and a.form != "未知"
        detail = (f"当前作品为{a.display_category}，推荐作品为{b.display_category}"
                  + ("；作品形态相同，表现形式不同" if shared_form else "；形态与表现形式均不同"))
        add("category_shift", b.display_category, detail, 0.55, "form,presentation")

    # 6) 元信息
    if a.year and b.year and abs(a.year - b.year) <= 5:
        add("meta", "年代相近", f"上映/首播年份相近（{a.year} 与 {b.year}）", 0.35, "year")
    if a.region and a.region == b.region:
        add("meta", "同地区", f"均来自{a.region}", 0.30, "region")
    if a.series and a.series == b.series:
        add("shared_series", a.series, f"同属《{a.series}》系列", 0.70, "series")
    rating = b.best_rating
    if rating and rating >= 7.5:
        # 评分只作补充，避免把「高分」当成内容关联的证据
        add("score", f"评分 {rating}", f"{b.source.name or '来源'}评分 {rating}/10", 0.20,
            "ratings")

    # 7) 兜底：没有任何离散重合时，明确说明依据是文本向量
    if not any(e.type.startswith("shared_") for e in out):
        add("content_similarity", "文本内容相近",
            f"简介与关键词的文本向量相似度为 {relevance:.2f}，措辞不同但内容指向接近",
            0.25, "synopsis,keywords（文本向量）")

    out.sort(key=lambda e: -e.weight)
    max_ev = int(get(cfg, "reason.max_evidence", 4))
    return out[:max_ev]


def render_reason(fs: FeatureSet, src_idx: int, cand_idx: int, lane: str,
                  relevance: float, evidences: list[Evidence],
                  cfg: dict[str, Any] | None = None,
                  diversity_gain: float = 0.0,
                  exploration: float = 0.0,
                  return_source: bool = False) -> str | tuple[str, str]:
    cfg = cfg or fs.cfg
    a, b = fs.works[src_idx], fs.works[cand_idx]
    by_type: dict[str, list[Evidence]] = {}
    for e in evidences:
        by_type.setdefault(e.type, []).append(e)

    # 主题词优先用中文概念 / 受控题材词：真实数据的 keywords 是英文原始词，
    # 直接放进中文句子会中英混排；有中文题材词时不再补英文关键词，
    # 关键词仍完整保留在 evidence 里，可逐条追溯。
    primary = [e.label for e in evidences
               if e.type in ("shared_concept", "shared_genre")]
    secondary = [e.label for e in evidences if e.type == "shared_keyword"]
    topics: list[str] = []
    for label in (primary or secondary):
        if label not in topics:
            topics.append(label)
        if len(topics) >= 2:
            break
    topic_txt = _join(topics, 2)
    people = _join([e.label for e in by_type.get("shared_people", [])], 2)
    series = by_type.get("shared_series", [])

    if series:
        base = (f"与《{a.title}》同属《{series[0].label}》系列"
                + (f"，并共同涉及{topic_txt}" if topic_txt else "")
                + f"；推荐作品为{b.display_category}。")
    elif lane == "cross" and topic_txt:
        base = f"两部作品均涉及{topic_txt}，但推荐作品采用{b.display_category}形式。"
        if people:
            base += f"且{people}参与了两部作品。"
    elif topic_txt:
        base = f"与《{a.title}》同属{a.display_category}，均涉及{topic_txt}"
        extra = []
        if people:
            extra.append(f"由{people}参与")
        if a.year and b.year and abs(a.year - b.year) <= 5:
            extra.append("年代相近")
        base += ("；" + "、".join(extra)) if extra else ""
        base += "。"
    elif by_type.get("category_shift"):
        base = (f"在文本内容上与《{a.title}》接近（相似度 {relevance:.2f}），"
                f"但推荐作品采用{b.display_category}形式，可作为形态上的延伸尝试。")
    else:
        base = (f"简介与关键词的文本内容与《{a.title}》接近（相似度 {relevance:.2f}），"
                "可作为同一兴趣方向下的延伸观看。")

    # 多样性重排被明显启用时，补一句「为什么是它」，依据来自 MMR 的边际增益
    if lane == "cross" and exploration >= 0.6 and diversity_gain >= 0.70:
        base += (f"（当前探索程度 {exploration:.2f}：该结果与已选作品的内容差异较大，"
                 "作为形态或主题上的拓展尝试。）")

    provider = get(cfg, "reason.polish_provider", "none") or "none"
    source = "template"
    if provider != "none":
        from .polish import _call_polisher, ensure_installed, make_context
        if provider == "llm":
            ensure_installed(cfg)
        fn = _POLISHERS.get(provider)
        if fn:
            context = make_context(
                src={"work_id": a.work_id, "title": a.title,
                     "category": a.display_category, "series": a.series},
                cand={"work_id": b.work_id, "title": b.title,
                      "category": b.display_category, "series": b.series},
                lane=lane, relevance=relevance, exploration=exploration,
                diversity_gain=diversity_gain,
                evidence_labels=[e.label for e in evidences],
                evidence_details=[e.detail for e in evidences],
                template=base,
                allowed_titles=[e.label for e in evidences],
                data_fingerprint=fs.data_fingerprint,
            )
            try:
                out = _call_polisher(fn, base, evidences, context)
                if isinstance(out, tuple) and len(out) == 2 and isinstance(out[0], str):
                    polished, source = out[0], str(out[1])
                elif isinstance(out, str):
                    polished, source = out, "polisher"
                else:
                    polished = ""
                if polished.strip():
                    base = polished.strip()
                else:
                    source = "template"
            except Exception:
                base, source = base, "template"  # 润色失败不影响基础解释功能
    return (base, source) if return_source else base


def build_reason(fs: FeatureSet, src_idx: int, cand_idx: int, lane: str,
                 relevance: float, cfg: dict[str, Any] | None = None,
                 diversity_gain: float = 0.0,
                 exploration: float = 0.0
                 ) -> tuple[str, list[Evidence], dict[str, Any]]:
    ev = collect_evidence(fs, src_idx, cand_idx, lane, relevance, cfg)
    text, source = render_reason(fs, src_idx, cand_idx, lane, relevance, ev, cfg,
                                 diversity_gain, exploration, return_source=True)
    a, b = fs.works[src_idx], fs.works[cand_idx]
    detail = {
        "shared_concepts": sorted(set(fs.concept_of.get(a.work_id, []))
                                  & set(fs.concept_of.get(b.work_id, []))),
        "shared_genres": sorted(set(a.genres) & set(b.genres)),
        "shared_keywords": sorted(set(a.keywords) & set(b.keywords)),
        "shared_people": sorted(set(a.all_people) & set(b.all_people)),
        "category_from": a.display_category,
        "category_to": b.display_category,
        "relevance": round(relevance, 4),
        "diversity_gain": round(diversity_gain, 4),
        "exploration": round(exploration, 4),
        "reason_source": source,
        "polished_by": (get(cfg, "reason.polish_provider", "none")
                        if source != "template" else "none"),
        "evidence": [e.__dict__ for e in ev],
    }
    return text, ev, detail
