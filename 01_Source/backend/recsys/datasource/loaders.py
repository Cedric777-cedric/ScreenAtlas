"""内置数据源实现：CSV / TSV / JSON / JSONL / SQLite / 目录合并。

全部使用 Python 标准库，不引入 pandas 等依赖，保证「可独立运行」。
"""
from __future__ import annotations

import csv
import json
import sqlite3
from pathlib import Path
from typing import Any, Iterator

from .base import DataSource


class DelimitedSource(DataSource):
    def __init__(self, path: str | Path, *, encoding: str = "utf-8-sig", delimiter: str = ","):
        self.path = Path(path)
        self.encoding = encoding
        self.delimiter = delimiter

    def load(self) -> Iterator[dict[str, Any]]:
        if not self.path.exists():
            raise FileNotFoundError(f"数据文件不存在: {self.path}")
        with self.path.open("r", encoding=self.encoding, newline="") as f:
            reader = csv.DictReader(f, delimiter=self.delimiter)
            for row in reader:
                # 去掉 None 键（多出来的列）与全空行
                yield {k: v for k, v in row.items() if k is not None}

    def describe(self) -> str:
        return f"{self.name}({self.path})"


class CsvSource(DelimitedSource):
    name = "csv"

    def __init__(self, path, *, encoding="utf-8-sig"):
        super().__init__(path, encoding=encoding, delimiter=",")


class TsvSource(DelimitedSource):
    name = "tsv"

    def __init__(self, path, *, encoding="utf-8-sig"):
        super().__init__(path, encoding=encoding, delimiter="\t")


class JsonSource(DataSource):
    name = "json"

    def __init__(self, path: str | Path, *, encoding: str = "utf-8"):
        self.path = Path(path)
        self.encoding = encoding

    def load(self) -> Iterator[dict[str, Any]]:
        if not self.path.exists():
            raise FileNotFoundError(f"数据文件不存在: {self.path}")
        with self.path.open("r", encoding=self.encoding) as f:
            data = json.load(f)
        for rec in _iter_records(data):
            yield rec

    def describe(self) -> str:
        return f"json({self.path})"


class JsonlSource(DataSource):
    name = "jsonl"

    def __init__(self, path: str | Path, *, encoding: str = "utf-8"):
        self.path = Path(path)
        self.encoding = encoding

    def load(self) -> Iterator[dict[str, Any]]:
        if not self.path.exists():
            raise FileNotFoundError(f"数据文件不存在: {self.path}")
        with self.path.open("r", encoding=self.encoding) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                for rec in _iter_records(obj):
                    yield rec

    def describe(self) -> str:
        return f"jsonl({self.path})"


class SqliteSource(DataSource):
    name = "sqlite"

    def __init__(self, path: str | Path, *, table: str = "works", query: str = ""):
        self.path = Path(path)
        self.table = table
        self.query = query

    def load(self) -> Iterator[dict[str, Any]]:
        if not self.path.exists():
            raise FileNotFoundError(f"数据库不存在: {self.path}")
        con = sqlite3.connect(str(self.path))
        con.row_factory = sqlite3.Row
        try:
            sql = self.query or f"SELECT * FROM {self.table}"
            for row in con.execute(sql):
                yield dict(row)
        finally:
            con.close()

    def describe(self) -> str:
        return f"sqlite({self.path}, table={self.table})"


class DirectorySource(DataSource):
    """目录里所有支持的文件合并（按文件名排序），便于 A 同学分批交付数据。"""

    name = "directory"

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def load(self) -> Iterator[dict[str, Any]]:
        from .registry import build_source_for_path
        files = sorted(p for p in self.path.iterdir()
                       if p.is_file() and p.suffix.lower() in (".csv", ".tsv", ".json", ".jsonl"))
        if not files:
            raise FileNotFoundError(f"目录中没有可用数据文件: {self.path}")
        for p in files:
            yield from build_source_for_path(p).load()

    def describe(self) -> str:
        return f"directory({self.path})"


def _iter_records(data: Any) -> Iterator[dict[str, Any]]:
    """兼容多种 JSON 结构：数组 / {"works": [...]} / {"data": {"items": [...]}}。"""
    if isinstance(data, list):
        for x in data:
            if isinstance(x, dict):
                yield x
        return
    if isinstance(data, dict):
        for key in ("works", "items", "data", "records", "results", "list"):
            if key in data:
                yield from _iter_records(data[key])
                return
        # 单条记录，或以 ID 为键的字典
        if data and all(isinstance(v, dict) for v in data.values()):
            for k, v in data.items():
                rec = dict(v)
                rec.setdefault("work_id", k)
                yield rec
            return
        yield data
