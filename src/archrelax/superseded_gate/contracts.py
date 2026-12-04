from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class CodeArticleRestrictionRule:
    article_id: str
    arc_block_reason: str
    arc_win_start: str
    arc_win_end: str
    arc_is_blocked: bool

    def serialize_arc_restriction(self) -> Dict[str, Any]:
        return {
            "article_id": self.article_id,
            "reason_code": self.arc_block_reason,
            "win_start": self.arc_win_start,
            "win_end": self.arc_win_end,
            "suspended": self.arc_is_blocked,
        }


@dataclass(frozen=True)
class CodeArticleAccessGrant:
    arc_user_id: str
    arc_tenant: str
    arc_role: str
    arc_win_start: str
    arc_win_end: str
    arc_revoked: bool

    def serialize_arc_grant(self) -> Dict[str, Any]:
        return {
            "user_id": self.arc_user_id,
            "tenant": self.arc_tenant,
            "role": self.arc_role,
            "win_start": self.arc_win_start,
            "win_end": self.arc_win_end,
            "revoked": self.arc_revoked,
        }


@dataclass(frozen=True)
class CodeArticleGateDecision:
    article_id: str
    arc_allowed: bool
    arc_block_reason: str

    def serialize_arc_decision(self) -> Dict[str, Any]:
        return {
            "article_id": self.article_id,
            "allowed": self.arc_allowed,
            "reason_code": self.arc_block_reason,
        }


@dataclass(frozen=True)
class CodeArticleVisibilitySnapshot:
    arc_rest_gen: int
    arc_visible_ids: Tuple[str, ...] = field(default_factory=tuple)
    arc_blocked: Tuple[CodeArticleGateDecision, ...] = field(default_factory=tuple)
    arc_all_masked: bool = False
    arc_mask_reason: str = ""

    def serialize_arc_visibility(self) -> Dict[str, Any]:
        return {
            "restriction_generation": self.arc_rest_gen,
            "visible_ids": list(self.arc_visible_ids),
            "blocked": [b.serialize_arc_decision() for b in self.arc_blocked],
            "all_masked": self.arc_all_masked,
            "mask_reason": self.arc_mask_reason,
        }
