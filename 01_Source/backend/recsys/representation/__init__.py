"""文本表示层：TF-IDF、可插拔向量后端、特征持久化、候选召回。"""
from .backends import (BACKENDS, BackendUnavailable, ConceptExpansionBackend,
                       EmbeddingBackend, EmbeddingResult, ExternalEmbeddingBackend,
                       LsaBackend, TransformerBackend, build_backend,
                       register_backend, similarity)
from .features import (FeatureSet, artifact_dir, build_features, lane_allowed,
                       load_features, recall_candidates, save_features)
from .tfidf import TfidfModel, build_inverted, recall_by_inverted, tag_idf

__all__ = [
    "TfidfModel", "build_inverted", "recall_by_inverted", "tag_idf",
    "EmbeddingBackend", "EmbeddingResult", "BackendUnavailable", "BACKENDS",
    "ConceptExpansionBackend", "LsaBackend", "ExternalEmbeddingBackend",
    "TransformerBackend", "build_backend", "register_backend", "similarity",
    "FeatureSet", "build_features", "save_features", "load_features",
    "artifact_dir", "recall_candidates", "lane_allowed",
]
