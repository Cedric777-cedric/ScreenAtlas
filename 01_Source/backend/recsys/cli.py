"""命令行入口：build / validate / search / recommend / compare / experiment /
deliver / polish-reasons / serve / health。

所有命令都可通过 --config 指定覆盖配置文件，或用 --set a.b.c=value 覆盖任意参数，
便于 A 的数据到位后不改一行代码直接切换。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .config import get, load_config


def _cfg(args) -> dict[str, Any]:
    return load_config(args.config, args.set)


def _dump(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def cmd_sample(args) -> None:
    from scripts.make_sample_data import main as gen_main
    argv = ["make_sample_data", "--n", str(args.n), "--seed", str(args.seed)]
    if args.out:
        argv += ["--out", args.out]
    sys.argv = argv
    gen_main()


def cmd_build(args) -> None:
    from .service import RecommendationService
    cfg = _cfg(args)
    data = args.data or get(cfg, "data.path", "data/sample/works.csv")
    m = RecommendationService.build(
        data_path=data, cfg=cfg, overrides=None,
        config_file=None, with_neighbors=not args.no_neighbors,
        verbose=True)
    print("\n构建完成：")
    print(f"  作品数     : {m['n_works']}")
    print(f"  向量后端   : {m['backend']}")
    print(f"  校验摘要   : {m['validation_summary']}")
    print(f"  产物清单   : {m['manifest_path']}")
    for k, v in m["paths"].items():
        print(f"    - {k}: {v}")


def cmd_validate(args) -> None:
    """只跑数据校验，给 A 同学确认数据是否可直接用。"""
    from .config import resolve_path
    from .datasource import load_records, normalize_records
    from .taxonomy import Taxonomy
    from .utils import write_json
    cfg = _cfg(args)
    path = resolve_path(cfg, args.data or get(cfg, "data.path"))
    raw, desc = load_records(path, None, encoding=get(cfg, "data.encoding", "utf-8-sig"))
    works, rep = normalize_records(raw, Taxonomy(), cfg, path)
    out = Path(get(cfg, "paths.outputs", "outputs")) / "validation_report.json"
    if not out.is_absolute():
        out = resolve_path(cfg, str(out))
    write_json(out, rep.to_dict())
    print(f"数据源: {desc}")
    print(rep.summary())
    print(f"字段覆盖率:")
    for f, v in rep.field_coverage.items():
        print(f"  {f:<14} {v['ratio'] * 100:5.1f}%  (缺失 {v['missing']})")
    if rep.warnings:
        print(f"警告样例（共 {rep.warnings_total} 条）:")
        for w in rep.warnings[:8]:
            print("  - " + w)
    if rep.errors:
        print(f"错误（共 {len(rep.errors)} 条）:")
        for e in rep.errors[:8]:
            print("  - " + e)
    print(f"\n完整报告: {out}")


def cmd_search(args) -> None:
    from .service import RecommendationService
    svc = RecommendationService(cfg=_cfg(args))
    _dump(svc.search(args.q, limit=args.limit))


def cmd_recommend(args) -> None:
    from .service import RecommendationService
    svc = RecommendationService(cfg=_cfg(args))
    wid = args.id
    if not wid and args.title:
        hits = svc.search(args.title, limit=1)
        if not hits:
            print(f"搜索不到作品: {args.title}", file=sys.stderr)
            sys.exit(2)
        wid = hits[0]["work_id"]
        print(f"# 匹配作品: {hits[0]['title']} ({wid})")
    if not wid:
        print("请提供 --id 或 --title", file=sys.stderr)
        sys.exit(2)
    res = svc.recommend(wid, strategy=args.strategy,
                        exploration=args.exploration, k=args.k)
    if args.json:
        _dump(res)
        return
    print(f"\n《{res['title']}》 [{res['category']}]  方案={res['strategy_label']} "
          f"探索程度={res['exploration']:.2f}  λ={res['meta'].get('lambda')}")
    for lane, block in res["lanes"].items():
        print(f"\n== {block['label']} ({block['count']} 部 / 候选池 {block['candidate_pool_size']}) ==")
        print(f"   规则: {block['rule']}")
        for it in block["items"]:
            print(f"   {it['rank']}. {it['title']} [{it['category']}] "
                  f"score={it['score']:.3f} rel={it['relevance']:.3f}")
            print(f"      理由: {it['reason']}")
            for e in it["evidence"][:2]:
                print(f"        · {e['type']}/{e['label']} <- {e['source_field']}")
    for n in res["notices"]:
        print("  ! " + n)
    print(f"\n耗时 {res['meta']['elapsed_ms']} ms | 后端 {res['meta']['backend']} "
          f"| 候选来源 {res['meta']['candidate_source']}")


def cmd_compare(args) -> None:
    from .service import RecommendationService
    svc = RecommendationService(cfg=_cfg(args))
    wid = args.id
    if not wid and args.title:
        hits = svc.search(args.title, limit=1)
        if not hits:
            print(f"搜索不到作品: {args.title}", file=sys.stderr)
            sys.exit(2)
        wid = hits[0]["work_id"]
    res = svc.compare(wid, k=args.k)
    if args.json:
        _dump(res)
        return
    print(f"《{res['title']}》 三种方案对比（同类栏前 {args.k} 部）")
    for s, block in res["strategies"].items():
        print(f"\n-- {block['label']} --")
        for lane in ("same", "cross"):
            items = block["lanes"][lane]["items"]
            print(f"  {lane}: " + " | ".join(f"{i['rank']}.{i['title']}({i['relevance']:.2f})"
                                            for i in items))


def cmd_experiment(args) -> None:
    from .experiment.runner import run_experiment
    cfg = _cfg(args)
    out = run_experiment(cfg, test_size=args.test_size, seed=args.seed,
                         strategies=args.strategies.split(",") if args.strategies else None,
                         verbose=True)
    print("\n实验完成：")
    for k, v in out["paths"].items():
        print(f"  {k}: {v}")


def cmd_deliver(args) -> None:
    from scripts.build_b_delivery import main as deliver_main
    argv = []
    if args.out:
        argv += ["--out", args.out]
    if args.xlsx:
        argv += ["--xlsx", args.xlsx]
    if args.k:
        argv += ["--k", str(args.k)]
    if args.exploration is not None:
        argv += ["--exploration", str(args.exploration)]
    argv += ["--repeat", str(args.repeat)]
    deliver_main(argv, cfg=_cfg(args))


def cmd_polish_reasons(args) -> None:
    from scripts.polish_reasons import main as polish_main
    cfg = _cfg(args)
    argv = ["--limit", str(args.limit), "--work-ids", args.work_ids,
            "--strategy", args.strategy, "--explorations", args.explorations,
            "--k", str(args.k), "--batch-size", str(args.batch_size)]
    if args.dry_run:
        argv.append("--dry-run")
    if args.review:
        argv += ["--review", args.review]
    polish_main(argv, cfg=cfg)


def cmd_serve(args) -> None:
    from .server import run_server
    cfg = _cfg(args)
    if args.port:
        cfg["server"]["port"] = args.port
    if args.host:
        cfg["server"]["host"] = args.host
    run_server(cfg)


def cmd_health(args) -> None:
    from .service import RecommendationService
    svc = RecommendationService(cfg=_cfg(args), auto_build=False)
    _dump(svc.health())


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m recsys",
                                description="面向兴趣拓展的影视作品发现与推荐系统 · 推荐算法模块")
    p.add_argument("--config", help="覆盖配置文件（JSON，字段会与 config/default.json 深度合并）")
    p.add_argument("--set", action="append", default=[], metavar="a.b.c=value",
                   help="覆盖任意配置，可重复，如 --set rerank.exploration=0.8")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("sample", help="生成合成样例数据（无真实数据时跑通用）")
    s.add_argument("--n", type=int, default=140)
    s.add_argument("--seed", type=int, default=20261122)
    s.add_argument("--out", help="输出 CSV 路径（默认 data/sample/works.csv）")
    s.set_defaults(func=cmd_sample)

    s = sub.add_parser("build", help="离线构建特征、候选集与校验报告")
    s.add_argument("--data", help="A 同学的数据文件/目录（csv/json/jsonl/sqlite）")
    s.add_argument("--no-neighbors", action="store_true", help="跳过候选集预计算")
    s.set_defaults(func=cmd_build)

    s = sub.add_parser("validate", help="只校验 A 的数据，输出字段覆盖率与问题清单")
    s.add_argument("--data")
    s.set_defaults(func=cmd_validate)

    s = sub.add_parser("search", help="按名称/别名搜索作品")
    s.add_argument("--q", required=True)
    s.add_argument("--limit", type=int, default=20)
    s.set_defaults(func=cmd_search)

    s = sub.add_parser("recommend", help="生成两栏推荐 + 推荐理由")
    s.add_argument("--id", help="作品 ID")
    s.add_argument("--title", help="按标题搜索后推荐")
    s.add_argument("--strategy", default="diverse",
                   choices=["baseline", "vector", "diverse"])
    s.add_argument("--exploration", type=float, default=None, help="探索程度 0-1")
    s.add_argument("--k", type=int, default=None)
    s.add_argument("--json", action="store_true", help="输出完整 JSON（供前端调试）")
    s.set_defaults(func=cmd_recommend)

    s = sub.add_parser("compare", help="并排对比三种方案")
    s.add_argument("--id")
    s.add_argument("--title")
    s.add_argument("--k", type=int, default=8)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_compare)

    s = sub.add_parser("experiment", help="运行三方案对比实验，生成指标/图表/盲评表")
    s.add_argument("--test-size", type=int, default=None)
    s.add_argument("--seed", type=int, default=None)
    s.add_argument("--strategies", help="逗号分隔，默认 baseline,vector,diverse")
    s.set_defaults(func=cmd_experiment)

    s = sub.add_parser("deliver", help="生成 B 正式交付包（A 评测四种子 × 三方案 × 两栏）")
    s.add_argument("--out", default="", help="交付包输出目录，默认 B交付包/")
    s.add_argument("--xlsx", default="", help="A 的评测工作簿路径")
    s.add_argument("--k", type=int, default=None, help="每栏展示数，默认取 experiment.evaluation_k")
    s.add_argument("--exploration", type=float, default=None)
    s.add_argument("--repeat", type=int, default=3, help="耗时统计重复次数，取中位数")
    s.set_defaults(func=cmd_deliver)

    s = sub.add_parser("polish-reasons",
                       help="可选：离线批量预生成大模型润色理由（默认关闭、断网可降级）")
    s.add_argument("--limit", type=int, default=20, help="处理前 N 部作品")
    s.add_argument("--work-ids", default="", help="逗号分隔的作品 ID")
    s.add_argument("--strategy", default="diverse")
    s.add_argument("--explorations", default="0.3,0.5,0.7,0.9")
    s.add_argument("--k", type=int, default=5)
    s.add_argument("--batch-size", type=int, default=6)
    s.add_argument("--dry-run", action="store_true", help="只统计，不调用模型")
    s.add_argument("--review", default=None, help="审阅表输出路径")
    s.set_defaults(func=cmd_polish_reasons)

    s = sub.add_parser("serve", help="启动零依赖 HTTP API（供 C 同学前端调用）")
    s.add_argument("--port", type=int)
    s.add_argument("--host")
    s.set_defaults(func=cmd_serve)

    s = sub.add_parser("health", help="检查产物与服务状态")
    s.set_defaults(func=cmd_health)
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except KeyboardInterrupt:
        print("\n已中断")
    except Exception as exc:
        print(f"错误: {type(exc).__name__}: {exc}", file=sys.stderr)
        if "--debug" in (argv or sys.argv):
            raise
        sys.exit(1)
