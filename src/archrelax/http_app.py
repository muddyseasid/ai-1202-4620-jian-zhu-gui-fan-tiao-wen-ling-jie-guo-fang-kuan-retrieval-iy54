"""建筑规范条文零结果放宽检索标准库 ThreadingHTTPServer HTTP API 服务。"""

from __future__ import annotations

import json
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple

from archrelax.pipeline import (
    CodeArticlePipelineConflictError,
    CodeArticlePipelineReviewAccessError,
    CodeArticlePipelineReviewNotFoundError,
    CodeArticlePipelineStaleReceiptError,
    CodeRelaxPipeline,
)

ARC_ROUTES: Tuple[Dict[str, str], ...] = (
    {"method": "GET", "path": "/healthz", "summary": "服务健康检查与四维世代快照"},
    {"method": "GET", "path": "/routes", "summary": "列出全部已注册 HTTP 路由"},
    {"method": "GET", "path": "/api/v1/editions", "summary": "查询词典、目录、限制与遥测世代"},
    {"method": "GET", "path": "/api/v1/articles", "summary": "按查询参数执行建筑规范条文零结果放宽检索"},
    {"method": "POST", "path": "/api/v1/articles", "summary": "按 JSON 请求体执行建筑规范条文零结果放宽检索"},
    {"method": "GET", "path": "/api/v1/lexicon", "summary": "列出当前词典规则"},
    {"method": "POST", "path": "/api/v1/lexicon", "summary": "新增或更新词典规则并推进世代"},
    {"method": "GET", "path": "/api/v1/catalog", "summary": "列出在线主目录记录"},
    {"method": "POST", "path": "/api/v1/catalog/stage", "summary": "暂存目录变更批次并隔离坏行"},
    {"method": "POST", "path": "/api/v1/catalog/publish", "summary": "按乐观锁签发暂存批次"},
    {"method": "POST", "path": "/api/v1/catalog/restore", "summary": "按乐观锁回滚至历史目录世代"},
    {"method": "POST", "path": "/api/v1/restrictions", "summary": "设置或解除禁售/停权约束"},
    {"method": "POST", "path": "/api/v1/grants", "summary": "更新或撤销会话/文档访问授权"},
    {"method": "POST", "path": "/api/v1/telemetry", "summary": "写入双时点遥测或实验指标读数"},
    {"method": "POST", "path": "/api/v1/breaker/trip", "summary": "手工触发保护熔断"},
    {"method": "POST", "path": "/api/v1/breaker/reset", "summary": "重置保护熔断开关"},
    {"method": "GET", "path": "/api/v1/receipts/<receipt_id>", "summary": "核验历史回执是否仍与在线世代一致"},
    {"method": "POST", "path": "/api/v1/receipts/<receipt_id>/feedback", "summary": "提交绑定回执的业务反馈（陈旧回执返回 409）"},
    {"method": "POST", "path": "/api/v1/receipts/<receipt_id>/corrections", "summary": "从放宽回执提交待审纠偏词并执行一次性试查复核"},
    {"method": "POST", "path": "/api/v1/receipts/<receipt_id>/review", "summary": "提交纠偏词并生成原引用复核报告（corrections 别名入口）"},
    {"method": "GET", "path": "/api/v1/receipts/<receipt_id>/review", "summary": "读取该回执最新纠偏复核结果（账号到期拒绝，403）"},
    {"method": "GET", "path": "/api/v1/receipts/<receipt_id>/reviews", "summary": "列出该回执的全部纠偏复核记录"},
    {"method": "GET", "path": "/api/v1/reviews/<review_id>", "summary": "按复核编号读取纠偏复核结果"},
    {"method": "POST", "path": "/api/v1/reviews", "summary": "以 receipt_id 字段提交纠偏词复核（别名入口）"},
)


class CodeArticleHttpServer(ThreadingHTTPServer):
    """持有建筑规范条文零结果放宽检索管道实例的多线程标准库 HTTP 服务器。"""

    allow_reuse_address = True

    def __init__(self, server_address: Tuple[str, int], pipeline: CodeRelaxPipeline) -> None:
        self.arc_pipeline = pipeline
        super().__init__(server_address, CodeArticleRequestHandler)


class CodeArticleRequestHandler(BaseHTTPRequestHandler):
    """处理建筑规范条文零结果放宽检索全部 JSON HTTP 请求并统一映射业务状态码。"""

    server_version = "archrelax-stdlib/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_arc_json(self, status: int, body: Dict[str, Any]) -> None:
        raw = json.dumps(body, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(int(status))
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("X-Service-Package", "archrelax")
        self.end_headers()
        self.wfile.write(raw)

    def _read_arc_body(self) -> Dict[str, Any]:
        raw_len = self.headers.get("Content-Length", "0").strip()
        try:
            size = int(raw_len)
        except ValueError as exc:
            raise ValueError("ARC_INVALID_CONTENT_LENGTH") from exc
        if size <= 0:
            return {}
        if size > 1_048_576:
            raise ValueError("ARC_PAYLOAD_TOO_LARGE")
        blob = self.rfile.read(size)
        try:
            parsed = json.loads(blob.decode("utf-8"))
        except Exception as exc:
            raise ValueError("ARC_INVALID_JSON") from exc
        if not isinstance(parsed, dict):
            raise ValueError("ARC_BODY_MUST_BE_OBJECT")
        return parsed

    @property
    def _pipe(self) -> CodeRelaxPipeline:
        return self.server.arc_pipeline  # type: ignore[attr-defined]

    def _arc_request_actor(self, qs: Optional[Dict[str, List[str]]] = None) -> Optional[str]:
        """从查询参数或请求头解析审图员账号标识（复核入口账号闸使用）。"""
        if qs is not None:
            for arc_key in ("user_id", "uid", "account", "reviewer_id"):
                arc_vals = qs.get(arc_key)
                if arc_vals and str(arc_vals[0]).strip():
                    return str(arc_vals[0]).strip()
        for arc_header in ("X-User-Id", "X-Arc-User-Id", "X-Reviewer-Id"):
            arc_val = self.headers.get(arc_header, "").strip()
            if arc_val:
                return arc_val
        arc_auth = self.headers.get("Authorization", "").strip()
        if arc_auth.lower().startswith("bearer "):
            arc_token = arc_auth[7:].strip()
            if arc_token:
                return arc_token
        return None

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        route = parsed.path.rstrip("/") or "/"
        qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)

        def _q(name: str, default: str = "") -> str:
            return qs.get(name, [default])[0] or default

        try:
            if route == "/healthz":
                status = self._pipe.read_arc_status()
                status["status"] = "ok"
                self._send_arc_json(HTTPStatus.OK, status)
                return

            if route == "/routes":
                self._send_arc_json(
                    HTTPStatus.OK,
                    {"service": "archrelax", "routes": list(ARC_ROUTES)},
                )
                return

            if route == "/api/v1/editions":
                status = self._pipe.read_arc_status()
                self._send_arc_json(
                    HTTPStatus.OK,
                    {
                        "service": "archrelax",
                        "editions": status["editions"],
                        "active_schema": status["active_schema"],
                        "breaker_tripped": status["breaker_tripped"],
                    },
                )
                return

            if route == "/api/v1/lexicon":
                self._send_arc_json(
                    HTTPStatus.OK,
                    {"rules": self._pipe.list_arc_lexicon_rules()},
                )
                return

            if route == "/api/v1/catalog":
                self._send_arc_json(
                    HTTPStatus.OK,
                    {"articles": self._pipe.list_arc_catalog_items()},
                )
                return

            if route == "/api/v1/articles":
                q_text = _q("q", _q("query", ""))
                at = _q("at", "2026-12-02T10:00:00Z")
                zone = _q("zone", _q("code_discipline", ""))
                user_id = _q("user_id", "") or None
                subject_id = _q("subject_id", "")
                layer = _q("layer", "")
                try:
                    limit = max(1, min(20, int(_q("limit", "5"))))
                except ValueError:
                    limit = 5
                result = self._pipe.execute_arc_query(
                    query_text=q_text,
                    at=at,
                    zone=zone,
                    limit=limit,
                    user_id=user_id,
                    subject_id=subject_id,
                    layer=layer,
                )
                self._send_arc_json(HTTPStatus.OK, result)
                return

            if route.startswith("/api/v1/reviews/"):
                review_id = urllib.parse.unquote(route[len("/api/v1/reviews/"):])
                if "/" not in review_id and review_id:
                    report = self._pipe.get_arc_citation_review(
                        receipt_id="",
                        user_id=self._arc_request_actor(qs),
                        at=_q("at", _q("evaluated_at", "2026-12-02T10:00:00Z")),
                        review_id=review_id,
                    )
                    self._send_arc_json(HTTPStatus.OK, report)
                    return

            if route.startswith("/api/v1/receipts/"):
                tail = route[len("/api/v1/receipts/"):]
                parts = [urllib.parse.unquote(p) for p in tail.split("/") if p]
                if len(parts) == 2 and parts[1] in (
                    "review",
                    "result",
                    "recheck-result",
                    "recheck",
                    "corrections",
                    "correction",
                    "citation-review",
                    "review-corrections",
                ):
                    rid = parts[0]
                    report = self._pipe.get_arc_citation_review(
                        receipt_id=rid,
                        user_id=self._arc_request_actor(qs),
                        at=_q("at", _q("evaluated_at", _q("review_at", "2026-12-02T10:00:00Z"))),
                        review_id=_q("review_id", "") or None,
                    )
                    self._send_arc_json(HTTPStatus.OK, report)
                    return
                if len(parts) == 2 and parts[1] in ("reviews", "correction-list", "review-list"):
                    rid = parts[0]
                    listing = self._pipe.list_arc_citation_reviews(
                        receipt_id=rid,
                        user_id=self._arc_request_actor(qs),
                        at=_q("at", "2026-12-02T10:00:00Z"),
                    )
                    self._send_arc_json(HTTPStatus.OK, listing)
                    return
                if len(parts) == 1 and parts[0]:
                    rid = parts[0]
                    chk = self._pipe.verify_arc_receipt(rid)
                    code = HTTPStatus.OK if chk["valid"] else HTTPStatus.CONFLICT
                    if chk["reason_code"] == "ARC_RECEIPT_NOT_FOUND":
                        code = HTTPStatus.NOT_FOUND
                    summary = self._pipe.peek_arc_latest_review_summary(rid)
                    if summary is not None:
                        # 原回执核验入口内嵌复核摘要；带账号身份时同样受权限闸约束，
                        # 账号到期/撤销拒绝读取复核结果；无身份的既有回执核验保持开放。
                        arc_uid = self._arc_request_actor(qs)
                        if arc_uid is not None:
                            self._pipe.arc_review.authorize_arc_reviewer(
                                arc_uid, _q("at", "2026-12-02T10:00:00Z")
                            )
                        chk["citation_review"] = summary
                    self._send_arc_json(code, chk)
                    return

            self._send_arc_json(
                HTTPStatus.NOT_FOUND,
                {"error": "ARC_ROUTE_NOT_FOUND", "path": route},
            )
        except CodeArticlePipelineReviewAccessError as exc:
            self._send_arc_json(HTTPStatus.FORBIDDEN, exc.serialize_arc_access())
        except CodeArticlePipelineReviewNotFoundError as exc:
            self._send_arc_json(
                HTTPStatus.NOT_FOUND,
                {"error": exc.arc_reason_code, "target": exc.arc_target, "kind": exc.arc_kind},
            )

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        route = parsed.path.rstrip("/") or "/"
        try:
            body = self._read_arc_body()
        except ValueError as exc:
            self._send_arc_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        at = str(body.get("at", "2026-12-02T10:00:00Z"))
        try:
            if route == "/api/v1/articles":
                hist_raw = body.get("history")
                hist_list: Optional[List[str]] = [str(x) for x in hist_raw] if isinstance(hist_raw, list) else None
                res = self._pipe.execute_arc_query(
                    query_text=str(body.get("query", body.get("text", ""))),
                    at=at,
                    zone=str(body.get("zone", body.get("code_discipline", ""))),
                    limit=max(1, min(20, int(body.get("limit", 5)))),
                    user_id=str(body["user_id"]) if body.get("user_id") else None,
                    subject_id=str(body.get("subject_id", "")),
                    layer=str(body.get("layer", "")),
                    history=hist_list,
                )
                self._send_arc_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/lexicon":
                res = self._pipe.upsert_arc_lexicon_rule(body, at=at)
                self._send_arc_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/catalog/stage":
                rows = body.get("rows", [])
                if not isinstance(rows, list):
                    raise ValueError("ARC_ROWS_MUST_BE_LIST")
                res = self._pipe.stage_arc_catalog_batch(
                    batch_id=str(body.get("batch_id", "")),
                    rows=rows,
                    at=at,
                )
                self._send_arc_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/catalog/publish":
                res = self._pipe.publish_arc_catalog_batch(
                    batch_id=str(body.get("batch_id", "")),
                    expected_generation=int(body.get("expected_generation", 0)),
                    at=at,
                )
                self._send_arc_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/catalog/restore":
                res = self._pipe.restore_arc_catalog_generation(
                    target_generation=int(body.get("target_generation", 0)),
                    expected_generation=int(body.get("expected_generation", 0)),
                    at=at,
                )
                self._send_arc_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/restrictions":
                res = self._pipe.set_arc_restriction(body, at=at)
                self._send_arc_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/grants":
                res = self._pipe.upsert_arc_grant(body, at=at)
                self._send_arc_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/telemetry":
                res = self._pipe.ingest_arc_telemetry(body, at=at)
                self._send_arc_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/breaker/trip":
                res = self._pipe.trip_arc_breaker(str(body.get("reason", "ARC_MANUAL_TRIP")), at=at)
                self._send_arc_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/breaker/reset":
                res = self._pipe.reset_arc_breaker(at=at)
                self._send_arc_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/reviews":
                rid = str(body.get("receipt_id", body.get("receipt", ""))).strip()
                if not rid:
                    raise ValueError("ARC_MISSING_RECEIPT_ID")
                if not CodeRelaxPipeline._arc_pick_actor_id(body):
                    arc_hdr_actor = self._arc_request_actor()
                    if arc_hdr_actor:
                        body["user_id"] = arc_hdr_actor
                res = self._pipe.submit_arc_citation_review(rid, body, at=None)
                self._send_arc_json(HTTPStatus.OK, res)
                return

            if route.startswith("/api/v1/receipts/"):
                arc_review_suffixes = (
                    "/corrections",
                    "/correction",
                    "/correct",
                    "/review",
                    "/recheck",
                    "/citation-review",
                    "/citation-recheck",
                    "/review-corrections",
                    "/correction-recheck",
                    "/recheck-corrections",
                )
                for arc_suffix in arc_review_suffixes:
                    if route.endswith(arc_suffix):
                        rid = urllib.parse.unquote(
                            route[len("/api/v1/receipts/"):-len(arc_suffix)]
                        )
                        if not CodeRelaxPipeline._arc_pick_actor_id(body):
                            arc_hdr_actor = self._arc_request_actor()
                            if arc_hdr_actor:
                                body["user_id"] = arc_hdr_actor
                        res = self._pipe.submit_arc_citation_review(rid, body, at=None)
                        self._send_arc_json(HTTPStatus.OK, res)
                        return

            if route.startswith("/api/v1/receipts/") and route.endswith("/feedback"):
                rid = urllib.parse.unquote(route[len("/api/v1/receipts/"):-len("/feedback")])
                res = self._pipe.submit_arc_feedback(
                    receipt_id=rid,
                    note=str(body.get("note", "verified")),
                    at=at,
                )
                self._send_arc_json(HTTPStatus.OK, res)
                return

            self._send_arc_json(
                HTTPStatus.NOT_FOUND,
                {"error": "ARC_ROUTE_NOT_FOUND", "path": route},
            )
        except CodeArticlePipelineReviewAccessError as exc:
            self._send_arc_json(HTTPStatus.FORBIDDEN, exc.serialize_arc_access())
        except CodeArticlePipelineReviewNotFoundError as exc:
            self._send_arc_json(
                HTTPStatus.NOT_FOUND,
                {"error": exc.arc_reason_code, "target": exc.arc_target, "kind": exc.arc_kind},
            )
        except CodeArticlePipelineConflictError as exc:
            self._send_arc_json(HTTPStatus.CONFLICT, {"error": str(exc), "conflict": True})
        except CodeArticlePipelineStaleReceiptError as exc:
            self._send_arc_json(
                HTTPStatus.CONFLICT,
                {
                    "error": "ARC_STALE_RECEIPT",
                    "check": exc.arc_check.serialize_arc_check(),
                },
            )
        except (ValueError, KeyError, TypeError) as exc:
            self._send_arc_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})


def create_arc_http_server(host: str, port: int, pipeline: CodeRelaxPipeline) -> CodeArticleHttpServer:
    """构造可立即 serve_forever 或由测试线程托管的 HTTP 服务器实例。"""
    return CodeArticleHttpServer((host, int(port)), pipeline)
