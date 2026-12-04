"""建筑规范条文零结果放宽检索主业务编排管道：串联 7 个独立子包并维护四维版本同步。"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from archrelax.db_store import BuildingCodeLedger
from archrelax.clause_rewriter.service import CodeArticleLexiconService
from archrelax.clause_rewriter.contracts import CodeArticleTermRule
from archrelax.codebook_store.service import CodeArticleCatalogConflictError, CodeArticleCatalogService
from archrelax.superseded_gate.service import CodeArticleRestrictionService
from archrelax.relaxed_retriever.service import CodeArticleRecallService
from archrelax.citation_metrics.service import CodeArticleTelemetryService
from archrelax.relaxation_ranker.service import CodeArticleRankerService
from archrelax.search_trace.service import CodeArticleAuditService, CodeArticleStaleReceiptError
from archrelax.citation_review.service import CodeArticleCitationReviewService
from archrelax.citation_review.contracts import (
    CodeArticleReviewAccessError,
    CodeArticleReviewNotFoundError,
)
from archrelax.citation_review.review_diff import (
    arc_build_review_id,
    arc_build_review_report,
    arc_corrections_digest,
    arc_extract_correction_payload,
    arc_normalize_corrections,
)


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
        self.arc_review = CodeArticleCitationReviewService(conn)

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

    def _run_arc_search_parts(
        self,
        query_text: str,
        at: str = "2026-12-02T10:00:00Z",
        zone: str = "",
        limit: int = 5,
        user_id: Optional[str] = None,
        subject_id: str = "",
        layer: str = "",
        history: Optional[Sequence[str]] = None,
        extra_rules: Optional[Sequence[CodeArticleTermRule]] = None,
        extra_terms: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """执行词典解析、禁售过滤、双路召回、双时点遥测与重排，返回各阶段对象。

        ``extra_rules`` / ``extra_terms`` 仅用于纠偏词复核的一次性试查，
        不写入现役词典、不推进世代；常规在线检索不传这两个参数。
        """
        parsed = self.arc_lexicon.parse_arc_request(
            query_text,
            at,
            history,
            arc_extra_rules=extra_rules,
            arc_extra_terms=extra_terms,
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
        return {
            "parsed": parsed,
            "items": items,
            "cat_gen": cat_gen,
            "visibility": visibility,
            "recall": recall_res,
            "bundle": bundle,
            "plan": plan,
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
            parts = self._run_arc_search_parts(
                query_text=query_text,
                at=at,
                zone=zone,
                limit=limit,
                user_id=user_id,
                subject_id=subject_id,
                layer=layer,
                history=history,
            )
            parsed = parts["parsed"]
            visibility = parts["visibility"]
            plan = parts["plan"]
            slip = self.arc_audit.issue_arc_receipt(
                parsed,
                visibility,
                plan,
                parts["cat_gen"],
                parts["bundle"].arc_tel_gen,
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
                "recall": parts["recall"].serialize_arc_recall(),
                "telemetry": parts["bundle"].serialize_arc_bundle(),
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

    # ------------------------------------------------------------------
    # M8 放宽回执纠偏词复核：待审词仅参与本次试查，原引用逐条沿用/撤下判定
    # ------------------------------------------------------------------

    @staticmethod
    def _arc_pick_actor_id(payload: Dict[str, Any]) -> Optional[str]:
        for arc_key in ("user_id", "uid", "account", "operator", "reviewer_id", "reviewer", "actor"):
            arc_val = payload.get(arc_key)
            if arc_val is not None and str(arc_val).strip():
                return str(arc_val).strip()
        return None

    @staticmethod
    def _arc_pick_at(payload: Dict[str, Any], default: str = "2026-12-02T10:00:00Z") -> str:
        for arc_key in ("at", "evaluated_at", "review_at", "submitted_at"):
            arc_val = payload.get(arc_key)
            if arc_val is not None and str(arc_val).strip():
                return str(arc_val).strip()
        return default

    def submit_arc_citation_review(
        self,
        receipt_id: str,
        payload: Dict[str, Any],
        at: Optional[str] = None,
    ) -> Dict[str, Any]:
        """从放宽回执提交待审纠偏词并执行一次性试查，返回原引用复核报告。

        账号权限到期/撤销在入口即拒绝（403 语义异常）；待审词只进内存试查链路与
        复核台账，不写现役词库、不推进任何世代、不签发新回执。
        """
        with self.arc_lock:
            arc_at = str(at or self._arc_pick_at(payload))
            arc_user_id = self._arc_pick_actor_id(payload)
            arc_access = self.arc_review.authorize_arc_reviewer(arc_user_id, arc_at)

            slip = self.arc_audit.load_arc_receipt(receipt_id)
            if slip is None:
                raise CodeArticleReviewNotFoundError(receipt_id, arc_kind="receipt")

            arc_raw_items = arc_extract_correction_payload(payload)
            arc_corrections, arc_pending_rules, arc_pending_terms = arc_normalize_corrections(
                arc_raw_items, arc_at
            )
            if not arc_corrections:
                raise ValueError("ARC_EMPTY_CORRECTIONS")

            arc_zone = str(
                payload.get("zone", payload.get("code_discipline", payload.get("discipline", ""))) or ""
            ).strip()
            try:
                arc_limit = int(payload.get("limit", payload.get("top_k", payload.get("topn", 5))))
            except (TypeError, ValueError):
                arc_limit = 5
            arc_limit = max(1, min(20, arc_limit))
            arc_subject = str(payload.get("subject_id", "") or "")
            arc_layer = str(payload.get("layer", "") or "")

            arc_lex_gen_before = self.arc_lexicon.current_arc_lex_gen()
            arc_active_rule_count = len(self.arc_lexicon.list_arc_rules())

            parts = self._run_arc_search_parts(
                query_text=slip.arc_query_text,
                at=arc_at,
                zone=arc_zone,
                limit=arc_limit,
                user_id=arc_user_id,
                subject_id=arc_subject,
                layer=arc_layer,
                extra_rules=arc_pending_rules,
                extra_terms=arc_pending_terms,
            )

            arc_lex_gen_after = self.arc_lexicon.current_arc_lex_gen()
            arc_live_editions = self.arc_audit.read_arc_editions()
            arc_report_id = arc_build_review_id(
                receipt_id, arc_at, arc_corrections_digest(arc_corrections)
            )
            report = arc_build_review_report(
                arc_report_id=arc_report_id,
                arc_receipt=slip,
                arc_user_id=arc_user_id,
                arc_submitted_at=arc_at,
                arc_evaluated_at=arc_at,
                arc_corrections=arc_corrections,
                arc_pending_rules=arc_pending_rules,
                arc_pending_terms=arc_pending_terms,
                arc_parsed_trial=parts["parsed"],
                arc_trial_plan=parts["plan"],
                arc_trial_recall=parts["recall"],
                arc_visibility=parts["visibility"],
                arc_items=parts["items"],
                arc_restriction_rules=self.arc_restriction.list_arc_restrictions(),
                arc_signal_bundle=parts["bundle"],
                arc_live_editions=arc_live_editions,
                arc_lex_gen_before=arc_lex_gen_before,
                arc_lex_gen_after=arc_lex_gen_after,
                arc_active_rule_count=arc_active_rule_count,
                arc_zone=arc_zone,
                arc_limit=arc_limit,
                arc_access=arc_access,
            )
            self.arc_review.save_arc_review(report)
            return report

    def get_arc_citation_review(
        self,
        receipt_id: str,
        user_id: Optional[str] = None,
        at: str = "2026-12-02T10:00:00Z",
        review_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """读取已持久化的复核结果；账号权限到期/撤销时拒绝读取。"""
        with self.arc_lock:
            self.arc_review.authorize_arc_reviewer(user_id, at)
            if review_id:
                report = self.arc_review.load_arc_review(str(review_id))
                if report is None:
                    raise CodeArticleReviewNotFoundError(str(review_id), arc_kind="review")
                return report
            return self.arc_review.require_latest_arc_review(receipt_id)

    def list_arc_citation_reviews(
        self,
        receipt_id: str,
        user_id: Optional[str] = None,
        at: str = "2026-12-02T10:00:00Z",
    ) -> Dict[str, Any]:
        """列出某回执的全部历史复核记录（同样受账号权限闸约束）。"""
        with self.arc_lock:
            self.arc_review.authorize_arc_reviewer(user_id, at)
            reports = self.arc_review.list_arc_reviews(receipt_id)
            if not reports:
                raise CodeArticleReviewNotFoundError(receipt_id, arc_kind="review")
            return {
                "receipt_id": receipt_id,
                "review_count": len(reports),
                "reviews": reports,
            }

    def peek_arc_latest_review_summary(self, receipt_id: str) -> Optional[Dict[str, Any]]:
        """供原回执核验入口内嵌最新复核摘要（不触发账号闸，完整依据走 /review 入口）。"""
        with self.arc_lock:
            return self.arc_review.peek_latest_summary(receipt_id)

    # 语义别名，便于不同调用方按“复核/重查”词汇直接编排。
    def review_arc_receipt(
        self,
        receipt_id: str,
        payload: Dict[str, Any],
        at: Optional[str] = None,
    ) -> Dict[str, Any]:
        """``submit_arc_citation_review`` 的语义别名。"""
        return self.submit_arc_citation_review(receipt_id, payload, at=at)

    def recheck_arc_receipt(
        self,
        receipt_id: str,
        payload: Dict[str, Any],
        at: Optional[str] = None,
    ) -> Dict[str, Any]:
        """``submit_arc_citation_review`` 的语义别名（带纠偏词的一次性试查重查）。"""
        return self.submit_arc_citation_review(receipt_id, payload, at=at)

    def read_arc_citation_review(
        self,
        receipt_id: str,
        user_id: Optional[str] = None,
        at: str = "2026-12-02T10:00:00Z",
        review_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """``get_arc_citation_review`` 的语义别名。"""
        return self.get_arc_citation_review(receipt_id, user_id=user_id, at=at, review_id=review_id)


CodeArticlePipelineConflictError = CodeArticleCatalogConflictError
CodeArticlePipelineStaleReceiptError = CodeArticleStaleReceiptError
CodeArticlePipelineReviewAccessError = CodeArticleReviewAccessError
CodeArticlePipelineReviewNotFoundError = CodeArticleReviewNotFoundError
