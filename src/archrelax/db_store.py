"""建筑规范条文零结果放宽检索 SQLite WAL 持久化存储层。"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Dict, Optional, Tuple

DEFAULT_ARC_DB_REL = Path("data/archrelax_ledger.sqlite3")
ARC_EDITION_SLOTS: Tuple[str, ...] = ("lexicon", "catalog", "restriction", "telemetry")


def resolve_arc_db_path(explicit_path: Optional[str] = None) -> Path:
    """按参数与环境变量 ARCHRELAX_DB_PATH 解析 SQLite 数据库文件路径。"""
    raw_path = explicit_path or os.environ.get("ARCHRELAX_DB_PATH", "").strip()
    if raw_path:
        return Path(raw_path).expanduser()
    return DEFAULT_ARC_DB_REL


def _build_arc_schema_statements() -> Tuple[str, ...]:
    """构造建筑规范条文零结果放宽检索所需的 10 张业务与版本台账表 DDL。"""
    return (
        """
        CREATE TABLE IF NOT EXISTS arc_edition_ledger (
            arc_domain_slot TEXT PRIMARY KEY,
            arc_generation INTEGER NOT NULL,
            arc_updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS arc_lexicon_rules (
            arc_rule_id TEXT PRIMARY KEY,
            arc_alias_src TEXT NOT NULL,
            arc_canon_dst TEXT NOT NULL,
            arc_rule_prio INTEGER NOT NULL,
            arc_equiv_grp TEXT NOT NULL,
            arc_eff_start TEXT NOT NULL,
            arc_eff_end TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS arc_active_articles (
            article_id TEXT PRIMARY KEY,
            article_title TEXT NOT NULL,
            code_discipline TEXT NOT NULL,
            article_code TEXT NOT NULL,
            article_tags_json TEXT NOT NULL,
            citation_weight REAL NOT NULL,
            arc_base_score REAL NOT NULL,
            article_exp_pos INTEGER NOT NULL,
            article_is_new INTEGER NOT NULL,
            arc_win_start TEXT NOT NULL,
            arc_win_end TEXT NOT NULL,
            article_meta_json TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS arc_staged_articles (
            arc_batch_id TEXT NOT NULL,
            article_id TEXT NOT NULL,
            arc_snapshot_json TEXT NOT NULL,
            arc_updated_at TEXT NOT NULL,
            PRIMARY KEY (arc_batch_id, article_id)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS arc_catalog_snapshots (
            arc_generation INTEGER PRIMARY KEY,
            arc_source_action TEXT NOT NULL,
            arc_updated_at TEXT NOT NULL,
            arc_snapshot_json TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS arc_restriction_rules (
            article_id TEXT NOT NULL,
            arc_block_reason TEXT NOT NULL,
            arc_win_start TEXT NOT NULL,
            arc_win_end TEXT NOT NULL,
            arc_is_blocked INTEGER NOT NULL,
            PRIMARY KEY (article_id, arc_win_start)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS arc_telemetry_feed (
            article_id TEXT NOT NULL,
            arc_obs_val REAL NOT NULL,
            arc_obs_unit TEXT NOT NULL,
            arc_schema_ver TEXT NOT NULL,
            arc_sampled_at TEXT NOT NULL,
            arc_arrived_at TEXT NOT NULL,
            arc_exp_arm TEXT NOT NULL,
            arc_arm_impr INTEGER NOT NULL,
            arc_arm_fail INTEGER NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS arc_issued_receipts (
            arc_receipt_id TEXT PRIMARY KEY,
            arc_issued_at TEXT NOT NULL,
            arc_query_text TEXT NOT NULL,
            arc_outcome_code TEXT NOT NULL,
            arc_editions_json TEXT NOT NULL,
            arc_edition_digest TEXT NOT NULL,
            arc_result_ids_json TEXT NOT NULL,
            arc_feedback_cnt INTEGER NOT NULL DEFAULT 0
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS arc_runtime_state (
            arc_state_key TEXT PRIMARY KEY,
            arc_state_json TEXT NOT NULL,
            arc_updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS arc_citation_reviews (
            arc_review_id TEXT PRIMARY KEY,
            arc_receipt_id TEXT NOT NULL,
            arc_user_id TEXT NOT NULL DEFAULT '',
            arc_submitted_at TEXT NOT NULL,
            arc_evaluated_at TEXT NOT NULL,
            arc_corrections_json TEXT NOT NULL,
            arc_report_json TEXT NOT NULL,
            arc_active_lex_gen INTEGER NOT NULL,
            arc_created_seq INTEGER NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_arc_tel_item ON arc_telemetry_feed (article_id, arc_sampled_at)",
        "CREATE INDEX IF NOT EXISTS idx_arc_rest_item ON arc_restriction_rules (article_id, arc_is_blocked)",
        "CREATE INDEX IF NOT EXISTS idx_arc_review_receipt ON arc_citation_reviews (arc_receipt_id, arc_created_seq)",
    )


class BuildingCodeLedger:
    """管理建筑规范条文零结果放宽检索的 SQLite WAL 连接、表结构初始化与状态统计。"""

    def __init__(self, db_path: Path) -> None:
        self.arc_db_path = Path(db_path)
        self.arc_db_path.parent.mkdir(parents=True, exist_ok=True)
        self._arc_conn: sqlite3.Connection = sqlite3.connect(
            str(self.arc_db_path),
            check_same_thread=False,
            timeout=15.0,
        )
        self._arc_conn.execute("PRAGMA journal_mode=WAL")
        self._arc_conn.execute("PRAGMA synchronous=NORMAL")
        self._arc_conn.execute("PRAGMA foreign_keys=ON")
        self._arc_conn.execute("PRAGMA busy_timeout=5000")
        self.initialize_arc_schema()

    @property
    def connection(self) -> sqlite3.Connection:
        return self._arc_conn

    def initialize_arc_schema(self, init_at: str = "2026-12-01T00:00:00Z") -> None:
        with self._arc_conn:
            for ddl_sql in _build_arc_schema_statements():
                self._arc_conn.execute(ddl_sql)
            for slot_name in ARC_EDITION_SLOTS:
                self._arc_conn.execute(
                    "INSERT OR IGNORE INTO arc_edition_ledger (arc_domain_slot, arc_generation, arc_updated_at) VALUES (?, ?, ?)",
                    (slot_name, 1, init_at),
                )

    def fetch_arc_counts(self) -> Dict[str, int]:
        """返回关键表当前记录数，用于健康检查与运维巡检。"""
        table_map = {
            "lexicon_rules": "arc_lexicon_rules",
            "articles": "arc_active_articles",
            "staged_rows": "arc_staged_articles",
            "snapshots": "arc_catalog_snapshots",
            "restrictions": "arc_restriction_rules",
            "telemetry_points": "arc_telemetry_feed",
            "receipts": "arc_issued_receipts",
            "citation_reviews": "arc_citation_reviews",
        }
        counts: Dict[str, int] = {}
        for label, tbl_name in table_map.items():
            row = self._arc_conn.execute(f"SELECT COUNT(1) FROM {tbl_name}").fetchone()
            counts[label] = int(row[0]) if row else 0
        return counts

    def read_arc_journal_mode(self) -> str:
        row = self._arc_conn.execute("PRAGMA journal_mode").fetchone()
        return str(row[0]).lower() if row else "unknown"

    def close(self) -> None:
        if self._arc_conn is not None:
            self._arc_conn.close()
