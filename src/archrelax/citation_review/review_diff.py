"""纠偏词复核的纯逻辑层：待审词归一化、账号窗口判定、原引用分类与报告组装。

本模块不访问数据库、不写入现役词库；所有试查输入均为内存中的临时规则与追加词，
分类结论完全由“原回执冻结引用 + 现行可见性/废止锁 + 待审词试查榜单”三路比对得出。
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any, Dict, List, Optional, Sequence, Tuple

from archrelax.clause_rewriter.contracts import CodeArticleTermRule
from archrelax.codebook_store.contracts import CodeArticleCatalogItem
from archrelax.citation_metrics.contracts import CodeArticleSignalBundle
from archrelax.citation_review.contracts import (
    ARC_ACCESS_ACCOUNT_EXPIRED,
    ARC_ACCESS_ACCOUNT_NOT_YET_VALID,
    ARC_ACCESS_ACCOUNT_REVOKED,
    ARC_DISPOSITION_ALIASES,
    ARC_VERDICT_CARRY_FORWARD_DISPLACED,
    ARC_VERDICT_CARRY_FORWARD_LISTED,
    ARC_VERDICT_CARRY_FORWARD_NOT_RECALLED,
    ARC_VERDICT_WITHDRAWN,
    CodeArticleReviewAccessError,
)
from archrelax.relaxation_ranker.contracts import CodeArticleRankingPlan
from archrelax.relaxed_retriever.contracts import CodeArticleRecallResult
from archrelax.search_trace.contracts import CodeArticleEditionVector, TraceReceipt
from archrelax.superseded_gate.contracts import CodeArticleRestrictionRule, CodeArticleVisibilitySnapshot

ARC_REVIEW_ID_PREFIX = "REV-"
ARC_PENDING_RULE_PREFIX = "ARC-PENDING-"
ARC_PENDING_EQUIV_GROUP = "arc-pending-review"

_CORRECTION_LIST_KEYS = (
    "correction_terms",
    "correction_words",
    "corrections",
    "pending_terms",
    "pending_words",
    "review_terms",
    "review_words",
    "correct_terms",
    "terms",
    "words",
    "纠偏词",
    "纠偏词列表",
)
_CORRECTION_RULE_LIST_KEYS = ("correction_rules", "review_rules", "pending_rules", "rules")
_SOURCE_KEYS = ("source", "source_phrase", "alias", "alias_src", "from", "query_term")
_CANON_KEYS = ("canonical", "canonical_phrase", "target", "dst", "canon", "to")
_PLAIN_KEYS = ("term", "word", "text", "value", "phrase")


def arc_build_review_id(arc_receipt_id: str, arc_evaluated_at: str, arc_digest: str) -> str:
    """生成复核结果编号（含一次性 nonce，保证每次提交都是独立复核记录）。"""
    arc_seed = f"{arc_receipt_id}|{arc_evaluated_at}|{arc_digest}|{uuid.uuid4().hex}|REV"
    return ARC_REVIEW_ID_PREFIX + hashlib.sha256(arc_seed.encode("utf-8")).hexdigest()[:12].upper()


def arc_corrections_digest(arc_corrections: Sequence[Dict[str, Any]]) -> str:
    return hashlib.sha256(
        json.dumps(list(arc_corrections), sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:16]


def arc_extract_correction_payload(arc_payload: Dict[str, Any]) -> List[Any]:
    """从多种请求字段别名中取出原始纠偏词列表。"""
    for arc_key in _CORRECTION_LIST_KEYS:
        if arc_key in arc_payload and arc_payload[arc_key] is not None:
            arc_val = arc_payload[arc_key]
            if isinstance(arc_val, str):
                return [arc_val]
            if isinstance(arc_val, list):
                return list(arc_val)
    for arc_key in _CORRECTION_RULE_LIST_KEYS:
        if arc_key in arc_payload and isinstance(arc_payload[arc_key], list):
            return list(arc_payload[arc_key])
    return []


def arc_normalize_corrections(
    arc_raw_items: Sequence[Any],
    arc_at: str,
) -> Tuple[List[Dict[str, Any]], List[CodeArticleTermRule], List[str]]:
    """把异构纠偏词归一化为：纠偏词描述、仅本次试查生效的临时规则、追加查询词。

    待审词不会写入 ``arc_lexicon_rules``；映射类纠偏词以高优先级临时规则参与试查，
    普通词直接作为追加检索词。
    """
    arc_corrections: List[Dict[str, Any]] = []
    arc_rules: List[CodeArticleTermRule] = []
    arc_extra_terms: List[str] = []
    arc_seen_terms: set[str] = set()

    def _add_term(arc_term: str) -> None:
        arc_clean = str(arc_term or "").strip()
        if arc_clean and arc_clean not in arc_seen_terms:
            arc_seen_terms.add(arc_clean)
            arc_extra_terms.append(arc_clean)

    for arc_idx, arc_raw in enumerate(arc_raw_items):
        arc_corr_id = f"CORR-{arc_idx:02d}"
        if isinstance(arc_raw, str):
            arc_text = arc_raw.strip()
            if not arc_text:
                continue
            arc_corrections.append(
                {
                    "correction_id": arc_corr_id,
                    "kind": "term",
                    "term": arc_text,
                    "source_phrase": "",
                    "canonical_phrase": arc_text,
                    "raw": arc_text,
                }
            )
            _add_term(arc_text)
            continue

        if not isinstance(arc_raw, dict):
            raise ValueError("ARC_INVALID_CORRECTION_ITEM")

        arc_source = ""
        for arc_key in _SOURCE_KEYS:
            if arc_raw.get(arc_key) is not None and str(arc_raw[arc_key]).strip():
                arc_source = str(arc_raw[arc_key]).strip()
                break
        arc_canon = ""
        for arc_key in _CANON_KEYS:
            if arc_raw.get(arc_key) is not None and str(arc_raw[arc_key]).strip():
                arc_canon = str(arc_raw[arc_key]).strip()
                break
        arc_plain = ""
        for arc_key in _PLAIN_KEYS:
            if arc_raw.get(arc_key) is not None and str(arc_raw[arc_key]).strip():
                arc_plain = str(arc_raw[arc_key]).strip()
                break

        arc_es = str(arc_raw.get("eff_start", "2000-01-01T00:00:00Z")).strip()
        arc_ee = str(arc_raw.get("eff_end", "2100-01-01T00:00:00Z")).strip()
        if arc_ee <= arc_es:
            raise ValueError("ARC_INVALID_CORRECTION_WINDOW")

        if arc_source and arc_canon:
            arc_rule_id = f"{ARC_PENDING_RULE_PREFIX}{arc_idx:02d}"
            arc_rules.append(
                CodeArticleTermRule(
                    arc_rule_id=arc_rule_id,
                    arc_alias_src=arc_source,
                    arc_canon_dst=arc_canon,
                    arc_rule_prio=10_000 + arc_idx,
                    arc_equiv_grp=ARC_PENDING_EQUIV_GROUP,
                    arc_eff_start=arc_es,
                    arc_eff_end=arc_ee,
                )
            )
            arc_corrections.append(
                {
                    "correction_id": arc_corr_id,
                    "kind": "mapping",
                    "term": arc_canon,
                    "source_phrase": arc_source,
                    "canonical_phrase": arc_canon,
                    "rule_id": arc_rule_id,
                    "priority": 10_000 + arc_idx,
                    "eff_start": arc_es,
                    "eff_end": arc_ee,
                    "raw": dict(arc_raw),
                }
            )
            _add_term(arc_source)
            _add_term(arc_canon)
        else:
            arc_text = arc_plain or arc_canon or arc_source
            if not arc_text:
                raise ValueError("ARC_INVALID_CORRECTION_ITEM")
            arc_corrections.append(
                {
                    "correction_id": arc_corr_id,
                    "kind": "term",
                    "term": arc_text,
                    "source_phrase": "",
                    "canonical_phrase": arc_text,
                    "raw": dict(arc_raw),
                }
            )
            _add_term(arc_text)

    return arc_corrections, arc_rules, arc_extra_terms


def arc_authorize_reviewer(
    arc_grant: Optional[Dict[str, Any]],
    arc_user_id: Optional[str],
    arc_at: str,
) -> Dict[str, Any]:
    """复核入口账号权限判定：无授权记录时与在线检索一致地放行本地/匿名调用；

    存在授权记录时严格按左闭右开 ``[win_start, win_end)`` 校验，撤销与到期一律拒绝。
    """
    if not arc_user_id:
        return {"allowed": True, "reason_code": "ARC_REVIEWER_ANONYMOUS_ALLOWED", "user_id": ""}
    if arc_grant is None:
        return {"allowed": True, "reason_code": "ARC_REVIEWER_GRANT_ABSENT_ALLOWED", "user_id": arc_user_id}
    if bool(arc_grant.get("revoked", False)):
        raise CodeArticleReviewAccessError(
            ARC_ACCESS_ACCOUNT_REVOKED, arc_user_id, arc_at, arc_grant
        )
    arc_ws = str(arc_grant.get("win_start", ""))
    arc_we = str(arc_grant.get("win_end", ""))
    if arc_at < arc_ws:
        raise CodeArticleReviewAccessError(
            ARC_ACCESS_ACCOUNT_NOT_YET_VALID, arc_user_id, arc_at, arc_grant
        )
    if arc_at >= arc_we:
        raise CodeArticleReviewAccessError(
            ARC_ACCESS_ACCOUNT_EXPIRED, arc_user_id, arc_at, arc_grant
        )
    return {"allowed": True, "reason_code": "ARC_ACCOUNT_ACTIVE", "user_id": arc_user_id, "grant": dict(arc_grant)}


def _arc_article_snapshot(item: Optional[CodeArticleCatalogItem]) -> Dict[str, Any]:
    if item is None:
        return {}
    return {
        "article_id": item.article_id,
        "title": item.article_title,
        "spec_code": item.article_code,
        "code_discipline": item.code_discipline,
        "tags": list(item.arc_tags),
        "citation_weight": item.citation_weight,
        "base_score": item.arc_base_score,
        "window_start": item.arc_win_start,
        "window_end": item.arc_win_end,
    }


def _arc_restriction_evidence(
    arc_oid: str,
    arc_at: str,
    arc_rules: Sequence[CodeArticleRestrictionRule],
) -> Optional[Dict[str, Any]]:
    for arc_rule in sorted(arc_rules, key=lambda r: (r.arc_win_start, r.arc_block_reason)):
        if arc_rule.article_id != arc_oid:
            continue
        if arc_rule.arc_is_blocked and arc_rule.arc_win_start <= arc_at < arc_rule.arc_win_end:
            return {
                "article_id": arc_oid,
                "reason_code": arc_rule.arc_block_reason,
                "win_start": arc_rule.arc_win_start,
                "win_end": arc_rule.arc_win_end,
                "suspended": bool(arc_rule.arc_is_blocked),
                "active_at_review": True,
            }
    return None


def _arc_chinese_reason(verdict_code: str, reason_code: str, aid: str) -> str:
    if verdict_code == ARC_VERDICT_WITHDRAWN:
        if reason_code == "CODE_SUPERSEDED_ABOLISHED":
            return f"原引用 {aid} 所依据的规范已被废止规则（{reason_code}）锁定，复核撤下该条，不得继续沿用。"
        if reason_code == "ARC_OUTSIDE_EFFECTIVE_WINDOW":
            return f"原引用 {aid} 已超出规范条文有效窗口（{reason_code}），复核撤下该条并说明原因。"
        if reason_code == "ARC_ARTICLE_MISSING_FROM_CATALOG":
            return f"原引用 {aid} 已不在在线主目录中（{reason_code}），复核撤下该条。"
        return f"废止/停权规则更新使原引用 {aid} 失效（{reason_code}），复核撤下该条并说明原因。"
    if verdict_code == ARC_VERDICT_CARRY_FORWARD_DISPLACED:
        return (
            f"原引用 {aid} 对应的条文当前仍现行有效且被待审词试查召回，"
            "但被纠偏词找回的新增高分条文挤出本次榜单截断位；原回执引用仍可沿用，依据见 basis。"
        )
    if verdict_code == ARC_VERDICT_CARRY_FORWARD_NOT_RECALLED:
        return f"原引用 {aid} 对应的条文当前仍现行有效、未被废止锁拦截；本次试查未召回，但原回执引用仍可沿用。"
    return f"原引用 {aid} 对应的条文当前仍现行有效，且仍在待审词试查榜单内，可直接沿用。"


def arc_build_review_report(
    *,
    arc_report_id: str,
    arc_receipt: TraceReceipt,
    arc_user_id: Optional[str],
    arc_submitted_at: str,
    arc_evaluated_at: str,
    arc_corrections: Sequence[Dict[str, Any]],
    arc_pending_rules: Sequence[CodeArticleTermRule],
    arc_pending_terms: Sequence[str],
    arc_parsed_trial: Any,
    arc_trial_plan: CodeArticleRankingPlan,
    arc_trial_recall: CodeArticleRecallResult,
    arc_visibility: CodeArticleVisibilitySnapshot,
    arc_items: Sequence[CodeArticleCatalogItem],
    arc_restriction_rules: Sequence[CodeArticleRestrictionRule],
    arc_signal_bundle: CodeArticleSignalBundle,
    arc_live_editions: CodeArticleEditionVector,
    arc_lex_gen_before: int,
    arc_lex_gen_after: int,
    arc_active_rule_count: int,
    arc_zone: str,
    arc_limit: int,
    arc_access: Dict[str, Any],
) -> Dict[str, Any]:
    """执行新旧召回比对并产出可直接序列化/持久化的复核报告（含全部别名键）。"""
    arc_item_map = {it.article_id: it for it in arc_items}
    arc_block_map = {d.article_id: d for d in arc_visibility.arc_blocked}
    arc_visible_set = set(arc_visibility.arc_visible_ids)
    arc_hit_map = {h.article_id: h for h in arc_trial_recall.arc_hits}
    arc_signal_map = dict(arc_signal_bundle.arc_signals)

    arc_ranked_ids: List[str] = [e.article_id for e in arc_trial_plan.arc_entries]
    arc_ranked_index = {aid: idx + 1 for idx, aid in enumerate(arc_ranked_ids)}
    arc_ranked_score = {e.article_id: float(e.arc_score) for e in arc_trial_plan.arc_entries}
    arc_ranked_entry_map = {e.article_id: e for e in arc_trial_plan.arc_entries}
    arc_recall_ids: List[str] = [h.article_id for h in arc_trial_recall.arc_hits]
    arc_recall_index = {aid: idx + 1 for idx, aid in enumerate(arc_recall_ids)}

    arc_original_ids: List[str] = [str(aid) for aid in arc_receipt.arc_item_ids]
    arc_original_set = set(arc_original_ids)
    arc_trial_ranked_set = set(arc_ranked_ids)

    # 待审临时规则 id -> 纠偏词编号，用于把“找回”归因到具体待审词。
    arc_pending_rule_to_corr: Dict[str, str] = {}
    for arc_corr in arc_corrections:
        arc_rid = arc_corr.get("rule_id")
        if arc_rid:
            arc_pending_rule_to_corr[str(arc_rid)] = str(arc_corr.get("correction_id", ""))
    arc_fired_pending_corr: set[str] = set()
    for arc_span in getattr(arc_parsed_trial, "arc_spans", ()) or ():
        if arc_span.arc_rule_id in arc_pending_rule_to_corr:
            arc_fired_pending_corr.add(arc_pending_rule_to_corr[arc_span.arc_rule_id])

    arc_verdicts: List[Dict[str, Any]] = []
    for arc_orig_rank, arc_oid in enumerate(arc_original_ids, start=1):
        arc_item = arc_item_map.get(arc_oid)
        arc_block = arc_block_map.get(arc_oid)
        arc_rest_ev = _arc_restriction_evidence(arc_oid, arc_evaluated_at, arc_restriction_rules)
        arc_gate_basis: Dict[str, Any] = {
            "visible_at_review": arc_oid in arc_visible_set,
            "block_decision": arc_block.serialize_arc_decision() if arc_block is not None else None,
            "restriction_rule": arc_rest_ev,
            "article_window": {
                "win_start": arc_item.arc_win_start if arc_item else "",
                "win_end": arc_item.arc_win_end if arc_item else "",
            } if arc_item is not None else None,
            "evaluated_at": arc_evaluated_at,
        }

        if arc_block is not None or arc_item is None or arc_oid not in arc_visible_set:
            if arc_block is not None:
                arc_reason_code = arc_block.arc_block_reason
            elif arc_item is None:
                arc_reason_code = "ARC_ARTICLE_MISSING_FROM_CATALOG"
            else:
                arc_reason_code = "ARC_NOT_VISIBLE_AT_REVIEW"
            arc_verdict_code = ARC_VERDICT_WITHDRAWN
            arc_reusable = False
            arc_basis: Dict[str, Any] = {"gate": arc_gate_basis}
            arc_trial_brief = None
        else:
            arc_reusable = True
            arc_rrank = arc_ranked_index.get(arc_oid)
            arc_rrecrank = arc_recall_index.get(arc_oid)
            arc_hit = arc_hit_map.get(arc_oid)
            arc_sig = arc_signal_map.get(arc_oid)
            arc_trial_brief = {
                "trial_rank_in_ranking": arc_rrank,
                "trial_recall_rank": arc_rrecrank,
                "trial_final_score": round(arc_ranked_score[arc_oid], 6) if arc_oid in arc_ranked_score else None,
                "trial_rrf_score": round(arc_hit.arc_rrf, 6) if arc_hit is not None else None,
                "matched_terms": list(arc_hit.arc_matched) if arc_hit is not None else [],
                "relaxation_tier": arc_hit.arc_tier if arc_hit is not None else None,
                "signal_source": arc_sig.arc_src_kind if arc_sig is not None else "",
                "signal_fallback_reason": arc_sig.arc_fb_reason if arc_sig is not None else "",
            }
            if arc_rrank is not None:
                arc_verdict_code = ARC_VERDICT_CARRY_FORWARD_LISTED
                arc_reason_code = "ARC_ORIGINAL_CITATION_STILL_CURRENT"
                arc_basis = {"gate": arc_gate_basis, "trial": arc_trial_brief}
            elif arc_rrecrank is not None:
                arc_verdict_code = ARC_VERDICT_CARRY_FORWARD_DISPLACED
                arc_reason_code = "ARC_CROWDED_OUT_OF_RANKING"
                arc_crowders: List[Dict[str, Any]] = []
                for arc_pos, arc_new_id in enumerate(arc_ranked_ids, start=1):
                    arc_crowder_entry = arc_ranked_entry_map.get(arc_new_id)
                    arc_crowders.append(
                        {
                            "article_id": arc_new_id,
                            "title": arc_crowder_entry.article_title if arc_crowder_entry else (arc_item_map.get(arc_new_id).article_title if arc_item_map.get(arc_new_id) else ""),
                            "trial_rank": arc_pos,
                            "final_score": round(float(arc_ranked_score.get(arc_new_id, 0.0)), 6),
                            "is_newly_recovered": arc_new_id not in arc_original_set,
                            "decision_reason": arc_crowder_entry.arc_dec_reason if arc_crowder_entry else "",
                        }
                    )
                arc_basis = {
                    "gate": arc_gate_basis,
                    "trial": arc_trial_brief,
                    "cutoff_limit": arc_limit,
                    "crowded_by": arc_crowders,
                    "newcomer_ids": [c["article_id"] for c in arc_crowders if c["is_newly_recovered"]],
                }
            else:
                arc_verdict_code = ARC_VERDICT_CARRY_FORWARD_NOT_RECALLED
                arc_reason_code = "ARC_ORIGINAL_CITATION_NOT_IN_TRIAL_RECALL"
                arc_basis = {"gate": arc_gate_basis, "trial": arc_trial_brief}

        arc_reason_text = _arc_chinese_reason(arc_verdict_code, arc_reason_code, arc_oid)
        arc_verdict = {
            "article_id": arc_oid,
            "article": _arc_article_snapshot(arc_item),
            "title": arc_item.article_title if arc_item is not None else "",
            "spec_code": arc_item.article_code if arc_item is not None else "",
            "code_discipline": arc_item.code_discipline if arc_item is not None else "",
            "original_rank": arc_orig_rank,
            "verdict": arc_verdict_code,
            "verdict_code": arc_verdict_code,
            "disposition": ARC_DISPOSITION_ALIASES[arc_verdict_code],
            "classification": "withdrawn" if not arc_reusable else "reusable",
            "status": "withdrawn" if not arc_reusable else "carry_forward",
            "reusable": arc_reusable,
            "still_usable": arc_reusable,
            "can_continue_citation": arc_reusable,
            "can_cite": arc_reusable,
            "reason_code": arc_reason_code,
            "reason": arc_reason_text,
            "detail": arc_reason_text,
            "basis": arc_basis,
            "trial": arc_trial_brief,
        }
        if arc_verdict_code == ARC_VERDICT_CARRY_FORWARD_DISPLACED:
            arc_verdict["crowded_out_by"] = arc_basis["crowded_by"]
        arc_verdicts.append(arc_verdict)

    arc_carry_forward = [v for v in arc_verdicts if v["reusable"]]
    arc_withdrawn = [v for v in arc_verdicts if not v["reusable"]]
    arc_displaced = [v for v in arc_verdicts if v["verdict"] == ARC_VERDICT_CARRY_FORWARD_DISPLACED]
    arc_listed = [v for v in arc_verdicts if v["verdict"] == ARC_VERDICT_CARRY_FORWARD_LISTED]
    arc_not_recalled = [v for v in arc_verdicts if v["verdict"] == ARC_VERDICT_CARRY_FORWARD_NOT_RECALLED]

    # 新词找回的漏检条文：进入本次试查榜单但不在原回执引用集合中。
    arc_recovered: List[Dict[str, Any]] = []
    for arc_pos, arc_rid in enumerate(arc_ranked_ids, start=1):
        if arc_rid in arc_original_set:
            continue
        arc_hit = arc_hit_map.get(arc_rid)
        arc_entry = arc_ranked_entry_map.get(arc_rid)
        arc_item = arc_item_map.get(arc_rid)
        arc_trigger_corr = sorted(
            {
                str(c.get("correction_id"))
                for c in arc_corrections
                if c.get("correction_id") in arc_fired_pending_corr
            }
        )
        arc_trigger_terms: List[str] = []
        for arc_corr in arc_corrections:
            arc_surfaces = [
                str(arc_corr.get("term", "")),
                str(arc_corr.get("source_phrase", "")),
                str(arc_corr.get("canonical_phrase", "")),
            ]
            for arc_surf in arc_surfaces:
                if not arc_surf:
                    continue
                if arc_hit is not None and any(arc_surf in mt or mt in arc_surf for mt in arc_hit.arc_matched):
                    if arc_surf not in arc_trigger_terms:
                        arc_trigger_terms.append(arc_surf)
        arc_recovered.append(
            {
                "article_id": arc_rid,
                "article": _arc_article_snapshot(arc_item),
                "title": arc_entry.article_title if arc_entry is not None else (arc_item.article_title if arc_item else ""),
                "spec_code": arc_item.article_code if arc_item is not None else "",
                "code_discipline": arc_entry.code_discipline if arc_entry is not None else (arc_item.code_discipline if arc_item else ""),
                "trial_rank": arc_pos,
                "final_score": round(float(arc_entry.arc_score), 6) if arc_entry is not None else None,
                "rrf_score": round(arc_hit.arc_rrf, 6) if arc_hit is not None else None,
                "matched_terms": list(arc_hit.arc_matched) if arc_hit is not None else [],
                "decision_reason": arc_entry.arc_dec_reason if arc_entry is not None else "",
                "triggered_correction_ids": arc_trigger_corr,
                "trigger_terms": arc_trigger_terms or list(arc_pending_terms),
                "basis": (
                    f"待审纠偏词参与本次试查后新召回并进入榜单第 {arc_pos} 位"
                    "（原回执引用集合中无该条），属于新词找回的漏检条文。"
                ),
            }
        )

    arc_only_original = [aid for aid in arc_original_ids if aid not in arc_trial_ranked_set]
    arc_only_trial = [aid for aid in arc_ranked_ids if aid not in arc_original_set]
    arc_diverged = bool(set(arc_original_ids) ^ arc_trial_ranked_set)
    arc_recall_diverged = bool(set(arc_original_ids) ^ set(arc_recall_ids))

    arc_usable_citations = [
        {
            "article_id": v["article_id"],
            "title": v["title"],
            "spec_code": v["spec_code"],
            "code_discipline": v["code_discipline"],
            "original_rank": v["original_rank"],
            "verdict": v["verdict"],
            "disposition": v["disposition"],
            "reason_code": v["reason_code"],
            "reason": v["reason"],
            "basis": v["basis"],
        }
        for v in arc_carry_forward
    ]
    arc_withdrawn_citations = [
        {
            "article_id": v["article_id"],
            "title": v["title"],
            "spec_code": v["spec_code"],
            "code_discipline": v["code_discipline"],
            "original_rank": v["original_rank"],
            "reason_code": v["reason_code"],
            "reason": v["reason"],
            "basis": v["basis"],
        }
        for v in arc_withdrawn
    ]

    arc_live_ed_dict = arc_live_editions.serialize_arc_editions()
    arc_bound_ed_dict = arc_receipt.arc_editions.serialize_arc_editions()
    arc_stale_slots = [
        sl for sl in ("lexicon", "catalog", "restriction", "telemetry")
        if arc_bound_ed_dict.get(sl) != arc_live_ed_dict.get(sl)
    ]

    arc_report: Dict[str, Any] = {
        "review_id": arc_report_id,
        "review_type": "receipt_correction_recheck",
        "kind": "citation_review",
        "status": "ARC_REVIEW_COMPLETED",
        "outcome_code": arc_trial_plan.arc_outcome_code,
        "receipt_id": arc_receipt.arc_receipt_id,
        "receipt_query_text": arc_receipt.arc_query_text,
        "query_text": arc_receipt.arc_query_text,
        "issued_at": arc_receipt.arc_issued_at,
        "submitted_at": arc_submitted_at,
        "evaluated_at": arc_evaluated_at,
        "user_id": arc_user_id,
        "actor": arc_user_id,
        "permission": arc_access,
        "pending_only": True,
        "trial_only": True,
        "lexicon": {
            "active_generation_before": arc_lex_gen_before,
            "active_generation_after": arc_lex_gen_after,
            "generation_unchanged": arc_lex_gen_before == arc_lex_gen_after,
            "active_rule_count": arc_active_rule_count,
            "pending_rule_count": len(arc_pending_rules),
            "pending_rule_ids": [r.arc_rule_id for r in arc_pending_rules],
            "written_to_active_lexicon": False,
            "online_search_uses_active_lexicon": True,
        },
        "corrections": arc_corrections,
        "pending_corrections": arc_corrections,
        "pending_terms": list(arc_pending_terms),
        "trial": {
            "zone": arc_zone,
            "limit": arc_limit,
            "outcome_code": arc_trial_plan.arc_outcome_code,
            "query_analysis": arc_parsed_trial.serialize_arc_query(),
            "recall": arc_trial_recall.serialize_arc_recall(),
            "ranking": arc_trial_plan.serialize_arc_plan(),
            "matched_articles": arc_trial_plan.serialize_arc_plan()["matched_articles"],
            "ranked_ids": arc_ranked_ids,
            "recall_ids": arc_recall_ids,
        },
        "trial_ranking": arc_trial_plan.serialize_arc_plan(),
        "original_citations": [
            {
                "article_id": aid,
                "rank": idx + 1,
                **_arc_article_snapshot(arc_item_map.get(aid)),
            }
            for idx, aid in enumerate(arc_original_ids)
        ],
        "original_citation_ids": arc_original_ids,
        "old_citation_ids": arc_original_ids,
        "old_recall_ids": arc_original_ids,
        "diverged": arc_diverged,
        "recall_diverged": arc_recall_diverged,
        "recall_set_diverged": arc_recall_diverged,
        "set_diff": {
            "only_in_original": arc_only_original,
            "only_in_trial_ranking": arc_only_trial,
        },
        "verdicts": arc_verdicts,
        "citation_verdicts": arc_verdicts,
        "carry_forward": arc_carry_forward,
        "reusable_citations": arc_usable_citations,
        "usable_articles": arc_usable_citations,
        "retained": [v["article_id"] for v in arc_carry_forward],
        "carry_forward_ids": [v["article_id"] for v in arc_carry_forward],
        "still_listed_ids": [v["article_id"] for v in arc_listed],
        "crowded_out": arc_displaced,
        "displaced": arc_displaced,
        "displaced_ids": [v["article_id"] for v in arc_displaced],
        "not_recalled_ids": [v["article_id"] for v in arc_not_recalled],
        "withdrawn": arc_withdrawn,
        "withdrawn_citations": arc_withdrawn_citations,
        "removed": [v["article_id"] for v in arc_withdrawn],
        "withdrawn_ids": [v["article_id"] for v in arc_withdrawn],
        "revoked_ids": [v["article_id"] for v in arc_withdrawn],
        "recovered": arc_recovered,
        "newly_recalled": arc_recovered,
        "recovered_ids": [r["article_id"] for r in arc_recovered],
        "newcomer_ids": [r["article_id"] for r in arc_recovered],
        "summary": {
            "original_count": len(arc_original_ids),
            "carry_forward_count": len(arc_carry_forward),
            "still_listed_count": len(arc_listed),
            "displaced_count": len(arc_displaced),
            "not_recalled_count": len(arc_not_recalled),
            "withdrawn_count": len(arc_withdrawn),
            "recovered_count": len(arc_recovered),
            "diverged": arc_diverged,
            "recall_diverged": arc_recall_diverged,
        },
        "editions": arc_live_ed_dict,
        "live_editions": arc_live_ed_dict,
        "receipt_bound_editions": arc_bound_ed_dict,
        "receipt_stale_slots": arc_stale_slots,
    }
    return arc_report
