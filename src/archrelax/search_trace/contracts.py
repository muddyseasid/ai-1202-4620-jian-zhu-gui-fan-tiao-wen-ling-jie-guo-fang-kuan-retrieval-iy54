from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class CodeArticleEditionVector:
    arc_lex_g: int
    arc_cat_g: int
    arc_res_g: int
    arc_tel_g: int

    def serialize_arc_editions(self) -> Dict[str, int]:
        return {
            "lexicon": self.arc_lex_g,
            "catalog": self.arc_cat_g,
            "restriction": self.arc_res_g,
            "telemetry": self.arc_tel_g,
        }


@dataclass(frozen=True)
class TraceReceipt:
    arc_receipt_id: str
    arc_issued_at: str
    arc_query_text: str
    arc_outcome_code: str
    arc_editions: CodeArticleEditionVector
    arc_edition_digest: str
    arc_item_ids: Tuple[str, ...] = field(default_factory=tuple)
    arc_feedback_cnt: int = 0

    def serialize_arc_receipt(self) -> Dict[str, Any]:
        return {
            "receipt_id": self.arc_receipt_id,
            "issued_at": self.arc_issued_at,
            "query_text": self.arc_query_text,
            "outcome_code": self.arc_outcome_code,
            "editions": self.arc_editions.serialize_arc_editions(),
            "edition_digest": self.arc_edition_digest,
            "item_ids": list(self.arc_item_ids),
            "feedback_count": self.arc_feedback_cnt,
        }


@dataclass(frozen=True)
class CodeArticleReceiptCheck:
    arc_receipt_id: str
    arc_valid: bool
    arc_block_reason: str
    arc_mismatched: Tuple[str, ...] = field(default_factory=tuple)
    arc_bound_ed: Dict[str, int] = field(default_factory=dict)
    arc_live_ed: Dict[str, int] = field(default_factory=dict)

    def serialize_arc_check(self) -> Dict[str, Any]:
        return {
            "receipt_id": self.arc_receipt_id,
            "valid": self.arc_valid,
            "reason_code": self.arc_block_reason,
            "mismatched_slots": list(self.arc_mismatched),
            "bound_editions": dict(self.arc_bound_ed),
            "live_editions": dict(self.arc_live_ed),
        }
