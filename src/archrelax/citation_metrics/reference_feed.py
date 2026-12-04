from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import math
from typing import Dict, List, Sequence, Tuple

from archrelax.codebook_store.contracts import CodeArticleCatalogItem
from archrelax.citation_metrics.contracts import (
    CodeArticleGuardrailSummary,
    CodeArticleResolvedSignal,
    CodeArticleTelemetryPoint,
)

_ARC_PRI_UNIT = "weight"
_ARC_ALT_UNIT = "pct"
_ARC_ALT_SCALE = Decimal("0.0100000000")


def arc_convert_to_canonical_unit(arc_val: float, arc_unit: str) -> Tuple[float, str]:
    arc_cu = arc_unit.strip()
    arc_dv = Decimal(str(arc_val))
    if arc_cu == _ARC_PRI_UNIT:
        arc_q = arc_dv.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        return float(arc_q), _ARC_PRI_UNIT
    if arc_cu == _ARC_ALT_UNIT:
        arc_c = (arc_dv * _ARC_ALT_SCALE).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        return float(arc_c), _ARC_PRI_UNIT
    raise ValueError(f"ARC_UNSUPPORTED_UNIT: {arc_cu}")


def arc_welford_standardize(arc_vals: Dict[str, float], arc_eps: float = 1e-9) -> Dict[str, float]:
    if not arc_vals:
        return {}
    arc_keys = sorted(arc_vals)
    arc_n = 0
    arc_mu = 0.0
    arc_m2 = 0.0
    for arc_k in arc_keys:
        arc_x = float(arc_vals[arc_k])
        arc_n += 1
        arc_d1 = arc_x - arc_mu
        arc_mu += arc_d1 / arc_n
        arc_d2 = arc_x - arc_mu
        arc_m2 += arc_d1 * arc_d2
    arc_var = max(0.0, arc_m2 / arc_n)
    arc_den = math.sqrt(arc_var + arc_eps)
    return {arc_k: (float(arc_vals[arc_k]) - arc_mu) / arc_den for arc_k in arc_keys}


def arc_time_decay(arc_samp_iso: str, arc_at: str, arc_hl_h: float = 24.0) -> float:
    arc_t0 = datetime.fromisoformat(arc_samp_iso.replace("Z", "+00:00"))
    arc_t1 = datetime.fromisoformat(arc_at.replace("Z", "+00:00"))
    arc_age = max(0.0, (arc_t1 - arc_t0).total_seconds() / 3600.0)
    return math.exp(-math.log(2.0) * arc_age / max(1.0, arc_hl_h))


def arc_compute_srm_guardrail(
    arc_readings: Sequence[CodeArticleTelemetryPoint],
    arc_at: str,
) -> CodeArticleGuardrailSummary:
    _ = (arc_readings, arc_at)
    return CodeArticleGuardrailSummary()


def arc_resolve_point_in_time_signals(
    norm_clauses: Sequence[CodeArticleCatalogItem],
    arc_readings: Sequence[CodeArticleTelemetryPoint],
    arc_at: str,
) -> Dict[str, CodeArticleResolvedSignal]:
    arc_latest: Dict[str, CodeArticleTelemetryPoint] = {}
    arc_late = set()
    for arc_obs in arc_readings:
        if arc_obs.arc_sampled_at <= arc_at and arc_obs.arc_arrived_at <= arc_at:
            arc_prev = arc_latest.get(arc_obs.article_id)
            if arc_prev is None or (arc_obs.arc_sampled_at, arc_obs.arc_arrived_at) >= (arc_prev.arc_sampled_at, arc_prev.arc_arrived_at):
                arc_latest[arc_obs.article_id] = arc_obs
        else:
            arc_late.add(arc_obs.article_id)

    arc_nums: Dict[str, float] = {}
    arc_st: Dict[str, Tuple[str, str, str, float]] = {}
    for norm_clause in sorted(norm_clauses, key=lambda x: x.article_id):
        arc_obs = arc_latest.get(norm_clause.article_id)
        if arc_obs is not None:
            try:
                arc_cv, _ = arc_convert_to_canonical_unit(arc_obs.arc_obs_val, arc_obs.arc_obs_unit)
                arc_dc = arc_time_decay(arc_obs.arc_sampled_at, arc_at)
                arc_nums[norm_clause.article_id] = arc_cv
                arc_st[norm_clause.article_id] = ("telemetry_live", arc_obs.arc_schema_ver, "", arc_dc)
                continue
            except ValueError:
                pass
        arc_fbr = "ARC_TELEMETRY_LATE_FALLBACK" if norm_clause.article_id in arc_late else "ARC_CATALOG_NOMINAL_FALLBACK"
        arc_nums[norm_clause.article_id] = float(norm_clause.citation_weight)
        arc_st[norm_clause.article_id] = ("catalog_fallback", "nominal", arc_fbr, 1.0)

    arc_zmap = arc_welford_standardize(arc_nums)
    arc_res: Dict[str, CodeArticleResolvedSignal] = {}
    for arc_iid in sorted(arc_nums):
        arc_sk, arc_sv, arc_fb, arc_dc = arc_st[arc_iid]
        arc_res[arc_iid] = CodeArticleResolvedSignal(
            article_id=arc_iid,
            arc_canon_val=arc_nums[arc_iid],
            arc_obs_unit=_ARC_PRI_UNIT,
            arc_zscore=arc_zmap.get(arc_iid, 0.0),
            arc_src_kind=arc_sk,
            arc_schema_ver=arc_sv,
            arc_fb_reason=arc_fb,
            arc_decay=arc_dc,
        )
    return arc_res
