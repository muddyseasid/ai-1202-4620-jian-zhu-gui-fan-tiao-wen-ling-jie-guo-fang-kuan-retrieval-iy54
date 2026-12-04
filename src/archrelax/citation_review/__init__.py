"""M8 放宽回执纠偏词复核（citation review）子包。

审图员从放宽回执提交仅参与本次试查的待审纠偏词，系统对原引用逐条复核：
现行且仍在新榜内的可直接沿用；仍现行但被新词召回的新条文挤出榜单的，
给出可沿用结论与挤入依据；因废止/禁售规则更新失效的原引用予以撤下并说明原因。
"""

from archrelax.citation_review.contracts import (
    ARC_VERDICT_CARRY_FORWARD_LISTED,
    ARC_VERDICT_CARRY_FORWARD_DISPLACED,
    ARC_VERDICT_CARRY_FORWARD_NOT_RECALLED,
    ARC_VERDICT_WITHDRAWN,
    CodeArticleReviewAccessError,
    CodeArticleReviewNotFoundError,
)
from archrelax.citation_review.service import CodeArticleCitationReviewService

__all__ = [
    "ARC_VERDICT_CARRY_FORWARD_LISTED",
    "ARC_VERDICT_CARRY_FORWARD_DISPLACED",
    "ARC_VERDICT_CARRY_FORWARD_NOT_RECALLED",
    "ARC_VERDICT_WITHDRAWN",
    "CodeArticleReviewAccessError",
    "CodeArticleReviewNotFoundError",
    "CodeArticleCitationReviewService",
]
