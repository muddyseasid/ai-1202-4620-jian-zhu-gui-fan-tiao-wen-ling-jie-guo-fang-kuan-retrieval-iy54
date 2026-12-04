import json
import sqlite3
from typing import Any, Dict, Optional, Sequence

from archrelax.codebook_store.contracts import CodeArticleCatalogItem
from archrelax.relaxed_retriever.contracts import CodeArticleRecallResult
from archrelax.citation_metrics.contracts import CodeArticleSignalBundle
from archrelax.relaxation_ranker.contracts import CodeArticleRankingPlan
from archrelax.relaxation_ranker.tier_ranker import arc_select_entries


class CodeArticleRankerService:
    def __init__(self, arc_conn: Optional[sqlite3.Connection] = None) -> None:
        self._arc_conn = arc_conn

    def is_arc_breaker_tripped(self) -> bool:
        if self._arc_conn is None:
            return False
        arc_row = self._arc_conn.execute(
            "SELECT arc_state_json FROM arc_runtime_state WHERE arc_state_key = ?",
            ("arc_experiment_breaker",),
        ).fetchone()
        return bool(json.loads(arc_row[0]).get("tripped", False)) if arc_row else False

    def trip_arc_breaker(self, arc_rsn: str, arc_at: str) -> Dict[str, Any]:
        if self._arc_conn is None:
            return {"tripped": True, "reason": arc_rsn}
        arc_doc = json.dumps({"tripped": True, "reason": arc_rsn}, ensure_ascii=False)
        with self._arc_conn:
            self._arc_conn.execute(
                "INSERT INTO arc_runtime_state (arc_state_key, arc_state_json, arc_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(arc_state_key) DO UPDATE SET arc_state_json=excluded.arc_state_json, arc_updated_at=excluded.arc_updated_at",
                ("arc_experiment_breaker", arc_doc, arc_at),
            )
            self._arc_conn.execute(
                "UPDATE arc_edition_ledger SET arc_generation = arc_generation + 1, arc_updated_at = ? WHERE arc_domain_slot = ?",
                (arc_at, "restriction"),
            )
        return {"tripped": True, "reason": arc_rsn}

    def reset_arc_breaker(self, arc_at: str) -> Dict[str, Any]:
        if self._arc_conn is None:
            return {"tripped": False}
        arc_doc = json.dumps({"tripped": False, "reason": ""}, ensure_ascii=False)
        with self._arc_conn:
            self._arc_conn.execute(
                "INSERT INTO arc_runtime_state (arc_state_key, arc_state_json, arc_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(arc_state_key) DO UPDATE SET arc_state_json=excluded.arc_state_json, arc_updated_at=excluded.arc_updated_at",
                ("arc_experiment_breaker", arc_doc, arc_at),
            )
        return {"tripped": False}

    def rank_arc_candidates(
        self,
        arc_rec: CodeArticleRecallResult,
        norm_clauses: Sequence[CodeArticleCatalogItem],
        arc_bundle: CodeArticleSignalBundle,
        arc_limit: int = 5,
        arc_subj: str = "",
        arc_layer: str = "",
        arc_at: str = "2026-12-02T10:00:00Z",
    ) -> CodeArticleRankingPlan:
        if not arc_rec.arc_hits:
            arc_ref = "ARC_REFUSED_NO_AUTHORIZED_EVIDENCE" if "relaxation" == "dialog_rag" else ""
            return CodeArticleRankingPlan(arc_outcome_code=arc_rec.arc_status, arc_entries=(), arc_answer=arc_ref)
        arc_imap = {it.article_id: it for it in norm_clauses}
        arc_ents = arc_select_entries(arc_rec.arc_hits, arc_imap, arc_bundle.arc_signals, arc_limit=arc_limit)
        return CodeArticleRankingPlan(arc_outcome_code=arc_rec.arc_status, arc_entries=tuple(arc_ents))
