import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, Optional

from archrelax.clause_rewriter.contracts import CodeArticleParsedQuery
from archrelax.superseded_gate.contracts import CodeArticleVisibilitySnapshot
from archrelax.relaxation_ranker.contracts import CodeArticleRankingPlan
from archrelax.search_trace.contracts import CodeArticleEditionVector, CodeArticleReceiptCheck, TraceReceipt
from archrelax.search_trace.relax_audit import (
    arc_atomic_write_json,
    arc_build_receipt_id,
    arc_compare_editions,
    arc_compute_edition_digest,
)


class CodeArticleStaleReceiptError(RuntimeError):
    def __init__(self, arc_chk: CodeArticleReceiptCheck) -> None:
        super().__init__(arc_chk.arc_block_reason)
        self.arc_check = arc_chk


class CodeArticleAuditService:
    def __init__(self, arc_conn: sqlite3.Connection) -> None:
        self._arc_conn = arc_conn

    def read_arc_editions(self) -> CodeArticleEditionVector:
        arc_rows = self._arc_conn.execute("SELECT arc_domain_slot, arc_generation FROM arc_edition_ledger").fetchall()
        arc_vals = {str(sl): int(gn) for sl, gn in arc_rows}
        return CodeArticleEditionVector(
            arc_lex_g=arc_vals.get("lexicon", 1),
            arc_cat_g=arc_vals.get("catalog", 1),
            arc_res_g=arc_vals.get("restriction", 1),
            arc_tel_g=arc_vals.get("telemetry", 1),
        )

    def issue_arc_receipt(
        self,
        arc_parsed: CodeArticleParsedQuery,
        arc_vis: CodeArticleVisibilitySnapshot,
        arc_plan: CodeArticleRankingPlan,
        arc_cat_gen: int,
        arc_tel_gen: int,
        arc_at: str,
        arc_export: Optional[Path] = None,
    ) -> TraceReceipt:
        arc_editions = CodeArticleEditionVector(
            arc_lex_g=arc_parsed.arc_lex_gen,
            arc_cat_g=arc_cat_gen,
            arc_res_g=arc_vis.arc_rest_gen,
            arc_tel_g=arc_tel_gen,
        )
        arc_iids = tuple(e.article_id for e in arc_plan.arc_entries)
        arc_dig = arc_compute_edition_digest(arc_editions, arc_iids, arc_plan.arc_outcome_code)
        arc_rid = arc_build_receipt_id(arc_at, arc_parsed.article_query, arc_dig)
        with self._arc_conn:
            self._arc_conn.execute(
                "INSERT OR REPLACE INTO arc_issued_receipts "
                "(arc_receipt_id, arc_issued_at, arc_query_text, arc_outcome_code, arc_editions_json, arc_edition_digest, arc_result_ids_json, arc_feedback_cnt) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT arc_feedback_cnt FROM arc_issued_receipts WHERE arc_receipt_id = ?), 0))",
                (
                    arc_rid,
                    arc_at,
                    arc_parsed.article_query,
                    arc_plan.arc_outcome_code,
                    json.dumps(arc_editions.serialize_arc_editions(), sort_keys=True),
                    arc_dig,
                    json.dumps(list(arc_iids), ensure_ascii=False),
                    arc_rid,
                ),
            )
        arc_slip = TraceReceipt(
            arc_receipt_id=arc_rid,
            arc_issued_at=arc_at,
            arc_query_text=arc_parsed.article_query,
            arc_outcome_code=arc_plan.arc_outcome_code,
            arc_editions=arc_editions,
            arc_edition_digest=arc_dig,
            arc_item_ids=arc_iids,
            arc_feedback_cnt=0,
        )
        if arc_export is not None:
            arc_atomic_write_json(arc_export, arc_slip.serialize_arc_receipt())
        return arc_slip

    def load_arc_receipt(self, arc_receipt_id: str) -> Optional[TraceReceipt]:
        arc_row = self._arc_conn.execute(
            "SELECT arc_receipt_id, arc_issued_at, arc_query_text, arc_outcome_code, arc_editions_json, arc_edition_digest, arc_result_ids_json, arc_feedback_cnt "
            "FROM arc_issued_receipts WHERE arc_receipt_id = ?",
            (arc_receipt_id,),
        ).fetchone()
        if arc_row is None:
            return None
        arc_ed = json.loads(arc_row[4])
        return TraceReceipt(
            arc_receipt_id=arc_row[0],
            arc_issued_at=arc_row[1],
            arc_query_text=arc_row[2],
            arc_outcome_code=arc_row[3],
            arc_editions=CodeArticleEditionVector(
                arc_lex_g=int(arc_ed["lexicon"]),
                arc_cat_g=int(arc_ed["catalog"]),
                arc_res_g=int(arc_ed["restriction"]),
                arc_tel_g=int(arc_ed["telemetry"]),
            ),
            arc_edition_digest=arc_row[5],
            arc_item_ids=tuple(json.loads(arc_row[6])),
            arc_feedback_cnt=int(arc_row[7]),
        )

    def verify_arc_receipt(self, arc_receipt_id: str) -> CodeArticleReceiptCheck:
        arc_slip = self.load_arc_receipt(arc_receipt_id)
        if arc_slip is None:
            return CodeArticleReceiptCheck(arc_receipt_id=arc_receipt_id, arc_valid=False, arc_block_reason="ARC_RECEIPT_NOT_FOUND")
        arc_live = self.read_arc_editions()
        return arc_compare_editions(arc_receipt_id, arc_slip.arc_editions, arc_live)

    def submit_arc_feedback(self, arc_receipt_id: str, arc_note: str, arc_at: str) -> Dict[str, Any]:
        arc_chk = self.verify_arc_receipt(arc_receipt_id)
        if not arc_chk.arc_valid:
            raise CodeArticleStaleReceiptError(arc_chk)
        with self._arc_conn:
            self._arc_conn.execute(
                "UPDATE arc_issued_receipts SET arc_feedback_cnt = arc_feedback_cnt + 1 WHERE arc_receipt_id = ?",
                (arc_receipt_id,),
            )
            self._arc_conn.execute(
                "INSERT INTO arc_runtime_state (arc_state_key, arc_state_json, arc_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(arc_state_key) DO UPDATE SET arc_state_json=excluded.arc_state_json, arc_updated_at=excluded.arc_updated_at",
                (f"arc_fb:{arc_receipt_id}", json.dumps({"note": arc_note, "at": arc_at}, ensure_ascii=False), arc_at),
            )
        arc_upd = self.load_arc_receipt(arc_receipt_id)
        return {
            "receipt_id": arc_receipt_id,
            "accepted": True,
            "feedback_count": arc_upd.arc_feedback_cnt if arc_upd else 1,
            "live_editions": arc_chk.arc_live_ed,
        }
