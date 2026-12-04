from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class CodeArticleRecallHit:
    article_id: str
    arc_bm25: float
    arc_sec_raw: float
    arc_rrf: float
    arc_ips: float
    arc_matched: Tuple[str, ...]
    arc_ch_note: str
    arc_tier: int = 0

    def serialize_arc_hit(self) -> Dict[str, Any]:
        return {
            "article_id": self.article_id,
            "bm25_raw": round(self.arc_bm25, 6),
            "secondary_raw": round(self.arc_sec_raw, 6),
            "rrf_score": round(self.arc_rrf, 6),
            "ips_weight": round(self.arc_ips, 6),
            "matched_terms": list(self.arc_matched),
            "channel_note": self.arc_ch_note,
            "relaxation_tier": self.arc_tier,
        }


@dataclass(frozen=True)
class CodeArticleRecallResult:
    arc_status: str
    arc_tier_used: int
    arc_trace: Tuple[str, ...] = field(default_factory=tuple)
    arc_hits: Tuple[CodeArticleRecallHit, ...] = field(default_factory=tuple)

    def serialize_arc_recall(self) -> Dict[str, Any]:
        return {
            "status_code": self.arc_status,
            "relaxation_tier": self.arc_tier_used,
            "relaxation_trace": list(self.arc_trace),
            "hits": [h.serialize_arc_hit() for h in self.arc_hits],
        }
