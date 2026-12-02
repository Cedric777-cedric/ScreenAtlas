"""面向兴趣拓展的影视作品发现与推荐系统 —— B 同学（推荐算法）模块。

零第三方依赖即可运行；numpy / jieba / sentence-transformers 等为可选加速或增强。

快速开始：
    python scripts/make_sample_data.py
    python -m recsys build
    python -m recsys recommend --title 仿生回声
    python -m recsys experiment
    python -m recsys serve --port 8000

程序化调用：
    from recsys import RecommendationService
    svc = RecommendationService()
    result = svc.recommend("S0001", strategy="diverse", exploration=0.7)
"""
from .config import load_config
from .contract import (LANES, LANE_CROSS, LANE_SAME, SCHEMA_VERSION,
                       STRATEGIES, STRATEGY_BASELINE, STRATEGY_DIVERSE,
                       STRATEGY_LABELS, STRATEGY_VECTOR)
from .service import RecommendationService

__version__ = "1.0.0"
__all__ = [
    "RecommendationService", "load_config", "SCHEMA_VERSION",
    "STRATEGIES", "STRATEGY_BASELINE", "STRATEGY_VECTOR", "STRATEGY_DIVERSE",
    "STRATEGY_LABELS", "LANES", "LANE_SAME", "LANE_CROSS",
]
