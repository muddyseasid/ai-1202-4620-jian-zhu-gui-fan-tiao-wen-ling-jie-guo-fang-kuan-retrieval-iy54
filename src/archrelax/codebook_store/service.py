import json
import sqlite3
from typing import Any, Dict, List, Sequence

from archrelax.codebook_store.contracts import CodeArticleCatalogItem, CodeArticleEditionRecord, CodeArticleStageSummary
from archrelax.codebook_store.standard_delta import (
    arc_deserialize_catalog,
    arc_serialize_catalog,
    arc_validate_stage_rows,
)


class CodeArticleCatalogConflictError(RuntimeError):
    pass


class CodeArticleCatalogService:
    def __init__(self, arc_conn: sqlite3.Connection) -> None:
        self._arc_conn = arc_conn

    def current_arc_cat_gen(self) -> int:
        arc_row = self._arc_conn.execute(
            "SELECT arc_generation FROM arc_edition_ledger WHERE arc_domain_slot = ?",
            ("catalog",),
        ).fetchone()
        return int(arc_row[0]) if arc_row else 1

    def list_arc_items(self) -> List[CodeArticleCatalogItem]:
        arc_rows = self._arc_conn.execute(
            "SELECT article_id, article_title, code_discipline, article_code, article_tags_json, citation_weight, "
            "arc_base_score, article_exp_pos, article_is_new, arc_win_start, arc_win_end, article_meta_json "
            "FROM arc_active_articles ORDER BY article_id ASC"
        ).fetchall()
        return [
            CodeArticleCatalogItem(
                article_id=r[0],
                article_title=r[1],
                code_discipline=r[2],
                article_code=r[3],
                arc_tags=tuple(json.loads(r[4])),
                citation_weight=float(r[5]),
                arc_base_score=float(r[6]),
                article_exp_pos=int(r[7]),
                article_is_new=bool(r[8]),
                arc_win_start=r[9],
                arc_win_end=r[10],
                arc_meta=json.loads(r[11]),
            )
            for r in arc_rows
        ]

    def stage_arc_batch(self, arc_batch_id: str, arc_rows: Sequence[Dict[str, Any]], arc_at: str) -> CodeArticleStageSummary:
        arc_bid = arc_batch_id.strip()
        if not arc_bid:
            raise ValueError("ARC_EMPTY_BATCH_ID")
        arc_ok, arc_bad = arc_validate_stage_rows(arc_rows)
        with self._arc_conn:
            self._arc_conn.execute("DELETE FROM arc_staged_articles WHERE arc_batch_id = ?", (arc_bid,))
            for norm_clause in arc_ok:
                self._arc_conn.execute(
                    "INSERT INTO arc_staged_articles (arc_batch_id, article_id, arc_snapshot_json, arc_updated_at) "
                    "VALUES (?, ?, ?, ?)",
                    (arc_bid, norm_clause.article_id, json.dumps(norm_clause.serialize_arc_item(), ensure_ascii=False), arc_at),
                )
        return CodeArticleStageSummary(arc_batch_id=arc_bid, arc_accepted_n=len(arc_ok), arc_rejected_rows=tuple(arc_bad))

    def _save_arc_snapshot(self, arc_gen: int, arc_act: str, arc_at: str) -> CodeArticleEditionRecord:
        arc_cur = self.list_arc_items()
        arc_blob = arc_serialize_catalog(arc_cur)
        self._arc_conn.execute(
            "INSERT OR REPLACE INTO arc_catalog_snapshots (arc_generation, arc_source_action, arc_updated_at, arc_snapshot_json) "
            "VALUES (?, ?, ?, ?)",
            (arc_gen, arc_act, arc_at, arc_blob),
        )
        return CodeArticleEditionRecord(arc_generation=arc_gen, arc_item_n=len(arc_cur), arc_source_action=arc_act, arc_pub_at=arc_at)

    def _upsert_arc_row(self, norm_clause: CodeArticleCatalogItem) -> None:
        self._arc_conn.execute(
            "INSERT INTO arc_active_articles "
            "(article_id, article_title, code_discipline, article_code, article_tags_json, citation_weight, "
            "arc_base_score, article_exp_pos, article_is_new, arc_win_start, arc_win_end, article_meta_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(article_id) DO UPDATE SET "
            "article_title=excluded.article_title, code_discipline=excluded.code_discipline, article_code=excluded.article_code, "
            "article_tags_json=excluded.article_tags_json, citation_weight=excluded.citation_weight, "
            "arc_base_score=excluded.arc_base_score, article_exp_pos=excluded.article_exp_pos, "
            "article_is_new=excluded.article_is_new, arc_win_start=excluded.arc_win_start, "
            "arc_win_end=excluded.arc_win_end, article_meta_json=excluded.article_meta_json",
            (
                norm_clause.article_id,
                norm_clause.article_title,
                norm_clause.code_discipline,
                norm_clause.article_code,
                json.dumps(list(norm_clause.arc_tags), ensure_ascii=False),
                norm_clause.citation_weight,
                norm_clause.arc_base_score,
                norm_clause.article_exp_pos,
                1 if norm_clause.article_is_new else 0,
                norm_clause.arc_win_start,
                norm_clause.arc_win_end,
                json.dumps(norm_clause.arc_meta, ensure_ascii=False),
            ),
        )

    def publish_arc_batch(self, arc_batch_id: str, arc_exp_gen: int, arc_at: str) -> CodeArticleEditionRecord:
        arc_live = self.current_arc_cat_gen()
        if int(arc_exp_gen) != arc_live:
            raise CodeArticleCatalogConflictError(f"ARC_STALE_GENERATION: expected={arc_exp_gen} live={arc_live}")
        arc_staged = self._arc_conn.execute(
            "SELECT arc_snapshot_json FROM arc_staged_articles WHERE arc_batch_id = ? ORDER BY article_id ASC",
            (arc_batch_id,),
        ).fetchall()
        if not arc_staged:
            raise ValueError(f"ARC_EMPTY_STAGE_BATCH: {arc_batch_id}")
        with self._arc_conn:
            arc_has = self._arc_conn.execute("SELECT 1 FROM arc_catalog_snapshots WHERE arc_generation = ?", (arc_live,)).fetchone()
            if arc_has is None:
                self._save_arc_snapshot(arc_live, "baseline", arc_at)
            for (arc_pstr,) in arc_staged:
                norm_clause = arc_deserialize_catalog("[" + arc_pstr + "]")[0]
                self._upsert_arc_row(norm_clause)
            self._arc_conn.execute("DELETE FROM arc_staged_articles WHERE arc_batch_id = ?", (arc_batch_id,))
            arc_next = arc_live + 1
            self._arc_conn.execute(
                "UPDATE arc_edition_ledger SET arc_generation = ?, arc_updated_at = ? WHERE arc_domain_slot = ?",
                (arc_next, arc_at, "catalog"),
            )
            return self._save_arc_snapshot(arc_next, f"publish:{arc_batch_id}", arc_at)

    def restore_arc_generation(self, arc_target_gen: int, arc_exp_gen: int, arc_at: str) -> CodeArticleEditionRecord:
        arc_live = self.current_arc_cat_gen()
        if int(arc_exp_gen) != arc_live:
            raise CodeArticleCatalogConflictError(f"ARC_STALE_GENERATION: expected={arc_exp_gen} live={arc_live}")
        arc_snap = self._arc_conn.execute(
            "SELECT arc_snapshot_json FROM arc_catalog_snapshots WHERE arc_generation = ?",
            (int(arc_target_gen),),
        ).fetchone()
        if arc_snap is None:
            raise ValueError(f"ARC_UNKNOWN_SNAPSHOT: {arc_target_gen}")
        norm_clauses = arc_deserialize_catalog(arc_snap[0])
        with self._arc_conn:
            self._arc_conn.execute("DELETE FROM arc_active_articles")
            for norm_clause in norm_clauses:
                self._upsert_arc_row(norm_clause)
            arc_next = arc_live + 1
            self._arc_conn.execute(
                "UPDATE arc_edition_ledger SET arc_generation = ?, arc_updated_at = ? WHERE arc_domain_slot = ?",
                (arc_next, arc_at, "catalog"),
            )
            return self._save_arc_snapshot(arc_next, f"restore:{arc_target_gen}", arc_at)
