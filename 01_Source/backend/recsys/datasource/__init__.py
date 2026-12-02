"""数据接入层（B 与 A 之间的接口）。"""
from .base import DataSource, InMemorySource
from .loaders import (CsvSource, DelimitedSource, DirectorySource, JsonlSource,
                      JsonSource, SqliteSource, TsvSource)
from .registry import build_source_for_path, load_records, register_source
from .normalize import ValidationReport, normalize_records

__all__ = [
    "DataSource", "InMemorySource", "CsvSource", "TsvSource", "DelimitedSource",
    "JsonSource", "JsonlSource", "SqliteSource", "DirectorySource",
    "build_source_for_path", "load_records", "register_source",
    "normalize_records", "ValidationReport",
]
