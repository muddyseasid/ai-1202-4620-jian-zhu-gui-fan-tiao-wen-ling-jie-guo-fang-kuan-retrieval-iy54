import sqlite3
from typing import Any, Dict, List, Sequence

from archrelax.codebook_store.contracts import CodeArticleCatalogItem
from archrelax.citation_metrics.contracts import CodeArticleSignalBundle, CodeArticleTelemetryPoint
from archrelax.citation_metrics.reference_feed import (
    arc_compute_srm_guardrail,
    arc_convert_to_canonical_unit,
    arc_resolve_point_in_time_signals,
)


class CodeArticleTelemetryService:
    def __init__(self, arc_conn: sqlite3.Connection) -> None:
        self._arc_conn = arc_conn

    def current_arc_tel_gen(self) -> int:
        arc_row = self._arc_conn.execute(
            "SELECT arc_generation FROM arc_edition_ledger WHERE arc_domain_slot = ?",
            ("telemetry",),
        ).fetchone()
        return int(arc_row[0]) if arc_row else 1

    def active_arc_schema(self) -> str:
        arc_row = self._arc_conn.execute(
            "SELECT arc_state_json FROM arc_runtime_state WHERE arc_state_key = ?",
            ("arc_telemetry_schema",),
        ).fetchone()
        return str(arc_row[0]) if arc_row else "v2"

    def list_arc_points(self) -> List[CodeArticleTelemetryPoint]:
        arc_rows = self._arc_conn.execute(
            "SELECT article_id, arc_obs_val, arc_obs_unit, arc_schema_ver, arc_sampled_at, arc_arrived_at, arc_exp_arm, arc_arm_impr, arc_arm_fail "
            "FROM arc_telemetry_feed ORDER BY arc_sampled_at ASC, arc_arrived_at ASC"
        ).fetchall()
        return [
            CodeArticleTelemetryPoint(
                article_id=r[0],
                arc_obs_val=float(r[1]),
                arc_obs_unit=r[2],
                arc_schema_ver=r[3],
                arc_sampled_at=r[4],
                arc_arrived_at=r[5],
                arc_exp_arm=r[6],
                arc_arm_impr=int(r[7]),
                arc_arm_fail=int(r[8]),
            )
            for r in arc_rows
        ]

    def ingest_arc_point(self, arc_payload: Dict[str, Any], arc_at: str) -> Dict[str, Any]:
        arc_tid = str(arc_payload.get("article_id", arc_payload.get("item_id", ""))).strip()
        arc_u = str(arc_payload.get("unit", "weight")).strip()
        arc_sv = str(arc_payload.get("schema_ver", "v2")).strip()
        arc_sa = str(arc_payload.get("sampled_at", arc_at)).strip()
        arc_ia = str(arc_payload.get("ingested_at", arc_at)).strip()
        arc_rv = float(arc_payload.get("value", arc_payload.get("raw_value", 0.0)))
        arc_cv, arc_cu = arc_convert_to_canonical_unit(arc_rv, arc_u)
        arc_arm = str(arc_payload.get("arm", "")).strip()
        arc_exp = int(arc_payload.get("exposures", 0))
        arc_fl = int(arc_payload.get("failures", 0))
        if not arc_tid:
            raise ValueError("ARC_MISSING_TELEMETRY_ID")
        with self._arc_conn:
            self._arc_conn.execute(
                "INSERT INTO arc_telemetry_feed "
                "(article_id, arc_obs_val, arc_obs_unit, arc_schema_ver, arc_sampled_at, arc_arrived_at, arc_exp_arm, arc_arm_impr, arc_arm_fail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (arc_tid, arc_rv, arc_u, arc_sv, arc_sa, arc_ia, arc_arm, arc_exp, arc_fl),
            )
            self._arc_conn.execute(
                "INSERT INTO arc_runtime_state (arc_state_key, arc_state_json, arc_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(arc_state_key) DO UPDATE SET arc_state_json=excluded.arc_state_json, arc_updated_at=excluded.arc_updated_at",
                ("arc_telemetry_schema", arc_sv, arc_at),
            )
            self._arc_conn.execute(
                "UPDATE arc_edition_ledger SET arc_generation = arc_generation + 1, arc_updated_at = ? WHERE arc_domain_slot = ?",
                (arc_at, "telemetry"),
            )
        return {
            "article_id": arc_tid,
            "canonical_value": arc_cv,
            "canonical_unit": arc_cu,
            "schema_ver": arc_sv,
            "telemetry_generation": self.current_arc_tel_gen(),
        }

    def resolve_arc_bundle(self, norm_clauses: Sequence[CodeArticleCatalogItem], arc_at: str) -> CodeArticleSignalBundle:
        arc_readings = self.list_arc_points()
        arc_res = arc_resolve_point_in_time_signals(norm_clauses, arc_readings, arc_at)
        arc_grd = arc_compute_srm_guardrail(arc_readings, arc_at)
        return CodeArticleSignalBundle(
            arc_tel_gen=self.current_arc_tel_gen(),
            arc_active_schema=self.active_arc_schema(),
            arc_signals=arc_res,
            arc_guardrail=arc_grd,
        )
