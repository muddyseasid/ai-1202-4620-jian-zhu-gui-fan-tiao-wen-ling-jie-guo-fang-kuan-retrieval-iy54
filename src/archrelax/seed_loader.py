"""建筑规范条文零结果放宽检索基线样例数据与脏场景数据装载器。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_ARC_SEED_REL = Path("sample_data/baseline_seed.json")
DEFAULT_ARC_DIRTY_REL = Path("sample_data/dirty_scenario.json")


def locate_arc_asset(rel_path: Path) -> Path:
    """从当前工作目录或包上级目录定位样例 JSON 文件。"""
    if rel_path.is_file():
        return rel_path
    pkg_root = Path(__file__).resolve().parents[2]
    candidate = pkg_root / rel_path
    if candidate.is_file():
        return candidate
    raise FileNotFoundError(f"ARC_ASSET_NOT_FOUND:{rel_path}")


def load_arc_dirty_bundle(path: Optional[Path] = None) -> Dict[str, Any]:
    """读取脏数据演练包（含脏查询、零结果查询与含坏行的暂存批次）。"""
    target = Path(path) if path is not None else locate_arc_asset(DEFAULT_ARC_DIRTY_REL)
    return json.loads(target.read_text(encoding="utf-8"))


def _seed_arc_is_populated(conn: sqlite3.Connection) -> bool:
    row = conn.execute("SELECT COUNT(1) FROM arc_active_articles").fetchone()
    return bool(row and int(row[0]) > 0)


def load_arc_baseline_seed(
    conn: sqlite3.Connection,
    seed_path: Optional[Path] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """幂等装载建筑规范条文零结果放宽检索基线词典、主目录、限制项、授权与遥测读数。"""
    if _seed_arc_is_populated(conn) and not force:
        cat_cnt = int(conn.execute("SELECT COUNT(1) FROM arc_active_articles").fetchone()[0])
        return {"seeded": False, "reason": "already_populated", "articles_count": cat_cnt}

    target = Path(seed_path) if seed_path is not None else locate_arc_asset(DEFAULT_ARC_SEED_REL)
    payload = json.loads(target.read_text(encoding="utf-8"))
    init_at = str(payload.get("seeded_at", "2026-12-01T00:00:00Z"))

    with conn:
        if force:
            for tbl in (
                "arc_lexicon_rules",
                "arc_active_articles",
                "arc_staged_articles",
                "arc_catalog_snapshots",
                "arc_restriction_rules",
                "arc_telemetry_feed",
                "arc_issued_receipts",
                "arc_runtime_state",
                "arc_citation_reviews",
            ):
                conn.execute(f"DELETE FROM {tbl}")
            for slot in ("lexicon", "catalog", "restriction", "telemetry"):
                conn.execute(
                    "INSERT OR REPLACE INTO arc_edition_ledger (arc_domain_slot, arc_generation, arc_updated_at) VALUES (?, ?, ?)",
                    (slot, 1, init_at),
                )

        for rule in payload.get("lexicon", []):
            conn.execute(
                "INSERT OR REPLACE INTO arc_lexicon_rules "
                "(arc_rule_id, arc_alias_src, arc_canon_dst, arc_rule_prio, arc_equiv_grp, arc_eff_start, arc_eff_end) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    str(rule["rule_id"]),
                    str(rule["source"]),
                    str(rule["canonical"]),
                    int(rule.get("priority", 10)),
                    str(rule.get("equiv_group", "")),
                    str(rule.get("eff_start", "2026-01-01T00:00:00Z")),
                    str(rule.get("eff_end", "2027-01-01T00:00:00Z")),
                ),
            )

        snapshot_items = []
        for row in payload.get("items", []):
            extra = dict(row.get("extra_meta", {}))
            tags = list(row.get("tags", []))
            conn.execute(
                "INSERT OR REPLACE INTO arc_active_articles "
                "(article_id, article_title, code_discipline, article_code, article_tags_json, citation_weight, "
                "arc_base_score, article_exp_pos, article_is_new, arc_win_start, arc_win_end, article_meta_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    str(row["item_id"]),
                    str(row["title"]),
                    str(row["zone"]),
                    str(row["code"]),
                    json.dumps(tags, ensure_ascii=False),
                    float(row["base_metric"]),
                    float(row["base_score"]),
                    int(row.get("exposure_pos", 1)),
                    1 if row.get("is_new", False) else 0,
                    str(row.get("window_start", "2026-01-01T00:00:00Z")),
                    str(row.get("window_end", "2027-06-01T00:00:00Z")),
                    json.dumps(extra, ensure_ascii=False),
                ),
            )
            snapshot_items.append(
                {
                    "article_id": str(row["item_id"]),
                    "title": str(row["title"]),
                    "code_discipline": str(row["zone"]),
                    "spec_code": str(row["code"]),
                    "tags": tags,
                    "citation_weight": float(row["base_metric"]),
                    "arc_base_score": float(row["base_score"]),
                    "exposure_pos": int(row.get("exposure_pos", 1)),
                    "is_new": bool(row.get("is_new", False)),
                    "window_start": str(row.get("window_start", "2026-01-01T00:00:00Z")),
                    "window_end": str(row.get("window_end", "2027-06-01T00:00:00Z")),
                    "extra_meta": extra,
                }
            )

        conn.execute(
            "INSERT OR REPLACE INTO arc_catalog_snapshots (arc_generation, arc_source_action, arc_updated_at, arc_snapshot_json) "
            "VALUES (?, ?, ?, ?)",
            (1, "seed_baseline", init_at, json.dumps(snapshot_items, ensure_ascii=False)),
        )

        for rest in payload.get("restrictions", []):
            conn.execute(
                "INSERT OR REPLACE INTO arc_restriction_rules "
                "(article_id, arc_block_reason, arc_win_start, arc_win_end, arc_is_blocked) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    str(rest["item_id"]),
                    str(rest.get("reason", "ARC_HOLD")),
                    str(rest.get("win_start", "2026-01-01T00:00:00Z")),
                    str(rest.get("win_end", "2027-01-01T00:00:00Z")),
                    1 if rest.get("suspended", True) else 0,
                ),
            )

        for grant in payload.get("grants", []):
            uid = str(grant["user_id"]).strip()
            if uid:
                conn.execute(
                    "INSERT OR REPLACE INTO arc_runtime_state (arc_state_key, arc_state_json, arc_updated_at) "
                    "VALUES (?, ?, ?)",
                    (f"arc_grant:{uid}", json.dumps(grant, ensure_ascii=False), init_at),
                )

        for pt in payload.get("telemetry", []):
            conn.execute(
                "INSERT INTO arc_telemetry_feed "
                "(article_id, arc_obs_val, arc_obs_unit, arc_schema_ver, arc_sampled_at, arc_arrived_at, "
                "arc_exp_arm, arc_arm_impr, arc_arm_fail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    str(pt["item_id"]),
                    float(pt["value"]),
                    str(pt.get("unit", "weight")),
                    str(pt.get("schema_ver", "v2")),
                    str(pt.get("sampled_at", init_at)),
                    str(pt.get("ingested_at", init_at)),
                    str(pt.get("arm", "")),
                    int(pt.get("exposures", 0)),
                    int(pt.get("failures", 0)),
                ),
            )

        conn.execute(
            "INSERT OR REPLACE INTO arc_runtime_state (arc_state_key, arc_state_json, arc_updated_at) VALUES (?, ?, ?)",
            ("arc_telemetry_schema", "v2", init_at),
        )

    return {
        "seeded": True,
        "lexicon_count": len(payload.get("lexicon", [])),
        "articles_count": len(payload.get("items", [])),
        "restriction_count": len(payload.get("restrictions", [])),
        "telemetry_count": len(payload.get("telemetry", [])),
        "grant_count": len(payload.get("grants", [])),
    }
