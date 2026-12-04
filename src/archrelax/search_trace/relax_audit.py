import hashlib
import json
import os
from pathlib import Path
from typing import Dict, List, Sequence

from archrelax.search_trace.contracts import CodeArticleEditionVector, CodeArticleReceiptCheck


def arc_compute_edition_digest(arc_editions: CodeArticleEditionVector, arc_iids: Sequence[str], arc_outc: str) -> str:
    arc_body = json.dumps(
        {"editions": arc_editions.serialize_arc_editions(), "items": list(arc_iids), "outcome": arc_outc, "pkg": "archrelax"},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(arc_body.encode("utf-8")).hexdigest()[:24]


def arc_build_receipt_id(arc_at: str, article_query: str, arc_dig: str) -> str:
    arc_seed = f"{arc_at}|{article_query}|{arc_dig}|TRC"
    return "TRC-" + hashlib.sha256(arc_seed.encode("utf-8")).hexdigest()[:12].upper()


def arc_compare_editions(
    arc_receipt_id: str,
    arc_bound: CodeArticleEditionVector,
    arc_live: CodeArticleEditionVector,
) -> CodeArticleReceiptCheck:
    arc_bm = arc_bound.serialize_arc_editions()
    arc_lm = arc_live.serialize_arc_editions()
    arc_diffs: List[str] = [sl for sl in ("lexicon", "catalog", "restriction", "telemetry") if arc_bm[sl] != arc_lm[sl]]
    if arc_diffs:
        return CodeArticleReceiptCheck(
            arc_receipt_id=arc_receipt_id,
            arc_valid=False,
            arc_block_reason="ARC_STALE_EDITION_MISMATCH",
            arc_mismatched=tuple(arc_diffs),
            arc_bound_ed=arc_bm,
            arc_live_ed=arc_lm,
        )
    return CodeArticleReceiptCheck(
        arc_receipt_id=arc_receipt_id,
        arc_valid=True,
        arc_block_reason="ARC_RECEIPT_VALID",
        arc_mismatched=(),
        arc_bound_ed=arc_bm,
        arc_live_ed=arc_lm,
    )


def arc_atomic_write_json(arc_dst: Path, arc_payload: Dict[str, object]) -> Path:
    arc_dst.parent.mkdir(parents=True, exist_ok=True)
    arc_tmp = arc_dst.with_suffix(arc_dst.suffix + ".tmp")
    arc_tmp.write_text(json.dumps(arc_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(arc_tmp, arc_dst)
    return arc_dst
