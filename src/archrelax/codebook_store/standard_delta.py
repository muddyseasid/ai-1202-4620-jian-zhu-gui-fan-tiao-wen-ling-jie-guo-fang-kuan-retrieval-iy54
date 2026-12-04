import json
from typing import Any, Dict, List, Sequence, Tuple

from archrelax.codebook_store.contracts import CodeArticleCatalogItem, CodeArticleRejectedRow

_ARC_EMPTY_SENTINELS = {"", "-", "n/a", "null", "none", "未知"}


def arc_validate_stage_rows(
    arc_raw_batch: Sequence[Dict[str, Any]],
) -> Tuple[List[CodeArticleCatalogItem], List[CodeArticleRejectedRow]]:
    arc_ok: List[CodeArticleCatalogItem] = []
    arc_bad: List[CodeArticleRejectedRow] = []
    arc_seen_keys = set()

    for arc_idx, arc_rec in enumerate(arc_raw_batch):
        if not isinstance(arc_rec, dict):
            arc_bad.append(CodeArticleRejectedRow(arc_idx, "", "ARC_MALFORMED_ROW", "article row must be dict"))
            continue
        arc_iid = str(arc_rec.get("article_id", arc_rec.get("item_id", ""))).strip()
        arc_ttl = str(arc_rec.get("title", arc_rec.get("article_title", ""))).strip()
        arc_zn = str(arc_rec.get("code_discipline", arc_rec.get("zone", ""))).strip()
        arc_cd = str(arc_rec.get("spec_code", arc_rec.get("code", ""))).strip()

        if arc_iid.lower() in _ARC_EMPTY_SENTINELS:
            arc_bad.append(CodeArticleRejectedRow(arc_idx, arc_iid, "ARC_MISSING_ID", "missing article_id"))
            continue
        if arc_iid in arc_seen_keys:
            arc_bad.append(CodeArticleRejectedRow(arc_idx, arc_iid, "ARC_DUPLICATE_BATCH_ID", "duplicate article_id"))
            continue
        if arc_ttl.lower() in _ARC_EMPTY_SENTINELS or arc_zn.lower() in _ARC_EMPTY_SENTINELS or arc_cd.lower() in _ARC_EMPTY_SENTINELS:
            arc_bad.append(CodeArticleRejectedRow(arc_idx, arc_iid, "ARC_MISSING_REQUIRED_FIELD", "article title/zone/code missing"))
            continue

        arc_rtags = arc_rec.get("tags", [])
        if not isinstance(arc_rtags, list) or not [t for t in arc_rtags if str(t).strip()]:
            arc_bad.append(CodeArticleRejectedRow(arc_idx, arc_iid, "ARC_EMPTY_TAGS", "article tags empty"))
            continue
        arc_tags = tuple(str(t).strip() for t in arc_rtags if str(t).strip())

        try:
            arc_mv = float(arc_rec.get("citation_weight", arc_rec.get("base_metric", -1.0)))
            arc_sv = float(arc_rec.get("arc_base_score", arc_rec.get("base_score", -1.0)))
            arc_ep = max(1, int(arc_rec.get("exposure_pos", 1)))
        except (TypeError, ValueError):
            arc_bad.append(CodeArticleRejectedRow(arc_idx, arc_iid, "ARC_INVALID_NUMERIC", "invalid citation_weight or score"))
            continue

        if arc_mv < 0.0:
            arc_bad.append(CodeArticleRejectedRow(arc_idx, arc_iid, "ARC_NEGATIVE_METRIC", f"citation_weight {arc_mv} < 0"))
            continue
        if not (0.0 <= arc_sv <= 1.0):
            arc_bad.append(CodeArticleRejectedRow(arc_idx, arc_iid, "ARC_SCORE_OUT_OF_RANGE", f"arc_base_score {arc_sv} out of range"))
            continue

        arc_ws = str(arc_rec.get("window_start", "2026-01-01T00:00:00Z")).strip()
        arc_we = str(arc_rec.get("window_end", "2027-06-01T00:00:00Z")).strip()
        if arc_we <= arc_ws:
            arc_bad.append(CodeArticleRejectedRow(arc_idx, arc_iid, "ARC_INVALID_WINDOW", "arc_win_end <= arc_win_start"))
            continue

        arc_std_keys = {
            "article_id", "item_id", "title", "article_title", "code_discipline", "zone",
            "spec_code", "code", "tags", "citation_weight", "base_metric",
            "arc_base_score", "base_score", "exposure_pos", "is_new",
            "window_start", "window_end", "extra_meta",
        }
        arc_meta = dict(arc_rec.get("extra_meta", {})) if isinstance(arc_rec.get("extra_meta"), dict) else {}
        for arc_mk, arc_mv2 in arc_rec.items():
            if arc_mk not in arc_std_keys:
                arc_meta[arc_mk] = arc_mv2

        arc_seen_keys.add(arc_iid)
        arc_ok.append(
            CodeArticleCatalogItem(
                article_id=arc_iid,
                article_title=arc_ttl,
                code_discipline=arc_zn,
                article_code=arc_cd,
                arc_tags=arc_tags,
                citation_weight=arc_mv,
                arc_base_score=arc_sv,
                article_exp_pos=arc_ep,
                article_is_new=bool(arc_rec.get("is_new", False)),
                arc_win_start=arc_ws,
                arc_win_end=arc_we,
                arc_meta=arc_meta,
            )
        )
    return arc_ok, arc_bad


def arc_serialize_catalog(norm_clauses: Sequence[CodeArticleCatalogItem]) -> str:
    arc_ord = sorted(norm_clauses, key=lambda x: x.article_id)
    return json.dumps([it.serialize_arc_item() for it in arc_ord], ensure_ascii=False, sort_keys=True)


def arc_deserialize_catalog(arc_blob: str) -> List[CodeArticleCatalogItem]:
    arc_raw = json.loads(arc_blob)
    arc_out: List[CodeArticleCatalogItem] = []
    for arc_e in arc_raw:
        arc_out.append(
            CodeArticleCatalogItem(
                article_id=str(arc_e["article_id"]),
                article_title=str(arc_e["title"]),
                code_discipline=str(arc_e["code_discipline"]),
                article_code=str(arc_e["spec_code"]),
                arc_tags=tuple(arc_e["tags"]),
                citation_weight=float(arc_e["citation_weight"]),
                arc_base_score=float(arc_e["arc_base_score"]),
                article_exp_pos=int(arc_e.get("exposure_pos", 1)),
                article_is_new=bool(arc_e.get("is_new", False)),
                arc_win_start=str(arc_e["window_start"]),
                arc_win_end=str(arc_e["window_end"]),
                arc_meta=dict(arc_e.get("extra_meta", {})),
            )
        )
    return arc_out
