"""推荐模块公共入口。"""
from .pipeline import (RecommendOptions, WorkNotFound, build_neighbor_index,
                       category_rule, load_neighbor_index, recommend_one,
                       save_neighbor_index, work_card)
from .reason import (build_reason, collect_evidence, register_polisher,
                     render_reason)
from .rerank import (Selection, exploration_to_lambda, intra_list_diversity,
                     mmr_select, redundancy)
from .strategies import (STRATEGY_REGISTRY, BaseStrategy, StrategyResult,
                         get_strategy, register_strategy, strategy_label,
                         strategy_notes)

__all__ = [
    "RecommendOptions", "WorkNotFound", "recommend_one", "work_card", "category_rule",
    "build_neighbor_index", "save_neighbor_index", "load_neighbor_index",
    "build_reason", "collect_evidence", "render_reason", "register_polisher",
    "mmr_select", "redundancy", "Selection", "intra_list_diversity",
    "exploration_to_lambda", "BaseStrategy", "StrategyResult", "STRATEGY_REGISTRY",
    "get_strategy", "register_strategy", "strategy_label", "strategy_notes",
]
