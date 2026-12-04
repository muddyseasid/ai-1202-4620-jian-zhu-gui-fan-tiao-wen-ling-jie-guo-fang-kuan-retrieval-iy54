"""建筑规范条文零结果放宽检索主业务编排管道：串联 7 个独立子包并维护四维版本同步。"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from archrelax.db_store import BuildingCodeLedger
from archrelax.clause_rewriter.service import CodeArticleLexiconService
from archrelax.codebook_store.service import CodeArticleCatalogConflictError, CodeArticleCatalogService
from archrelax.superseded_gate.service import CodeArticleRestrictionService
from archrelax.relaxed_retriever.service import CodeArticleRecallService
from archrelax.citation_metrics.service import CodeArticleTelemetryService
from archrelax.relaxation_ranker.service import CodeArticleRankerService
from archrelax.search_trace.service import CodeArticleAuditService, CodeArticleStaleReceiptError


class CodeRelaxPipeline:
    """负责建筑规范条文零结果放宽检索的在线检索、暂存发布、回滚、禁售更新与回执核验。"""

    def __init__(self, store: BuildingCodeLedger) -> None:
        self.arc_store = store
        self.arc_lock = threading.RLock()
        conn = store.connection
        self.arc_lexicon = CodeArticleLexiconService(conn)
        self.arc_catalog = CodeArticleCatalogService(conn)
        self.arc_restriction = CodeArticleRestrictionService(conn)
        self.arc_recall = CodeArticleRecallService()
        self.arc_telemetry = CodeArticleTelemetryService(conn)
        self.arc_ranker = CodeArticleRankerService(conn)
        self.arc_audit = CodeArticleAuditService(conn)

    def read_arc_status(self) -> Dict[str, Any]:
        """汇总数据库模式、表记录数、四维世代与熔断状态。"""
        with self.arc_lock:
            editions = self.arc_audit.read_arc_editions()
            return {
                "service": "archrelax",
                "title": "建筑规范条文零结果放宽检索",
                "mode": "relaxation",
                "db_path": str(self.arc_store.arc_db_path),
                "journal_mode": self.arc_store.read_arc_journal_mode(),
                "editions": editions.serialize_arc_editions(),
                "active_schema": self.arc_telemetry.active_arc_schema(),
                "breaker_tripped": self.arc_ranker.is_arc_breaker_tripped(),
                "counts": self.arc_store.fetch_arc_counts(),
            }

    def execute_arc_query(
        self,
        query_text: str,
        at: str = "2026-12-02T10:00:00Z",
        zone: str = "",
        limit: int = 5,
        user_id: Optional[str] = None,
        subject_id: str = "",
        layer: str = "",
        history: Optional[Sequence[str]] = None,
        export_receipt_path: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """执行从词典解析、禁售过滤、双路召回、双时点遥测到重排与回执签发的完整链路。"""
        with self.arc_lock:
            parsed = self.arc_lexicon.parse_arc_request(
                query_text,
                at,
                history,
            )
            items = self.arc_catalog.list_arc_items()
            cat_gen = self.arc_catalog.current_arc_cat_gen()
            visibility = self.arc_restriction.evaluate_arc_items(
                items,
                at,
                user_id,
            )
            recall_res = self.arc_recall.retrieve_arc_candidates(
                parsed,
                items,
                visibility,
                zone,
            )
            bundle = self.arc_telemetry.resolve_arc_bundle(items, at)
            plan = self.arc_ranker.rank_arc_candidates(
                recall_res,
                items,
                bundle,
                limit,
                subject_id,
                layer,
                at,
            )
            slip = self.arc_audit.issue_arc_receipt(
                parsed,
                visibility,
                plan,
                cat_gen,
                bundle.arc_tel_gen,
                at,
                export_receipt_path,
            )
            plan_data = plan.serialize_arc_plan()
            return {
                "service": "archrelax",
                "evaluated_at": at,
                "outcome_code": plan_data["outcome_code"],
                "matched_articles": plan_data["matched_articles"],
                "quota_allocation": plan_data["quota_allocation"],
                "experiment_arm": plan_data["experiment_arm"],
                "breaker_tripped": plan_data["breaker_tripped"],
                "breaker_reason": plan_data["breaker_reason"],
                "grounded_answer": plan_data["grounded_answer"],
                "query_analysis": parsed.serialize_arc_query(),
                "visibility": visibility.serialize_arc_visibility(),
                "recall": recall_res.serialize_arc_recall(),
                "telemetry": bundle.serialize_arc_bundle(),
                "receipt": slip.serialize_arc_receipt(),
            }

    def upsert_arc_lexicon_rule(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.arc_lock:
            return self.arc_lexicon.upsert_arc_rule(payload, at)

    def list_arc_lexicon_rules(self) -> List[Dict[str, Any]]:
        with self.arc_lock:
            return [r.serialize_arc_rule() for r in self.arc_lexicon.list_arc_rules()]

    def stage_arc_catalog_batch(
        self,
        batch_id: str,
        rows: Sequence[Dict[str, Any]],
        at: str,
    ) -> Dict[str, Any]:
        with self.arc_lock:
            summary = self.arc_catalog.stage_arc_batch(batch_id, rows, at)
            return summary.serialize_arc_stage()

    def publish_arc_catalog_batch(
        self,
        batch_id: str,
        expected_generation: int,
        at: str,
    ) -> Dict[str, Any]:
        with self.arc_lock:
            edition = self.arc_catalog.publish_arc_batch(batch_id, expected_generation, at)
            return edition.serialize_arc_edition()

    def restore_arc_catalog_generation(
        self,
        target_generation: int,
        expected_generation: int,
        at: str,
    ) -> Dict[str, Any]:
        with self.arc_lock:
            edition = self.arc_catalog.restore_arc_generation(target_generation, expected_generation, at)
            return edition.serialize_arc_edition()

    def list_arc_catalog_items(self) -> List[Dict[str, Any]]:
        with self.arc_lock:
            return [it.serialize_arc_item() for it in self.arc_catalog.list_arc_items()]

    def set_arc_restriction(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.arc_lock:
            return self.arc_restriction.set_arc_restriction(payload, at)

    def upsert_arc_grant(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.arc_lock:
            return self.arc_restriction.upsert_arc_grant(payload, at)

    def ingest_arc_telemetry(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        with self.arc_lock:
            return self.arc_telemetry.ingest_arc_point(payload, at)

    def trip_arc_breaker(self, reason: str, at: str) -> Dict[str, Any]:
        with self.arc_lock:
            return self.arc_ranker.trip_arc_breaker(reason, at)

    def reset_arc_breaker(self, at: str) -> Dict[str, Any]:
        with self.arc_lock:
            return self.arc_ranker.reset_arc_breaker(at)

    def verify_arc_receipt(self, receipt_id: str) -> Dict[str, Any]:
        with self.arc_lock:
            chk = self.arc_audit.verify_arc_receipt(receipt_id)
            return chk.serialize_arc_check()

    def submit_arc_feedback(self, receipt_id: str, note: str, at: str) -> Dict[str, Any]:
        with self.arc_lock:
            return self.arc_audit.submit_arc_feedback(receipt_id, note, at)


CodeArticlePipelineConflictError = CodeArticleCatalogConflictError
CodeArticlePipelineStaleReceiptError = CodeArticleStaleReceiptError
