"""三种推荐方案（可插拔策略）。

方案一 baseline：标签 / 关键词 / 简介关键词相似度，可运行基线；
方案二 vector    ：文本向量语义相关度，尝试发现措辞不同但内容相关的作品；
方案三 diverse   ：在方案二候选上做 MMR 多样性重排，实现「兴趣拓展」特色。

新增方案只需实现 BaseStrategy 并 register_strategy()，实验框架会自动纳入对比。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from ..config import get
from ..contract import STRATEGY_BASELINE, STRATEGY_DIVERSE, STRATEGY_VECTOR
from ..representation.features import FeatureSet
from .rerank import Selection, exploration_to_lambda, mmr_select


@dataclass
class StrategyResult:
    selections: list[Selection]
    name: str
    lambda_value: float | None = None
    notes: str = ""


class BaseStrategy(ABC):
    name = "base"
    label = "基础策略"

    @abstractmethod
    def select(self, fs: FeatureSet, src_idx: int,
               candidates: list[tuple[int, float]], k: int,
               exploration: float, lane: str,
               cfg: dict[str, Any] | None = None) -> StrategyResult:
        ...


class TopKStrategy(BaseStrategy):
    """纯相关性排序：baseline 与 vector 共用，区别只在候选来自哪套向量。"""

    def __init__(self, name: str, label: str):
        self.name = name
        self.label = label

    def select(self, fs, src_idx, candidates, k, exploration, lane, cfg=None):
        sels = [Selection(idx=j, relevance=rel, final_score=rel,
                          diversity_gain=0.0)
                for j, rel in candidates[:k]]
        return StrategyResult(selections=sels, name=self.name,
                              notes="按相关度直接取 Top-K，无重排（对照组）。")


class DiverseStrategy(BaseStrategy):
    name = STRATEGY_DIVERSE
    label = "向量 + 多样性重排"

    def select(self, fs, src_idx, candidates, k, exploration, lane, cfg=None):
        cfg = cfg or fs.cfg
        lam = exploration_to_lambda(exploration, cfg)
        sels = mmr_select(fs, src_idx, candidates, k, exploration, lane, cfg)
        return StrategyResult(
            selections=sels, name=self.name, lambda_value=lam,
            notes=(f"MMR 重排：λ={lam:.3f}（exploration={exploration:.2f}），"
                   "在相关度与内容冗余之间做权衡，并对同系列/同类别扎堆做软约束。"),
        )


STRATEGY_REGISTRY: dict[str, BaseStrategy] = {
    STRATEGY_BASELINE: TopKStrategy(STRATEGY_BASELINE, "基础相似推荐"),
    STRATEGY_VECTOR: TopKStrategy(STRATEGY_VECTOR, "文本向量推荐"),
    STRATEGY_DIVERSE: DiverseStrategy(),
}


def register_strategy(strategy: BaseStrategy) -> None:
    """可拓展点：注册自定义方案，实验框架与 HTTP 接口会自动识别。"""
    STRATEGY_REGISTRY[strategy.name] = strategy


def get_strategy(name: str) -> BaseStrategy:
    if name not in STRATEGY_REGISTRY:
        raise ValueError(f"未知推荐方案 {name}；可用: {sorted(STRATEGY_REGISTRY)}")
    return STRATEGY_REGISTRY[name]


def strategy_label(name: str) -> str:
    s = STRATEGY_REGISTRY.get(name)
    return s.label if s else name


def strategy_notes() -> dict[str, str]:
    return {name: s.label for name, s in STRATEGY_REGISTRY.items()}
