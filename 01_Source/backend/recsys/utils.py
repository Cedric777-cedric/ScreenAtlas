"""通用工具：稳定随机、集合相似度、文件读写、耗时统计等。零第三方依赖。"""
from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable

_WS_RE = re.compile(r"[\s_\-·•,，、;；/|\\()（）\[\]【】\"'“”‘’:：.。!！?？]+")


def normalize_key(s: Any) -> str:
    """列名/标签名归一化：小写、去空白与常见分隔符，用于别名匹配。"""
    if s is None:
        return ""
    return _WS_RE.sub("", str(s)).strip().lower()


def norm_text(s: Any) -> str:
    if s is None:
        return ""
    return re.sub(r"\s+", " ", str(s)).strip()


def stable_hash(*parts: Any) -> str:
    h = hashlib.sha1()
    for p in parts:
        h.update(str(p).encode("utf-8", "replace"))
        h.update(b"\x1f")
    return h.hexdigest()[:16]


def fingerprint(path: str | Path) -> str:
    """数据文件指纹，写入实验 manifest 以保证可复现。"""
    p = Path(path)
    if not p.exists():
        return "missing:" + str(p)
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16] + ":" + str(p.stat().st_size)


def read_json(path: str | Path, default: Any = None) -> Any:
    p = Path(path)
    if not p.exists():
        return default
    with p.open("r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path: str | Path, obj: Any, *, indent: int = 2) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=indent, default=_json_default)


def _json_default(o: Any) -> Any:
    from dataclasses import asdict, is_dataclass
    if is_dataclass(o):
        return asdict(o)
    return str(o)


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    p = Path(path)
    if not p.exists():
        return []
    out = []
    with p.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def append_jsonl(path: str | Path, obj: dict[str, Any]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(obj, ensure_ascii=False, default=_json_default) + "\n")


def write_csv(path: str | Path, rows: Iterable[dict[str, Any]], columns: list[str] | None = None) -> None:
    import csv
    rows = list(rows)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if columns is None:
        columns = list(rows[0].keys()) if rows else []
        for r in rows:
            for k in r:
                if k not in columns:
                    columns.append(k)
    with p.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in columns})


@contextmanager
def timer():
    t0 = time.perf_counter()
    box: dict[str, float] = {}
    try:
        yield box
    finally:
        box["ms"] = round((time.perf_counter() - t0) * 1000, 3)


def cosine_sparse(a: dict[str, float], b: dict[str, float]) -> float:
    """两个已 L2 归一化的稀疏向量的点积（未归一化时自动处理）。"""
    if len(a) > len(b):
        a, b = b, a
    dot = 0.0
    for k, v in a.items():
        w = b.get(k)
        if w is not None:
            dot += v * w
    na = math.sqrt(sum(v * v for v in a.values())) or 1.0
    nb = math.sqrt(sum(v * v for v in b.values())) or 1.0
    return dot / (na * nb)


def cosine_dense(a: list[float], b: list[float]) -> float:
    dot = na = nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na == 0 or nb == 0:
        return 0.0
    return dot / math.sqrt(na * nb)


def jaccard(a: Iterable[str], b: Iterable[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def weighted_overlap(a: Iterable[str], b: Iterable[str], weights: dict[str, float] | None = None) -> tuple[float, list[str]]:
    """加权重合度：返回 (0-1 分数, 共同元素列表)。"""
    sa, sb = set(a), set(b)
    common = sa & sb
    if not common or not sa or not sb:
        return 0.0, []
    w = weights or {}
    num = sum(w.get(x, 1.0) for x in common)
    den = math.sqrt(sum(w.get(x, 1.0) for x in sa) * sum(w.get(x, 1.0) for x in sb))
    return (num / den) if den else 0.0, sorted(common, key=lambda x: -w.get(x, 1.0))


def seeded_rng(seed: int) -> random.Random:
    return random.Random(seed)


def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def ensure_dir(path: str | Path) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def try_import(name: str):
    try:
        return __import__(name)
    except Exception:
        return None
