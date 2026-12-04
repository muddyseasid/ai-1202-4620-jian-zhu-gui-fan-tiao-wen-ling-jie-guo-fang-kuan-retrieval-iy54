from dataclasses import dataclass, field
from typing import Any, Dict


@dataclass(frozen=True)
class CodeArticleTelemetryPoint:
    article_id: str
    arc_obs_val: float
    arc_obs_unit: str
    arc_schema_ver: str
    arc_sampled_at: str
    arc_arrived_at: str
    arc_exp_arm: str = ""
    arc_arm_impr: int = 0
    arc_arm_fail: int = 0

    def serialize_arc_point(self) -> Dict[str, Any]:
        return {
            "article_id": self.article_id,
            "raw_value": self.arc_obs_val,
            "unit": self.arc_obs_unit,
            "schema_ver": self.arc_schema_ver,
            "sampled_at": self.arc_sampled_at,
            "ingested_at": self.arc_arrived_at,
            "arm": self.arc_exp_arm,
            "exposures": self.arc_arm_impr,
            "failures": self.arc_arm_fail,
        }


@dataclass(frozen=True)
class CodeArticleResolvedSignal:
    article_id: str
    arc_canon_val: float
    arc_obs_unit: str
    arc_zscore: float
    arc_src_kind: str
    arc_schema_ver: str
    arc_fb_reason: str = ""
    arc_decay: float = 1.0

    def serialize_arc_signal(self) -> Dict[str, Any]:
        return {
            "article_id": self.article_id,
            "canonical_value": round(self.arc_canon_val, 6),
            "unit": self.arc_obs_unit,
            "z_score": round(self.arc_zscore, 6),
            "source_kind": self.arc_src_kind,
            "schema_ver": self.arc_schema_ver,
            "fallback_reason": self.arc_fb_reason,
            "decay_factor": round(self.arc_decay, 6),
        }


@dataclass(frozen=True)
class CodeArticleGuardrailSummary:
    arc_ctrl_n: int = 0
    arc_trt_n: int = 0
    arc_trt_fail: int = 0
    arc_chi2: float = 0.0
    arc_fail_rate: float = 0.0
    arc_breached: bool = False
    arc_breach_msg: str = ""

    def serialize_arc_guardrail(self) -> Dict[str, Any]:
        return {
            "control_exposures": self.arc_ctrl_n,
            "treatment_exposures": self.arc_trt_n,
            "treatment_failures": self.arc_trt_fail,
            "srm_chi2": round(self.arc_chi2, 6),
            "failure_rate": round(self.arc_fail_rate, 6),
            "breached": self.arc_breached,
            "breach_reason": self.arc_breach_msg,
        }


@dataclass(frozen=True)
class CodeArticleSignalBundle:
    arc_tel_gen: int
    arc_active_schema: str
    arc_signals: Dict[str, CodeArticleResolvedSignal] = field(default_factory=dict)
    arc_guardrail: CodeArticleGuardrailSummary = field(default_factory=CodeArticleGuardrailSummary)

    def serialize_arc_bundle(self) -> Dict[str, Any]:
        return {
            "telemetry_generation": self.arc_tel_gen,
            "active_schema": self.arc_active_schema,
            "signals": {k: v.serialize_arc_signal() for k, v in sorted(self.arc_signals.items())},
            "guardrail": self.arc_guardrail.serialize_arc_guardrail(),
        }
