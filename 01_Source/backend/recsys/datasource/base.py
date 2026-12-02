"""数据源抽象。新增数据源只需实现 load() 并在 registry 注册。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Iterator


class DataSource(ABC):
    """产出「原始记录」字典，字段名可以任意（由 normalize 层统一收敛）。"""

    name = "base"

    @abstractmethod
    def load(self) -> Iterator[dict[str, Any]]:
        ...

    def describe(self) -> str:
        return f"{self.name}()"


class InMemorySource(DataSource):
    """程序内直接传入记录，方便 C 同学在集成测试里造几条假数据。"""

    name = "memory"

    def __init__(self, records: list[dict[str, Any]]):
        self.records = records

    def load(self) -> Iterator[dict[str, Any]]:
        yield from self.records

    def describe(self) -> str:
        return f"memory({len(self.records)} records)"
