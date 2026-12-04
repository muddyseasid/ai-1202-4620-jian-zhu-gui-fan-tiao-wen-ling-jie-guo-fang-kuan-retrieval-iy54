from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class CodeArticleCatalogItem:
    article_id: str
    article_title: str
    code_discipline: str
    article_code: str
    arc_tags: Tuple[str, ...]
    citation_weight: float
    arc_base_score: float
    article_exp_pos: int
    article_is_new: bool
    arc_win_start: str
    arc_win_end: str
    arc_meta: Dict[str, Any] = field(default_factory=dict)

    def serialize_arc_item(self) -> Dict[str, Any]:
        return {
            "article_id": self.article_id,
            "title": self.article_title,
            "code_discipline": self.code_discipline,
            "spec_code": self.article_code,
            "tags": list(self.arc_tags),
            "citation_weight": self.citation_weight,
            "arc_base_score": self.arc_base_score,
            "exposure_pos": self.article_exp_pos,
            "is_new": self.article_is_new,
            "window_start": self.arc_win_start,
            "window_end": self.arc_win_end,
            "extra_meta": dict(self.arc_meta),
        }


@dataclass(frozen=True)
class CodeArticleRejectedRow:
    arc_row_idx: int
    arc_cand_id: str
    arc_block_reason: str
    arc_detail: str

    def serialize_arc_rejected(self) -> Dict[str, Any]:
        return {
            "row_index": self.arc_row_idx,
            "candidate_id": self.arc_cand_id,
            "reason_code": self.arc_block_reason,
            "detail": self.arc_detail,
        }


@dataclass(frozen=True)
class CodeArticleStageSummary:
    arc_batch_id: str
    arc_accepted_n: int
    arc_rejected_rows: Tuple[CodeArticleRejectedRow, ...]

    def serialize_arc_stage(self) -> Dict[str, Any]:
        return {
            "batch_id": self.arc_batch_id,
            "accepted_count": self.arc_accepted_n,
            "rejected": [r.serialize_arc_rejected() for r in self.arc_rejected_rows],
        }


@dataclass(frozen=True)
class CodeArticleEditionRecord:
    arc_generation: int
    arc_item_n: int
    arc_source_action: str
    arc_pub_at: str

    def serialize_arc_edition(self) -> Dict[str, Any]:
        return {
            "generation": self.arc_generation,
            "item_count": self.arc_item_n,
            "source_action": self.arc_source_action,
            "published_at": self.arc_pub_at,
        }
