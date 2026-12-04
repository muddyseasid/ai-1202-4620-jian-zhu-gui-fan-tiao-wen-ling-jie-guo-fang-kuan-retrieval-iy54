"""M8 纠偏词复核持久化服务：复核结果落 SQLite 台账并支持重启回读。

待审纠偏词随复核记录保存在 ``arc_citation_reviews`` 表中，属于复核台账而非现役词库；
本服务不调用词典写入、不推进任何四维世代号。
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List, Optional

from archrelax.citation_review.contracts import CodeArticleReviewNotFoundError
from archrelax.citation_review.review_diff import arc_authorize_reviewer


class CodeArticleCitationReviewService:
    """管理放宽回执纠偏复核记录的写入、最新结果读取与复核入口账号校验。"""

    def __init__(self, arc_conn: sqlite3.Connection) -> None:
        self._arc_conn = arc_conn

    def read_arc_grant(self, arc_user_id: Optional[str]) -> Optional[Dict[str, Any]]:
        if not arc_user_id:
            return None
        arc_row = self._arc_conn.execute(
            "SELECT arc_state_json FROM arc_runtime_state WHERE arc_state_key = ?",
            (f"arc_grant:{arc_user_id}",),
        ).fetchone()
        if arc_row is None:
            return None
        try:
            arc_doc = json.loads(arc_row[0])
        except (TypeError, ValueError):
            return None
        return arc_doc if isinstance(arc_doc, dict) else None

    def authorize_arc_reviewer(
        self,
        arc_user_id: Optional[str],
        arc_at: str,
    ) -> Dict[str, Any]:
        """复核入口统一权限闸：到期/撤销直接抛 403 语义异常。"""
        arc_grant = self.read_arc_grant(arc_user_id)
        return arc_authorize_reviewer(arc_grant, arc_user_id, arc_at)

    def save_arc_review(self, arc_report: Dict[str, Any]) -> Dict[str, Any]:
        arc_review_id = str(arc_report["review_id"])
        arc_receipt_id = str(arc_report["receipt_id"])
        arc_user_id = str(arc_report.get("user_id") or "")
        arc_submitted_at = str(arc_report.get("submitted_at", ""))
        arc_evaluated_at = str(arc_report.get("evaluated_at", arc_submitted_at))
        arc_corrections_json = json.dumps(arc_report.get("corrections", []), ensure_ascii=False)
        arc_report_json = json.dumps(arc_report, ensure_ascii=False)
        arc_lex_gen = int(arc_report.get("lexicon", {}).get("active_generation_after", 1))
        arc_seq_row = self._arc_conn.execute(
            "SELECT COALESCE(MAX(arc_created_seq), 0) + 1 FROM arc_citation_reviews WHERE arc_receipt_id = ?",
            (arc_receipt_id,),
        ).fetchone()
        arc_seq = int(arc_seq_row[0]) if arc_seq_row else 1
        with self._arc_conn:
            self._arc_conn.execute(
                "INSERT OR REPLACE INTO arc_citation_reviews "
                "(arc_review_id, arc_receipt_id, arc_user_id, arc_submitted_at, arc_evaluated_at, "
                "arc_corrections_json, arc_report_json, arc_active_lex_gen, arc_created_seq) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    arc_review_id,
                    arc_receipt_id,
                    arc_user_id,
                    arc_submitted_at,
                    arc_evaluated_at,
                    arc_corrections_json,
                    arc_report_json,
                    arc_lex_gen,
                    arc_seq,
                ),
            )
        return arc_report

    def load_arc_review(self, arc_review_id: str) -> Optional[Dict[str, Any]]:
        arc_row = self._arc_conn.execute(
            "SELECT arc_report_json FROM arc_citation_reviews WHERE arc_review_id = ?",
            (arc_review_id,),
        ).fetchone()
        if arc_row is None:
            return None
        return json.loads(arc_row[0])

    def load_latest_arc_review(self, arc_receipt_id: str) -> Optional[Dict[str, Any]]:
        arc_row = self._arc_conn.execute(
            "SELECT arc_report_json FROM arc_citation_reviews WHERE arc_receipt_id = ? "
            "ORDER BY arc_created_seq DESC, rowid DESC LIMIT 1",
            (arc_receipt_id,),
        ).fetchone()
        if arc_row is None:
            return None
        return json.loads(arc_row[0])

    def list_arc_reviews(self, arc_receipt_id: str) -> List[Dict[str, Any]]:
        arc_rows = self._arc_conn.execute(
            "SELECT arc_report_json FROM arc_citation_reviews WHERE arc_receipt_id = ? "
            "ORDER BY arc_created_seq ASC, rowid ASC",
            (arc_receipt_id,),
        ).fetchall()
        return [json.loads(r[0]) for r in arc_rows]

    def require_latest_arc_review(self, arc_receipt_id: str) -> Dict[str, Any]:
        arc_report = self.load_latest_arc_review(arc_receipt_id)
        if arc_report is None:
            raise CodeArticleReviewNotFoundError(arc_receipt_id, arc_kind="review")
        return arc_report

    def peek_latest_summary(self, arc_receipt_id: str) -> Optional[Dict[str, Any]]:
        """供原回执核验入口内嵌的轻量复核摘要（不含完整依据全文）。"""
        arc_report = self.load_latest_arc_review(arc_receipt_id)
        if arc_report is None:
            return None
        return {
            "review_id": arc_report.get("review_id"),
            "receipt_id": arc_report.get("receipt_id"),
            "evaluated_at": arc_report.get("evaluated_at"),
            "status": arc_report.get("status"),
            "diverged": arc_report.get("diverged"),
            "summary": arc_report.get("summary"),
            "carry_forward_ids": arc_report.get("carry_forward_ids", []),
            "withdrawn_ids": arc_report.get("withdrawn_ids", []),
            "recovered_ids": arc_report.get("recovered_ids", []),
            "review_endpoint": f"/api/v1/receipts/{arc_receipt_id}/review",
        }
