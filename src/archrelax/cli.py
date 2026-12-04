"""建筑规范条文零结果放宽检索结构化命令行接口（供本地调试与终端演示）。"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

from archrelax.db_store import BuildingCodeLedger, resolve_arc_db_path
from archrelax.http_app import create_arc_http_server
from archrelax.pipeline import (
    CodeArticlePipelineConflictError,
    CodeArticlePipelineReviewAccessError,
    CodeArticlePipelineReviewNotFoundError,
    CodeArticlePipelineStaleReceiptError,
    CodeRelaxPipeline,
)
from archrelax.seed_loader import load_arc_baseline_seed, load_arc_dirty_bundle


def _print_arc_json(payload: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _open_arc_runtime(db_arg: Optional[str], auto_seed: bool = True) -> tuple[BuildingCodeLedger, CodeRelaxPipeline]:
    db_path = resolve_arc_db_path(db_arg)
    store = BuildingCodeLedger(db_path)
    if auto_seed:
        load_arc_baseline_seed(store.connection, force=False)
    return store, CodeRelaxPipeline(store)


def build_arc_parser() -> argparse.ArgumentParser:
    """构建建筑规范条文零结果放宽检索子命令解析器。"""
    parser = argparse.ArgumentParser(
        prog="archrelax",
        description="建筑规范条文零结果放宽检索 — 面向设计院审图规范检索员的纯标准库后端工具",
    )
    parser.add_argument("--db", default=None, help="SQLite 数据库路径（默认读取 ARCHRELAX_DB_PATH）")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init-db", help="初始化 SQLite WAL 表结构并装载基线样例数据")
    p_init.add_argument("--force", action="store_true", help="强制清空后重新装载基线数据")
    p_init.add_argument("--seed", default=None, help="自定义基线种子 JSON 路径")

    sub.add_parser("status", help="输出服务台账统计、四维世代与熔断开关状态")

    p_serve = sub.add_parser("serve", help="启动 ThreadingHTTPServer 在线接口服务")
    p_serve.add_argument("--host", default="0.0.0.0", help="监听主机地址")
    p_serve.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("ARCHRELAX_PORT", str(18259))),
        help="监听端口（默认 18259）",
    )

    p_query = sub.add_parser("search-articles", help="执行一次在线建筑规范条文零结果放宽检索并签发回执")
    p_query.add_argument("--query", required=True, help="待处理业务查询文本")
    p_query.add_argument("--at", default="2026-12-02T10:00:00Z", help="评估时间戳（ISO-8601 UTC）")
    p_query.add_argument("--zone", default="", help="目标业务分区（code_discipline）")
    p_query.add_argument("--limit", type=int, default=5, help="最大返回条数")
    p_query.add_argument("--user-id", default=None, help="访问授权用户标识")
    p_query.add_argument("--subject-id", default="", help="实验分流主体标识")
    p_query.add_argument("--layer", default="", help="互斥实验层名")
    p_query.add_argument("--history", action="append", default=[], help="多轮会话历史上下文（可多次传入）")
    p_query.add_argument("--export-receipt", default=None, help="原子导出回执 JSON 文件路径")

    p_dirty = sub.add_parser("demo-dirty", help="演练脏查询退化、零结果轨迹与坏行隔离暂存")
    p_dirty.add_argument("--bundle", default=None, help="脏数据演练包 JSON 路径")

    p_stage = sub.add_parser("stage", help="暂存一批待发布目录 JSON 记录并隔离非法行")
    p_stage.add_argument("--batch-id", required=True, help="暂存批次编号")
    p_stage.add_argument("--input", required=True, help="待暂存 JSON 数组文件路径")
    p_stage.add_argument("--at", default="2026-12-02T11:00:00Z", help="操作时间戳")

    p_pub = sub.add_parser("publish", help="按预期世代乐观锁签发暂存批次")
    p_pub.add_argument("--batch-id", required=True, help="暂存批次编号")
    p_pub.add_argument("--expected-gen", type=int, required=True, help="预期当前目录世代号")
    p_pub.add_argument("--at", default="2026-12-02T11:05:00Z", help="操作时间戳")

    p_rest = sub.add_parser("restore", help="按预期世代乐观锁回滚至历史目录快照")
    p_rest.add_argument("--target-gen", type=int, required=True, help="目标历史快照世代号")
    p_rest.add_argument("--expected-gen", type=int, required=True, help="预期当前目录世代号")
    p_rest.add_argument("--at", default="2026-12-02T11:10:00Z", help="操作时间戳")

    p_verify = sub.add_parser("verify-receipt", help="校验历史回执是否仍然有效")
    p_verify.add_argument("--receipt-id", required=True, help="回执编号")

    p_fb = sub.add_parser("feedback", help="提交绑定回执的确认反馈")
    p_fb.add_argument("--receipt-id", required=True, help="回执编号")
    p_fb.add_argument("--note", default="cli_confirmed", help="反馈备注")
    p_fb.add_argument("--at", default="2026-12-02T11:15:00Z", help="反馈时间戳")

    p_review = sub.add_parser(
        "review-corrections",
        aliases=["review-receipt", "recheck", "review", "citation-review"],
        help="从放宽回执提交待审纠偏词并复核原引用能否沿用",
    )
    p_review.add_argument("--receipt-id", required=True, help="放宽回执编号（TRC-...）")
    p_review.add_argument("--term", action="append", default=[], help="待审纠偏词（可多次传入）")
    p_review.add_argument("--input", default=None, help="完整纠偏请求 JSON 文件路径（含 corrections/terms 等）")
    p_review.add_argument("--user-id", default=None, help="审图员账号标识（受授权窗口校验）")
    p_review.add_argument("--at", default="2026-12-02T10:00:00Z", help="复核评估时间戳（ISO-8601 UTC）")
    p_review.add_argument("--zone", default="", help="试查目标业务分区（code_discipline），默认全分区")
    p_review.add_argument("--limit", type=int, default=5, help="试查榜单截断条数（默认 5）")

    p_rresult = sub.add_parser("review-result", aliases=["review-read"], help="读取回执最新纠偏复核结果")
    p_rresult.add_argument("--receipt-id", default=None, help="放宽回执编号（与 --review-id 二选一）")
    p_rresult.add_argument("--review-id", default=None, help="复核结果编号（REV-...）")
    p_rresult.add_argument("--user-id", default=None, help="审图员账号标识（受授权窗口校验）")
    p_rresult.add_argument("--at", default="2026-12-02T10:00:00Z", help="读取时间戳（ISO-8601 UTC）")

    return parser


def run_arc_cli(argv: Optional[Sequence[str]] = None) -> int:
    """解析命令行参数并执行对应的建筑规范条文零结果放宽检索子命令。"""
    parser = build_arc_parser()
    ns = parser.parse_args(list(argv) if argv is not None else None)

    if ns.command == "init-db":
        store, _ = _open_arc_runtime(ns.db, auto_seed=False)
        try:
            seed_path = Path(ns.seed) if ns.seed else None
            res = load_arc_baseline_seed(store.connection, seed_path=seed_path, force=bool(ns.force))
            res["db_path"] = str(store.arc_db_path)
            _print_arc_json(res)
            return 0
        finally:
            store.close()

    store, pipe = _open_arc_runtime(ns.db, auto_seed=True)
    try:
        if ns.command == "status":
            _print_arc_json(pipe.read_arc_status())
            return 0

        if ns.command == "serve":
            srv = create_arc_http_server(ns.host, ns.port, pipe)

            def _stop_handler(_signum: int, _frame: Any) -> None:
                raise KeyboardInterrupt()

            signal.signal(signal.SIGTERM, _stop_handler)
            sys.stdout.write(
                json.dumps(
                    {"event": "server_ready", "service": "archrelax", "host": ns.host, "port": ns.port},
                    ensure_ascii=False,
                )
                + "\n"
            )
            sys.stdout.flush()
            try:
                srv.serve_forever(poll_interval=0.2)
            except KeyboardInterrupt:
                pass
            finally:
                srv.server_close()
            return 0

        if ns.command == "search-articles":
            export_path = Path(ns.export_receipt) if ns.export_receipt else None
            out = pipe.execute_arc_query(
                query_text=ns.query,
                at=ns.at,
                zone=ns.zone,
                limit=ns.limit,
                user_id=ns.user_id,
                subject_id=ns.subject_id,
                layer=ns.layer,
                history=ns.history or None,
                export_receipt_path=export_path,
            )
            _print_arc_json(out)
            return 0

        if ns.command == "demo-dirty":
            bundle = load_arc_dirty_bundle(Path(ns.bundle) if ns.bundle else None)
            dq = bundle["dirty_query"]
            zq = bundle["zero_query"]
            dirty_res = pipe.execute_arc_query(
                query_text=str(dq.get("text", "")),
                at=str(dq.get("at", "2026-12-02T10:00:00Z")),
                zone=str(dq.get("zone", "")),
                user_id=dq.get("user_id"),
                subject_id=str(dq.get("subject_id", "")),
                history=dq.get("history"),
            )
            zero_res = pipe.execute_arc_query(
                query_text=str(zq.get("text", "")),
                at=str(zq.get("at", "2026-12-02T10:00:00Z")),
                zone=str(zq.get("zone", "")),
                user_id=zq.get("user_id"),
                subject_id=str(zq.get("subject_id", "")),
                history=zq.get("history"),
            )
            stage_res = pipe.stage_arc_catalog_batch(
                batch_id=str(bundle.get("dirty_batch_id", "arc-dirty-demo")),
                rows=list(bundle.get("stage_rows", [])),
                at="2026-12-02T10:05:00Z",
            )
            _print_arc_json(
                {
                    "dirty_query_outcome": dirty_res["outcome_code"],
                    "dirty_match_count": len(dirty_res["matched_articles"]),
                    "dirty_receipt_id": dirty_res["receipt"]["receipt_id"],
                    "zero_query_outcome": zero_res["outcome_code"],
                    "zero_relaxation_trace": zero_res["recall"]["relaxation_trace"],
                    "stage_isolation": stage_res,
                }
            )
            return 0

        if ns.command == "stage":
            rows = json.loads(Path(ns.input).read_text(encoding="utf-8"))
            _print_arc_json(pipe.stage_arc_catalog_batch(ns.batch_id, rows, ns.at))
            return 0

        if ns.command == "publish":
            _print_arc_json(pipe.publish_arc_catalog_batch(ns.batch_id, ns.expected_gen, ns.at))
            return 0

        if ns.command == "restore":
            _print_arc_json(pipe.restore_arc_catalog_generation(ns.target_gen, ns.expected_gen, ns.at))
            return 0

        if ns.command == "verify-receipt":
            chk = pipe.verify_arc_receipt(ns.receipt_id)
            _print_arc_json(chk)
            return 0 if chk["valid"] else 2

        if ns.command == "feedback":
            _print_arc_json(pipe.submit_arc_feedback(ns.receipt_id, ns.note, ns.at))
            return 0

        if ns.command in ("review-corrections", "review-receipt", "recheck"):
            if ns.input:
                payload = json.loads(Path(ns.input).read_text(encoding="utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("ARC_REVIEW_INPUT_MUST_BE_OBJECT")
            else:
                payload = {"terms": list(ns.term or [])}
            payload.setdefault("at", ns.at)
            if ns.user_id:
                payload.setdefault("user_id", ns.user_id)
            payload.setdefault("zone", ns.zone)
            payload.setdefault("limit", ns.limit)
            _print_arc_json(pipe.submit_arc_citation_review(ns.receipt_id, payload, at=ns.at))
            return 0

        if ns.command in ("review-result", "review-read"):
            if ns.review_id:
                report = pipe.get_arc_citation_review(
                    receipt_id=ns.receipt_id or "",
                    user_id=ns.user_id,
                    at=ns.at,
                    review_id=ns.review_id,
                )
            else:
                if not ns.receipt_id:
                    raise ValueError("ARC_RECEIPT_ID_OR_REVIEW_ID_REQUIRED")
                report = pipe.get_arc_citation_review(
                    receipt_id=ns.receipt_id,
                    user_id=ns.user_id,
                    at=ns.at,
                )
            _print_arc_json(report)
            return 0

        return 2
    except CodeArticlePipelineReviewAccessError as exc:
        _print_arc_json(exc.serialize_arc_access())
        return 2
    except CodeArticlePipelineReviewNotFoundError as exc:
        _print_arc_json({"error": exc.arc_reason_code, "target": exc.arc_target, "kind": exc.arc_kind})
        return 2
    except (CodeArticlePipelineConflictError, CodeArticlePipelineStaleReceiptError, ValueError) as exc:
        _print_arc_json({"error": str(exc)})
        return 2
    finally:
        store.close()
