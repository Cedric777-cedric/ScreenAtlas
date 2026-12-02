"""零依赖 HTTP API（供 C 同学的前端直接 fetch）。

基于标准库 http.server，无需 Flask/FastAPI；默认带 CORS，支持前端跨域调试。
启动：python -m recsys serve --port 8000

接口清单见 docs/API_FOR_C.md。
"""
from __future__ import annotations

import json
import mimetypes
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .config import get, resolve_path
from .contract import STRATEGY_LABELS
from .service import RecommendationService


def make_handler(svc: RecommendationService, cfg: dict[str, Any], outputs: Path):
    class Handler(BaseHTTPRequestHandler):
        server_version = "RecSys/1.0"
        protocol_version = "HTTP/1.1"

        # ---------- 基础 ----------
        def log_message(self, fmt: str, *args) -> None:
            print(f"[{self.address_string()}] " + fmt % args, flush=True)

        def _cors(self) -> dict[str, str]:
            if not get(cfg, "server.cors", True):
                return {}
            return {"Access-Control-Allow-Origin": "*",
                    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                    "Access-Control-Allow-Headers": "Content-Type, Authorization"}

        def _send(self, status: int, obj: Any, *, content_type: str = "application/json; charset=utf-8") -> None:
            if content_type.startswith("application/json"):
                body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
            elif isinstance(obj, bytes):
                body = obj
            else:
                body = str(obj).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in self._cors().items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _ok(self, obj: Any) -> None:
            self._send(200, {"ok": True, "data": obj})

        def _err(self, status: int, msg: str) -> None:
            self._send(status, {"ok": False, "error": msg})

        def do_OPTIONS(self) -> None:
            self._send(204, b"")

        # ---------- GET ----------
        def do_GET(self) -> None:
            try:
                u = urlparse(self.path)
                path = unquote(u.path).rstrip("/") or "/"
                q = {k: v[-1] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
                if not path.startswith("/api/"):
                    return self._static(path)
                return self._api_get(path, q)
            except KeyError as exc:
                self._err(404, f"找不到资源: {exc}")
            except ValueError as exc:
                self._err(400, str(exc))
            except Exception as exc:
                traceback.print_exc()
                self._err(500, f"{type(exc).__name__}: {exc}")

        def _api_get(self, path: str, q: dict[str, str]) -> None:
            if path == "/api/health":
                return self._ok(svc.health())
            if path == "/api/categories":
                return self._ok(svc.categories())
            if path == "/api/search":
                term = q.get("q", "")
                return self._ok({"query": term,
                                 "results": svc.search(term, limit=int(q.get("limit", 20)),
                                                       form=q.get("form", ""),
                                                       presentation=q.get("presentation", ""))})
            if path == "/api/works":
                return self._ok(svc.list_works(
                    form=q.get("form", ""), presentation=q.get("presentation", ""),
                    genre=q.get("genre", ""), region=q.get("region", ""),
                    keyword=q.get("keyword", ""),
                    year_from=int(q["year_from"]) if q.get("year_from") else None,
                    year_to=int(q["year_to"]) if q.get("year_to") else None,
                    limit=int(q.get("limit", 50)), offset=int(q.get("offset", 0))))
            if path.startswith("/api/works/"):
                return self._ok(svc.get_work(path[len("/api/works/"):]))
            if path == "/api/recommend":
                wid = q.get("id") or q.get("work_id", "")
                if not wid and q.get("title"):
                    hits = svc.search(q["title"], limit=1)
                    if hits:
                        wid = hits[0]["work_id"]
                if not wid:
                    return self._err(400, "缺少参数 id 或 title")
                lanes = tuple(x for x in q.get("lanes", "same,cross").split(",") if x)
                return self._ok(svc.recommend(
                    wid, strategy=q.get("strategy", "diverse"),
                    exploration=float(q["exploration"]) if q.get("exploration") else None,
                    k=int(q["k"]) if q.get("k") else None,
                    lanes=lanes, include_debug=q.get("debug") in ("1", "true")))
            if path == "/api/recommend/compare":
                wid = q.get("id") or q.get("work_id", "")
                if not wid:
                    return self._err(400, "缺少参数 id")
                return self._ok(svc.compare(wid, k=int(q["k"]) if q.get("k") else None,
                                            exploration=float(q["exploration"])
                                            if q.get("exploration") else None))
            if path == "/api/explain":
                wid, rec = q.get("id", ""), q.get("rec_id", "")
                if not wid or not rec:
                    return self._err(400, "需要 id 与 rec_id")
                return self._ok(svc.explain(wid, rec, lane=q.get("lane", "same"),
                                            relevance=float(q.get("relevance", 0))))
            if path == "/api/feedback/summary":
                return self._ok(svc.feedback_summary())
            if path == "/api/experiment/report":
                import json as _json
                p = outputs / "experiment_manifest.json"
                if not p.exists():
                    return self._ok({"available": False,
                                     "hint": "请先运行 python -m recsys experiment"})
                m = _json.loads(p.read_text(encoding="utf-8"))
                return self._ok({"available": True,
                                 "generated_at": m.get("generated_at"),
                                 "n_test_works": m.get("n_test_works"),
                                 "backend": m.get("backend"),
                                 "parameters": m.get("parameters"),
                                 "conclusions": m.get("conclusions"),
                                 "report_url": "/report",
                                 "paths": m.get("paths")})
            if path == "/api/strategies":
                return self._ok({"strategies": [
                    {"name": k, "label": v} for k, v in STRATEGY_LABELS.items()]})
            return self._err(404, f"未知接口 {path}")

        # ---------- POST ----------
        def do_POST(self) -> None:
            try:
                u = urlparse(self.path)
                path = unquote(u.path).rstrip("/")
                length = int(self.headers.get("Content-Length", 0))
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    body = json.loads(raw.decode("utf-8"))
                except Exception:
                    body = {}
                if path == "/api/feedback":
                    interested = body.get("interested")
                    if isinstance(interested, str):
                        interested = interested.lower() in ("1", "true", "yes", "感兴趣")
                    rec = svc.record_feedback(
                        work_id=str(body.get("work_id", "")),
                        rec_work_id=str(body.get("rec_work_id", "")),
                        interested=bool(interested),
                        lane=str(body.get("lane", "")),
                        strategy=str(body.get("strategy", "")),
                        session=str(body.get("session", "")),
                        score=body.get("score"),
                        comment=str(body.get("comment", "")))
                    return self._ok(rec)
                if path == "/api/recommend":
                    # 允许前端 POST 一个完整选项对象
                    wid = str(body.get("work_id") or body.get("id") or "")
                    return self._ok(svc.recommend(
                        wid,
                        strategy=str(body.get("strategy", "diverse")),
                        exploration=body.get("exploration"),
                        k=body.get("k"),
                        lanes=body.get("lanes") or ("same", "cross")))
                return self._err(404, f"未知接口 {path}")
            except KeyError as exc:
                self._err(404, f"找不到资源: {exc}")
            except Exception as exc:
                traceback.print_exc()
                self._err(500, f"{type(exc).__name__}: {exc}")

        # ---------- 静态报告 ----------
        def _static(self, path: str) -> None:
            rel = "index.html" if path in ("/", "") else path.lstrip("/")
            if rel in ("report", "report.html"):
                rel = "experiment_report.html"
            target = (outputs / rel).resolve()
            try:
                target.relative_to(outputs.resolve())
            except ValueError:
                return self._err(403, "禁止访问")
            if not target.exists() or not target.is_file():
                return self._send(200, {
                    "ok": True,
                    "message": "推荐算法服务已启动。接口文档见 docs/API_FOR_C.md",
                    "endpoints": ["/api/health", "/api/search", "/api/works",
                                  "/api/works/<id>", "/api/categories",
                                  "/api/recommend", "/api/recommend/compare",
                                  "/api/explain", "/api/feedback",
                                  "/api/feedback/summary", "/api/strategies"],
                    "hint": "运行 python -m recsys experiment 后可访问 /report 查看实验报告",
                })
            ctype = mimetypes.guess_type(target.name)[0] or "text/html; charset=utf-8"
            if ctype.startswith("text/"):
                ctype += "; charset=utf-8"
            self._send(200, target.read_bytes(), content_type=ctype)

    return Handler


def run_server(cfg: dict[str, Any], svc: RecommendationService | None = None) -> None:
    svc = svc or RecommendationService(cfg=cfg)
    outputs = resolve_path(cfg, get(cfg, "paths.outputs", "outputs"))
    outputs.mkdir(parents=True, exist_ok=True)
    host = get(cfg, "server.host", "127.0.0.1")
    port = int(get(cfg, "server.port", 8000))
    handler = make_handler(svc, cfg, outputs)
    httpd = ThreadingHTTPServer((host, port), handler)
    print(f"推荐服务已启动: http://{host}:{port}")
    print(f"  健康检查  : http://{host}:{port}/api/health")
    print(f"  两栏推荐  : http://{host}:{port}/api/recommend?id=<作品ID>&strategy=diverse&exploration=0.7")
    print(f"  实验报告  : http://{host}:{port}/report")
    print("按 Ctrl+C 停止")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止")
    finally:
        httpd.server_close()
