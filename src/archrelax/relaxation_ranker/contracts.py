from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class CodeArticleRankedEntry:
    article_id: str
    article_title: str
    code_discipline: str
    arc_score: float
    arc_prob: float
    arc_sig_val: float
    arc_sig_src: str
    arc_fb_reason: str
    arc_dec_reason: str
    arc_ood: bool = False
    arc_exp_arm: str = ""
    arc_quote: str = ""
    arc_qstart: int = -1
    arc_qend: int = -1
    arc_members: Tuple[str, ...] = field(default_factory=tuple)

    def serialize_arc_entry(self) -> Dict[str, Any]:
        arc_out: Dict[str, Any] = {
            "article_id": self.article_id,
            "title": self.article_title,
            "code_discipline": self.code_discipline,
            "final_score": round(self.arc_score, 6),
            "calibrated_prob": round(self.arc_prob, 6),
            "signal": {
                "value": round(self.arc_sig_val, 6),
                "unit": "weight",
                "source": self.arc_sig_src,
                "fallback_reason": self.arc_fb_reason,
            },
            "decision_reason": self.arc_dec_reason,
            "ood_rejected": self.arc_ood,
        }
        if self.arc_exp_arm:
            arc_out["assigned_arm"] = self.arc_exp_arm
        if self.arc_quote:
            arc_out["citation"] = {
                "quote": self.arc_quote,
                "start": self.arc_qstart,
                "end": self.arc_qend,
            }
        if self.arc_members:
            arc_out["cluster_members"] = list(self.arc_members)
        return arc_out


@dataclass(frozen=True)
class CodeArticleRankingPlan:
    arc_outcome_code: str
    arc_entries: Tuple[CodeArticleRankedEntry, ...] = field(default_factory=tuple)
    arc_quotas: Dict[str, int] = field(default_factory=dict)
    arc_exp_arm: str = ""
    arc_tripped: bool = False
    arc_trip_msg: str = ""
    arc_answer: str = ""

    def serialize_arc_plan(self) -> Dict[str, Any]:
        return {
            "outcome_code": self.arc_outcome_code,
            "matched_articles": [e.serialize_arc_entry() for e in self.arc_entries],
            "quota_allocation": dict(self.arc_quotas),
            "experiment_arm": self.arc_exp_arm,
            "breaker_tripped": self.arc_tripped,
            "breaker_reason": self.arc_trip_msg,
            "grounded_answer": self.arc_answer,
        }
