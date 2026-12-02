"""OpenAI 兼容 Chat Completions 客户端（标准库实现，零第三方依赖）。

只负责三件事：发请求、解析响应、读写本地缓存。提示词构造与防幻觉校验在
``recommend/polish.py``。任何失败都抛 ``LLMUnavailable``，由调用方回退模板理由，
保证断网 / 无密钥 / 服务异常时推荐功能完全不受影响。
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from datetime import datetime
from typing import Any

from .config import get, resolve_path
from .utils import read_json, write_json


class LLMUnavailable(RuntimeError):
    """LLM 不可用。调用方应静默回退到零依赖的模板理由。"""


class LLMClient:
    """任意 OpenAI 兼容 ``/v1/chat/completions`` 端点的最小客户端。

    密钥只从环境变量读取，绝不写进配置文件或产物；无密钥直接判定不可用。
    缓存按调用方给出的 key 落盘，离线预生成与在线读取共用同一份文件。
    """

    def __init__(self, cfg: dict[str, Any]):
        self.cfg = cfg
        self.endpoint = str(get(cfg, "reason.llm.endpoint",
                                "https://api.openai.com/v1/chat/completions") or "")
        self.model = str(get(cfg, "reason.llm.model", "gpt-4o-mini") or "")
        self.api_key_env = str(get(cfg, "reason.llm.api_key_env", "RECSYS_LLM_KEY") or "")
        self.api_key_optional = bool(get(cfg, "reason.llm.api_key_optional", False))
        self.temperature = float(get(cfg, "reason.llm.temperature", 0.3))
        self.max_tokens = int(get(cfg, "reason.llm.max_tokens", 256))
        self.timeout = float(get(cfg, "reason.llm.timeout", 15))
        self.retries = max(0, int(get(cfg, "reason.llm.retries", 1)))
        self.extra_headers = get(cfg, "reason.llm.extra_headers", {}) or {}
        self.rpm = max(0, int(get(cfg, "reason.llm.rpm", 0)))
        self.tpm = max(0, int(get(cfg, "reason.llm.tpm", 0)))
        self.weekly_tokens = max(0, int(get(cfg, "reason.llm.weekly_tokens", 0)))
        self.usage_path = resolve_path(
            cfg, str(get(cfg, "reason.llm.usage_file", "artifacts/llm_usage.json")))
        self._call_times: list[float] = []
        self._usage: dict[str, Any] | None = None
        self.cache_path = resolve_path(
            cfg, str(get(cfg, "reason.cache_file", "artifacts/reason_cache.json")))
        self._cache_data: dict[str, str] | None = None
        self._dirty = False
        self.call_count = 0
        self.cache_hits = 0
        self.last_error = ""

    @property
    def api_key(self) -> str:
        return os.environ.get(self.api_key_env, "") if self.api_key_env else ""

    def available(self) -> tuple[bool, str]:
        if not self.endpoint:
            return False, "未配置 reason.llm.endpoint"
        if not self.model:
            return False, "未配置 reason.llm.model"
        if not self.api_key and not self.api_key_optional:
            return False, f"环境变量 {self.api_key_env} 未设置（.env 中应为 RECSYS_LLM_KEY）"
        return True, ""

    # ---------- 资源限制：请求速率与 token 配额 ----------
    def _throttle(self) -> None:
        """进程内滑动窗口限流；rpm=0 表示不限制。"""
        if self.rpm <= 0:
            return
        now = time.time()
        self._call_times = [t for t in self._call_times if now - t < 60]
        if len(self._call_times) >= self.rpm:
            wait = 60 - (now - self._call_times[0]) + 0.05
            if wait > 0:
                time.sleep(min(wait, 61))
            now = time.time()
            self._call_times = [t for t in self._call_times if now - t < 60]
        self._call_times.append(time.time())

    def _load_usage(self) -> dict[str, Any]:
        if self._usage is None:
            d = read_json(self.usage_path, {}) or {}
            self._usage = {
                "total_calls": int(d.get("total_calls", 0)),
                "total_tokens": int(d.get("total_tokens", 0)),
                "minute_start": float(d.get("minute_start", 0)),
                "minute_tokens": int(d.get("minute_tokens", 0)),
                "week_key": d.get("week_key", ""),
                "week_tokens": int(d.get("week_tokens", 0)),
                "updated_at": d.get("updated_at", ""),
            }
        return self._usage

    def _check_quota(self) -> None:
        u = self._load_usage()
        now = time.time()
        if u["minute_start"] <= 0 or now - u["minute_start"] >= 60:
            u["minute_start"], u["minute_tokens"] = now, 0
        week_key = datetime.now().strftime("%G-W%V")
        if u["week_key"] != week_key:
            u["week_key"], u["week_tokens"] = week_key, 0
        if self.tpm > 0 and u["minute_tokens"] >= self.tpm:
            raise LLMUnavailable(f"已达每分钟 token 上限 {self.tpm}")
        if self.weekly_tokens > 0 and u["week_tokens"] >= self.weekly_tokens:
            raise LLMUnavailable(f"已达每周 token 上限 {self.weekly_tokens}")

    @staticmethod
    def _extract_usage(body: dict[str, Any]) -> int:
        usage = body.get("usage") or {}
        try:
            return max(0, int(usage.get("total_tokens", 0)))
        except (TypeError, ValueError):
            return 0

    def _record_usage(self, tokens: int) -> None:
        u = self._load_usage()
        u["minute_tokens"] += tokens
        u["week_tokens"] += tokens
        u["total_tokens"] += tokens
        u["total_calls"] += 1
        u["updated_at"] = datetime.now().isoformat(timespec="seconds")
        write_json(self.usage_path, u)

    def usage_summary(self) -> dict[str, Any]:
        u = self._load_usage()
        return {**u, "rpm_limit": self.rpm, "tpm_limit": self.tpm,
                "weekly_limit": self.weekly_tokens,
                "usage_file": str(self.usage_path)}

    @property
    def cache(self) -> dict[str, str]:
        if self._cache_data is None:
            data = read_json(self.cache_path, {})
            self._cache_data = data if isinstance(data, dict) else {}
        return self._cache_data

    def cache_get(self, key: str) -> str:
        hit = self.cache.get(key, "")
        if hit:
            self.cache_hits += 1
        return hit

    def cache_set(self, key: str, text: str) -> None:
        self.cache[key] = text
        self._dirty = True

    def save_cache(self) -> None:
        if self._dirty:
            write_json(self.cache_path, self.cache)
            self._dirty = False

    def build_payload(self, system: str, user: str) -> dict[str, Any]:
        return {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }

    @staticmethod
    def _extract_content(body: dict[str, Any]) -> str:
        choices = body.get("choices") or []
        if not choices:
            raise LLMUnavailable("响应缺少 choices")
        msg = choices[0].get("message") or {}
        content = msg.get("content", choices[0].get("text", ""))
        if isinstance(content, list):
            content = "".join(str(p.get("text", ""))
                              for p in content if isinstance(p, dict))
        if not isinstance(content, str) or not content.strip():
            raise LLMUnavailable("响应缺少文本内容")
        return content.strip()

    def chat(self, system: str, user: str, *, cache_key: str | None = None,
             use_cache: bool = True) -> tuple[str, str]:
        """返回 ``(文本, 来源)``；来源为 ``llm_cache`` 或 ``llm_live``。"""
        if use_cache and cache_key:
            hit = self.cache_get(cache_key)
            if hit:
                return hit, "llm_cache"
        ok, why = self.available()
        if not ok:
            self.last_error = why
            raise LLMUnavailable(why)
        self._check_quota()
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        for k, v in self.extra_headers.items():
            headers[str(k)] = str(v)
        data = json.dumps(self.build_payload(system, user), ensure_ascii=False).encode("utf-8")
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            self._throttle()
            try:
                req = urllib.request.Request(self.endpoint, data=data,
                                             headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                text = self._extract_content(body)
                self._record_usage(self._extract_usage(body))
                self.call_count += 1
                if cache_key:
                    self.cache_set(cache_key, text)
                    self._dirty = True
                return text, "llm_live"
            except Exception as exc:  # 网络 / 解析 / 服务端错误一律降级
                last = exc
                if attempt >= self.retries:
                    break
        self.last_error = f"LLM 调用失败: {type(last).__name__}: {last}"
        raise LLMUnavailable(self.last_error)
