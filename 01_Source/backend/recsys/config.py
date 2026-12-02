"""配置加载：.env → 默认配置 → 覆盖文件 → 命令行 --set，后者优先级最高。

用法：
    cfg = load_config()
    cfg = load_config(overrides=["rerank.exploration=0.8", "recall.per_lane_k=10"])
    get(cfg, "rerank.exploration")
全部配置集中在 config/default.json，算法里不写魔法数字。
项目根的 .env 由标准库解析后注入环境变量（不覆盖已存在的值），无需 python-dotenv。
"""
from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config" / "default.json"
DEFAULT_TAXONOMY = ROOT / "config" / "taxonomy.json"
_DOTENV_LOADED = False


def load_dotenv(path: str | Path | None = None, *, force: bool = False) -> int:
    """把 .env 注入 os.environ；已存在的环境变量优先。返回新注入的键数。"""
    global _DOTENV_LOADED
    if _DOTENV_LOADED and not force:
        return 0
    p = Path(path) if path else ROOT / ".env"
    _DOTENV_LOADED = True
    if not p.exists():
        return 0
    n = 0
    for line in p.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("export "):
            s = s[7:].strip()
        if "=" not in s:
            continue
        key, val = s.split("=", 1)
        key, val = key.strip(), val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        val = re.sub(r"\s+#.*$", "", val).strip()  # 行内注释
        if key and key not in os.environ:
            os.environ[key] = val
            n += 1
    return n


def _env_number(name: str, cast: type) -> Any | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    try:
        return cast(raw)
    except ValueError:
        return None


def apply_llm_env(cfg: dict[str, Any]) -> dict[str, Any]:
    """把 .env 里的服务地址 / 模型 / 配额映射到 reason.llm.*。"""
    node = cfg.setdefault("reason", {}).setdefault("llm", {})
    applied: dict[str, Any] = {}
    endpoint = os.environ.get("RECSYS_LLM_ENDPOINT", "").strip()
    base = os.environ.get("RECSYS_LLM_BASE_URL", "").strip()
    if endpoint:
        node["endpoint"] = endpoint
    elif base:
        ep = base.rstrip("/")
        if not ep.endswith("/chat/completions"):
            ep += "/chat/completions"
        node["endpoint"] = ep
    if "endpoint" in node:
        applied["endpoint"] = node["endpoint"]
    for env_name, key, cast in (
        ("RECSYS_LLM_MODEL", "model", str),
        ("RECSYS_LLM_RPM", "rpm", int),
        ("RECSYS_LLM_TPM", "tpm", int),
        ("RECSYS_LLM_WEEKLY_TOKENS", "weekly_tokens", int),
        ("RECSYS_LLM_TEMPERATURE", "temperature", float),
        ("RECSYS_LLM_MAX_TOKENS", "max_tokens", int),
        ("RECSYS_LLM_TIMEOUT", "timeout", float),
    ):
        val = _env_number(env_name, cast) if cast is not str else (
            os.environ.get(env_name, "").strip() or None)
        if val:
            node[key] = val
            applied[key] = val
    return applied


def _deep_merge(base: dict, patch: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _coerce(s: str) -> Any:
    t = s.strip()
    low = t.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "none"):
        return None
    if t.startswith("[") or t.startswith("{"):
        try:
            return json.loads(t)
        except json.JSONDecodeError:
            pass
    try:
        return int(t)
    except ValueError:
        pass
    try:
        return float(t)
    except ValueError:
        pass
    return t


def load_config(config_file: str | Path | None = None,
                overrides: list[str] | None = None) -> dict[str, Any]:
    with DEFAULT_CONFIG.open("r", encoding="utf-8") as f:
        cfg = json.load(f)
    load_dotenv()
    if config_file:
        p = Path(config_file)
        if not p.exists():
            raise FileNotFoundError(f"配置文件不存在: {p}")
        with p.open("r", encoding="utf-8") as f:
            cfg = _deep_merge(cfg, json.load(f))
    apply_llm_env(cfg)
    for item in overrides or []:
        if "=" not in item:
            raise ValueError(f"覆盖参数格式应为 a.b.c=value，收到: {item}")
        key, val = item.split("=", 1)
        node: dict[str, Any] = cfg
        parts = key.strip().split(".")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                raise ValueError(f"配置路径冲突: {key}")
        node[parts[-1]] = _coerce(val)
    return cfg


def get(cfg: dict[str, Any], dotted: str, default: Any = None) -> Any:
    node: Any = cfg
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


def set_path(cfg: dict[str, Any], dotted: str, value: Any) -> None:
    node = cfg
    parts = dotted.split(".")
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value


def resolve_path(cfg: dict[str, Any], p: str | Path) -> Path:
    """相对路径一律相对于项目根目录解析，避免工作目录不同导致找不到数据。"""
    pp = Path(p)
    return pp if pp.is_absolute() else (ROOT / pp)
