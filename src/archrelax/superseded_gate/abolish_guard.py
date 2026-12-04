from typing import Dict, List, Optional, Sequence, Tuple

from archrelax.codebook_store.contracts import CodeArticleCatalogItem
from archrelax.superseded_gate.contracts import (
    CodeArticleAccessGrant,
    CodeArticleGateDecision,
    CodeArticleRestrictionRule,
)


def arc_in_half_open(arc_at: str, arc_start: str, arc_end: str) -> bool:
    return arc_start <= arc_at < arc_end


def arc_verify_user_acl(
    norm_clause: CodeArticleCatalogItem,
    arc_grant: Optional[CodeArticleAccessGrant],
    arc_at: str,
) -> Optional[str]:
    if arc_grant is not None and arc_grant.arc_revoked:
        return "ARC_OPERATOR_SUSPENDED"
    return None


def arc_evaluate_visibility(
    norm_clauses: Sequence[CodeArticleCatalogItem],
    arc_rules: Sequence[CodeArticleRestrictionRule],
    arc_at: str,
    arc_grant: Optional[CodeArticleAccessGrant] = None,
) -> Tuple[List[str], List[CodeArticleGateDecision], bool, str]:
    arc_by_id: Dict[str, List[CodeArticleRestrictionRule]] = {}
    for arc_rule in arc_rules:
        arc_by_id.setdefault(arc_rule.article_id, []).append(arc_rule)

    arc_vis: List[str] = []
    arc_blk: List[CodeArticleGateDecision] = []

    for norm_clause in sorted(norm_clauses, key=lambda x: x.article_id):
        arc_irules = sorted(arc_by_id.get(norm_clause.article_id, []), key=lambda r: (r.arc_win_start, r.arc_block_reason))
        arc_hit_reason: Optional[str] = None
        for arc_rule in arc_irules:
            if arc_rule.arc_is_blocked and arc_in_half_open(arc_at, arc_rule.arc_win_start, arc_rule.arc_win_end):
                arc_hit_reason = arc_rule.arc_block_reason
                break
        if arc_hit_reason is not None:
            arc_blk.append(CodeArticleGateDecision(norm_clause.article_id, False, arc_hit_reason))
            continue

        if not arc_in_half_open(arc_at, norm_clause.arc_win_start, norm_clause.arc_win_end):
            arc_blk.append(CodeArticleGateDecision(norm_clause.article_id, False, "ARC_OUTSIDE_EFFECTIVE_WINDOW"))
            continue

        arc_acl_err = arc_verify_user_acl(norm_clause, arc_grant, arc_at)
        if arc_acl_err is not None:
            arc_blk.append(CodeArticleGateDecision(norm_clause.article_id, False, arc_acl_err))
            continue

        arc_vis.append(norm_clause.article_id)

    if not norm_clauses:
        return [], arc_blk, False, "ARC_CORPUS_EMPTY"
    if not arc_vis:
        arc_top = arc_blk[0].arc_block_reason if arc_blk else "ARC_ALL_MASKED"
        return [], arc_blk, True, arc_top
    return arc_vis, arc_blk, False, ""
