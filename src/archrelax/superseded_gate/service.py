import json
import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from archrelax.codebook_store.contracts import CodeArticleCatalogItem
from archrelax.superseded_gate.contracts import (
    CodeArticleAccessGrant,
    CodeArticleRestrictionRule,
    CodeArticleVisibilitySnapshot,
)
from archrelax.superseded_gate.abolish_guard import arc_evaluate_visibility


class CodeArticleRestrictionService:
    def __init__(self, arc_conn: sqlite3.Connection) -> None:
        self._arc_conn = arc_conn

    def current_arc_rest_gen(self) -> int:
        arc_row = self._arc_conn.execute(
            "SELECT arc_generation FROM arc_edition_ledger WHERE arc_domain_slot = ?",
            ("restriction",),
        ).fetchone()
        return int(arc_row[0]) if arc_row else 1

    def list_arc_restrictions(self) -> List[CodeArticleRestrictionRule]:
        arc_rows = self._arc_conn.execute(
            "SELECT article_id, arc_block_reason, arc_win_start, arc_win_end, arc_is_blocked "
            "FROM arc_restriction_rules ORDER BY article_id ASC, arc_win_start ASC"
        ).fetchall()
        return [
            CodeArticleRestrictionRule(
                article_id=r[0],
                arc_block_reason=r[1],
                arc_win_start=r[2],
                arc_win_end=r[3],
                arc_is_blocked=bool(r[4]),
            )
            for r in arc_rows
        ]

    def set_arc_restriction(self, arc_payload: Dict[str, Any], arc_at: str) -> Dict[str, Any]:
        arc_tid = str(arc_payload.get("article_id", arc_payload.get("item_id", ""))).strip()
        arc_rc = str(arc_payload.get("reason", arc_payload.get("reason_code", "ARC_MANUAL_HOLD"))).strip()
        arc_ws = str(arc_payload.get("win_start", "2026-01-01T00:00:00Z")).strip()
        arc_we = str(arc_payload.get("win_end", "2027-01-01T00:00:00Z")).strip()
        arc_sp = bool(arc_payload.get("suspended", True))
        if not arc_tid or arc_we <= arc_ws:
            raise ValueError("ARC_INVALID_RESTRICTION")
        with self._arc_conn:
            self._arc_conn.execute(
                "INSERT INTO arc_restriction_rules (article_id, arc_block_reason, arc_win_start, arc_win_end, arc_is_blocked) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(article_id, arc_win_start) DO UPDATE SET "
                "arc_block_reason=excluded.arc_block_reason, arc_win_end=excluded.arc_win_end, arc_is_blocked=excluded.arc_is_blocked",
                (arc_tid, arc_rc, arc_ws, arc_we, 1 if arc_sp else 0),
            )
            self._arc_conn.execute(
                "UPDATE arc_edition_ledger SET arc_generation = arc_generation + 1, arc_updated_at = ? WHERE arc_domain_slot = ?",
                (arc_at, "restriction"),
            )
        return {"article_id": arc_tid, "suspended": arc_sp, "restriction_generation": self.current_arc_rest_gen()}

    def upsert_arc_grant(self, arc_payload: Dict[str, Any], arc_at: str) -> Dict[str, Any]:
        arc_uid = str(arc_payload.get("user_id", "")).strip()
        arc_ten = str(arc_payload.get("tenant", "")).strip()
        arc_rol = str(arc_payload.get("role", "")).strip()
        arc_ws = str(arc_payload.get("win_start", "2026-01-01T00:00:00Z")).strip()
        arc_we = str(arc_payload.get("win_end", "2027-01-01T00:00:00Z")).strip()
        arc_rev = bool(arc_payload.get("revoked", False))
        if not arc_uid or arc_we <= arc_ws:
            raise ValueError("ARC_INVALID_GRANT")
        arc_k = f"arc_grant:{arc_uid}"
        arc_doc = json.dumps(
            {"user_id": arc_uid, "tenant": arc_ten, "role": arc_rol, "win_start": arc_ws, "win_end": arc_we, "revoked": arc_rev},
            ensure_ascii=False,
        )
        with self._arc_conn:
            self._arc_conn.execute(
                "INSERT INTO arc_runtime_state (arc_state_key, arc_state_json, arc_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(arc_state_key) DO UPDATE SET arc_state_json=excluded.arc_state_json, arc_updated_at=excluded.arc_updated_at",
                (arc_k, arc_doc, arc_at),
            )
            self._arc_conn.execute(
                "UPDATE arc_edition_ledger SET arc_generation = arc_generation + 1, arc_updated_at = ? WHERE arc_domain_slot = ?",
                (arc_at, "restriction"),
            )
        return {"user_id": arc_uid, "revoked": arc_rev, "restriction_generation": self.current_arc_rest_gen()}

    def get_arc_grant(self, arc_uid: Optional[str]) -> Optional[CodeArticleAccessGrant]:
        if not arc_uid:
            return None
        arc_row = self._arc_conn.execute(
            "SELECT arc_state_json FROM arc_runtime_state WHERE arc_state_key = ?",
            (f"arc_grant:{arc_uid}",),
        ).fetchone()
        if arc_row is None:
            return None
        arc_d = json.loads(arc_row[0])
        return CodeArticleAccessGrant(
            arc_user_id=str(arc_d["user_id"]),
            arc_tenant=str(arc_d["tenant"]),
            arc_role=str(arc_d["role"]),
            arc_win_start=str(arc_d["win_start"]),
            arc_win_end=str(arc_d["win_end"]),
            arc_revoked=bool(arc_d["revoked"]),
        )

    def evaluate_arc_items(
        self,
        norm_clauses: Sequence[CodeArticleCatalogItem],
        arc_at: str,
        arc_uid: Optional[str] = None,
    ) -> CodeArticleVisibilitySnapshot:
        arc_gr = self.get_arc_grant(arc_uid)
        arc_vids, arc_blk, arc_am, arc_mr = arc_evaluate_visibility(
            norm_clauses, self.list_arc_restrictions(), arc_at, arc_grant=arc_gr
        )
        return CodeArticleVisibilitySnapshot(
            arc_rest_gen=self.current_arc_rest_gen(),
            arc_visible_ids=tuple(arc_vids),
            arc_blocked=tuple(arc_blk),
            arc_all_masked=arc_am,
            arc_mask_reason=arc_mr,
        )
