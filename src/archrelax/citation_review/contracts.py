"""纠偏词复核契约：处置码、账号权限异常与复核结果异常。

处置码（arc_verdict_code）刻画每条原引用在“待审词试查 + 现行废止锁”下的命运：

- ``ARC_CITATION_CARRY_FORWARD_LISTED``：原引用仍现行有效，且仍在本次试查榜单内，可直接沿用。
- ``ARC_CITATION_CARRY_FORWARD_DISPLACED``：原引用仍现行有效、仍被试查召回，但被纠偏词
  找回的新条文挤出榜单截断位；原回执引用依然可沿用，报告附挤入者与分数依据。
- ``ARC_CITATION_CARRY_FORWARD_NOT_RECALLED``：原引用仍现行有效，但本次试查未召回
  （待审映射改变了改写）；废止锁未拦截，仍可凭原回执沿用，报告如实标注。
- ``ARC_CITATION_WITHDRAWN``：废止/禁售/生效窗口更新使原引用失效，复核撤下并说明原因。
"""

from __future__ import annotations

from typing import Any, Dict, Optional

ARC_VERDICT_CARRY_FORWARD_LISTED = "ARC_CITATION_CARRY_FORWARD_LISTED"
ARC_VERDICT_CARRY_FORWARD_DISPLACED = "ARC_CITATION_CARRY_FORWARD_DISPLACED"
ARC_VERDICT_CARRY_FORWARD_NOT_RECALLED = "ARC_CITATION_CARRY_FORWARD_NOT_RECALLED"
ARC_VERDICT_WITHDRAWN = "ARC_CITATION_WITHDRAWN"

# 短处置别名，便于调用方按语义断言。
ARC_DISPOSITION_ALIASES: Dict[str, str] = {
    ARC_VERDICT_CARRY_FORWARD_LISTED: "carry_forward_listed",
    ARC_VERDICT_CARRY_FORWARD_DISPLACED: "carry_forward_displaced",
    ARC_VERDICT_CARRY_FORWARD_NOT_RECALLED: "carry_forward_not_recalled",
    ARC_VERDICT_WITHDRAWN: "withdrawn",
}

# 账号权限拒绝原因码。
ARC_ACCESS_ACCOUNT_EXPIRED = "ARC_ACCOUNT_EXPIRED"
ARC_ACCESS_ACCOUNT_NOT_YET_VALID = "ARC_ACCOUNT_NOT_YET_VALID"
ARC_ACCESS_ACCOUNT_REVOKED = "ARC_ACCOUNT_REVOKED"
ARC_ACCESS_PERMISSION_DENIED = "ARC_ACCOUNT_PERMISSION_DENIED"


class CodeArticleReviewAccessError(RuntimeError):
    """复核入口账号权限到期/撤销时抛出，HTTP 层映射为 403。"""

    def __init__(
        self,
        arc_reason_code: str,
        arc_user_id: Optional[str] = None,
        arc_evaluated_at: str = "",
        arc_grant: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(arc_reason_code)
        self.arc_reason_code = arc_reason_code
        self.arc_user_id = arc_user_id or ""
        self.arc_evaluated_at = arc_evaluated_at
        self.arc_grant = arc_grant or {}

    def serialize_arc_access(self) -> Dict[str, Any]:
        return {
            "error": ARC_ACCESS_PERMISSION_DENIED,
            "reason_code": self.arc_reason_code,
            "user_id": self.arc_user_id,
            "evaluated_at": self.arc_evaluated_at,
            "grant": dict(self.arc_grant),
        }


class CodeArticleReviewNotFoundError(RuntimeError):
    """回执或复核结果不存在时抛出，HTTP 层映射为 404。"""

    def __init__(self, arc_target: str, arc_kind: str = "receipt") -> None:
        code = "ARC_RECEIPT_NOT_FOUND" if arc_kind == "receipt" else "ARC_REVIEW_NOT_FOUND"
        super().__init__(code)
        self.arc_reason_code = code
        self.arc_target = arc_target
        self.arc_kind = arc_kind
