"""数据源注册表：按扩展名自动选择加载器，支持注册自定义数据源（可拓展点）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .base import DataSource
from .loaders import (CsvSource, DirectorySource, JsonlSource, JsonSource,
                      SqliteSource, TsvSource)

_REGISTRY: dict[str, type[DataSource]] = {
    ".csv": CsvSource,
    ".tsv": TsvSource,
    ".json": JsonSource,
    ".jsonl": JsonlSource,
    ".ndjson": JsonlSource,
    ".sqlite": SqliteSource,
    ".db": SqliteSource,
    ".sqlite3": SqliteSource,
}


def register_source(ext: str, cls: type[DataSource]) -> None:
    """注册自定义数据源，例如 register_source(".parquet", ParquetSource)。"""
    if not ext.startswith("."):
        ext = "." + ext
    _REGISTRY[ext.lower()] = cls


def build_source_for_path(path: str | Path, *, encoding: str = "utf-8-sig",
                          table: str = "works", query: str = "") -> DataSource:
    p = Path(path)
    if p.is_dir():
        return DirectorySource(p)
    ext = p.suffix.lower()
    cls = _REGISTRY.get(ext)
    if cls is None:
        raise ValueError(f"不支持的数据格式 {ext}；已支持: {sorted(_REGISTRY)}。"
                         f"可通过 register_source() 扩展。")
    if cls is CsvSource or cls is TsvSource:
        return cls(p, encoding=encoding)
    if cls is JsonSource or cls is JsonlSource:
        return cls(p, encoding="utf-8")
    if cls is SqliteSource:
        return cls(p, table=table, query=query)
    return cls(p)


def load_records(path: str | Path | None = None,
                 records: list[dict[str, Any]] | None = None,
                 *, fmt: str = "auto", encoding: str = "utf-8-sig",
                 table: str = "works", query: str = "") -> tuple[list[dict[str, Any]], str]:
    """统一入口。records 优先（程序化接入），否则从 path 读取。"""
    if records is not None:
        from .base import InMemorySource
        src: DataSource = InMemorySource(records)
    else:
        if path is None:
            raise ValueError("必须提供 path 或 records")
        p = Path(path)
        if fmt and fmt.lower() != "auto" and not p.is_dir():
            # 显式指定格式：文件名后缀与实际格式不一致时也能正确读取
            ext = "." + fmt.lower().lstrip(".")
            cls = _REGISTRY.get(ext)
            if cls is None:
                raise ValueError(f"不支持的格式 {fmt}；已支持: {sorted(_REGISTRY)}")
            if cls in (CsvSource, TsvSource):
                src = cls(p, encoding=encoding)
            elif cls in (JsonSource, JsonlSource):
                src = cls(p, encoding="utf-8")
            elif cls is SqliteSource:
                src = cls(p, table=table, query=query)
            else:
                src = cls(p)
        else:
            src = build_source_for_path(path, encoding=encoding, table=table, query=query)
    return list(src.load()), src.describe()
