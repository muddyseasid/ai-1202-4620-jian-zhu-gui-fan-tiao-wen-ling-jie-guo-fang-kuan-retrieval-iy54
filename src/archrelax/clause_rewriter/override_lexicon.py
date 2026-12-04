import re
import unicodedata
from typing import Dict, List, Sequence, Tuple

from archrelax.clause_rewriter.contracts import (
    CodeArticleOverlapWarning,
    CodeArticleTermRule,
    CodeArticleTokenSpan,
)

_ARC_TOKEN_RE = re.compile(r"[0-9a-zA-Z\u4e00-\u9fff][0-9a-zA-Z\u4e00-\u9fff._/-]*")


def arc_project_nfkc_offsets(article_query: str) -> Tuple[List[Tuple[int, int]], str, List[str]]:
    arc_spans: List[Tuple[int, int]] = []
    arc_chars: List[str] = []
    arc_pos = 0
    arc_len = len(article_query)
    while arc_pos < arc_len:
        arc_end = arc_pos + 1
        while arc_end < arc_len and unicodedata.combining(article_query[arc_end]):
            arc_end += 1
        arc_cluster = article_query[arc_pos:arc_end]
        arc_nfkc = unicodedata.normalize("NFKC", arc_cluster)
        arc_bare = "".join(ch for ch in arc_nfkc if not unicodedata.combining(ch))
        arc_low = arc_bare.lower()
        for arc_ch in arc_low:
            arc_chars.append(arc_ch)
            arc_spans.append((arc_pos, arc_end))
        arc_pos = arc_end
    return arc_spans, "".join(arc_chars), arc_chars


def arc_detect_rule_overlaps(arc_rules: Sequence[CodeArticleTermRule]) -> List[CodeArticleOverlapWarning]:
    arc_grouped: Dict[str, List[CodeArticleTermRule]] = {}
    for arc_rule in arc_rules:
        _, arc_k, _ = arc_project_nfkc_offsets(arc_rule.arc_alias_src)
        arc_grouped.setdefault(arc_k.strip(), []).append(arc_rule)
    arc_warns: List[CodeArticleOverlapWarning] = []
    for arc_src in sorted(arc_grouped):
        arc_ord = sorted(arc_grouped[arc_src], key=lambda r: (r.arc_eff_start, r.arc_eff_end, r.arc_rule_id))
        for arc_i in range(len(arc_ord)):
            arc_l = arc_ord[arc_i]
            for arc_j in range(arc_i + 1, len(arc_ord)):
                arc_r = arc_ord[arc_j]
                if arc_r.arc_eff_start < arc_l.arc_eff_end and arc_l.arc_eff_start < arc_r.arc_eff_end:
                    if arc_l.arc_canon_dst != arc_r.arc_canon_dst:
                        arc_warns.append(
                            CodeArticleOverlapWarning(
                                arc_alias_src=arc_src,
                                arc_first_rule=arc_l.arc_rule_id,
                                arc_second_rule=arc_r.arc_rule_id,
                                arc_ov_start=max(arc_l.arc_eff_start, arc_r.arc_eff_start),
                                arc_ov_end=min(arc_l.arc_eff_end, arc_r.arc_eff_end),
                            )
                        )
    return arc_warns


def arc_build_equivalence_classes(arc_rules: Sequence[CodeArticleTermRule]) -> Dict[str, Tuple[str, ...]]:
    arc_parent: Dict[str, str] = {}

    def arc_find(arc_node: str) -> str:
        while arc_parent[arc_node] != arc_node:
            arc_parent[arc_node] = arc_parent[arc_parent[arc_node]]
            arc_node = arc_parent[arc_node]
        return arc_node

    def arc_unite(arc_a: str, arc_b: str) -> None:
        arc_parent.setdefault(arc_a, arc_a)
        arc_parent.setdefault(arc_b, arc_b)
        arc_ra, arc_rb = arc_find(arc_a), arc_find(arc_b)
        if arc_ra != arc_rb:
            if arc_ra < arc_rb:
                arc_parent[arc_rb] = arc_ra
            else:
                arc_parent[arc_ra] = arc_rb

    for arc_rule in sorted(arc_rules, key=lambda r: r.arc_rule_id):
        _, arc_sn, _ = arc_project_nfkc_offsets(arc_rule.arc_alias_src)
        _, arc_cn, _ = arc_project_nfkc_offsets(arc_rule.arc_canon_dst)
        arc_sc, arc_cc = arc_sn.strip(), arc_cn.strip()
        if arc_sc and arc_cc:
            arc_unite(arc_sc, arc_cc)
            if arc_rule.arc_equiv_grp:
                arc_unite(arc_rule.arc_equiv_grp.lower(), arc_cc)

    arc_buckets: Dict[str, List[str]] = {}
    for arc_node in sorted(arc_parent):
        arc_buckets.setdefault(arc_find(arc_node), []).append(arc_node)
    arc_classes: Dict[str, Tuple[str, ...]] = {}
    for arc_members in arc_buckets.values():
        arc_sorted_m = tuple(sorted(set(arc_members)))
        arc_classes[arc_sorted_m[0]] = arc_sorted_m
    return arc_classes


def arc_select_best_rules(arc_rules: Sequence[CodeArticleTermRule], arc_at: str) -> Dict[str, CodeArticleTermRule]:
    arc_active: Dict[str, List[CodeArticleTermRule]] = {}
    for arc_rule in arc_rules:
        if arc_rule.arc_eff_start <= arc_at < arc_rule.arc_eff_end:
            _, arc_ns, _ = arc_project_nfkc_offsets(arc_rule.arc_alias_src)
            arc_key = arc_ns.strip()
            if arc_key:
                arc_active.setdefault(arc_key, []).append(arc_rule)
    arc_chosen: Dict[str, CodeArticleTermRule] = {}
    for arc_key, arc_cands in arc_active.items():
        arc_ranked = sorted(arc_cands, key=lambda r: (-r.arc_rule_prio, r.arc_rule_id))
        arc_chosen[arc_key] = arc_ranked[0]
    return arc_chosen


def arc_rewrite_with_spans(
    article_query: str,
    arc_active_map: Dict[str, CodeArticleTermRule],
) -> Tuple[str, str, List[CodeArticleTokenSpan], List[str]]:
    arc_cspans, arc_norm_txt, _ = arc_project_nfkc_offsets(article_query)
    arc_tok_spans: List[CodeArticleTokenSpan] = []
    arc_parts: List[str] = []
    arc_exp: List[str] = []
    arc_seen = set()

    for arc_m in _ARC_TOKEN_RE.finditer(arc_norm_txt):
        arc_ns, arc_ne = arc_m.start(), arc_m.end()
        if arc_ns >= len(arc_cspans) or arc_ne - 1 >= len(arc_cspans):
            continue
        arc_os = arc_cspans[arc_ns][0]
        arc_oe = arc_cspans[arc_ne - 1][1]
        arc_surf = article_query[arc_os:arc_oe]
        arc_tn = arc_m.group(0)
        arc_hit_rule = arc_active_map.get(arc_tn)
        if arc_hit_rule is None:
            for arc_sk in sorted(arc_active_map, key=lambda k: (-len(k), k)):
                if arc_sk in arc_tn:
                    arc_hit_rule = arc_active_map[arc_sk]
                    break
        if arc_hit_rule is not None:
            _, arc_cn, _ = arc_project_nfkc_offsets(arc_hit_rule.arc_canon_dst)
            arc_rw = arc_cn.strip()
            arc_rid = arc_hit_rule.arc_rule_id
        else:
            arc_rw = arc_tn
            arc_rid = ""
        arc_tok_spans.append(
            CodeArticleTokenSpan(
                arc_surface=arc_surf,
                arc_normalized=arc_tn,
                arc_orig_start=arc_os,
                arc_orig_end=arc_oe,
                arc_rewritten=arc_rw,
                arc_rule_id=arc_rid,
            )
        )
        arc_parts.append(arc_rw)
        for arc_w in arc_rw.split():
            if arc_w and arc_w not in arc_seen:
                arc_seen.add(arc_w)
                arc_exp.append(arc_w)
        if arc_tn and arc_tn not in arc_seen:
            arc_seen.add(arc_tn)
            arc_exp.append(arc_tn)

    return arc_norm_txt, " ".join(arc_parts), arc_tok_spans, arc_exp


def arc_merge_dialog_context(arc_cur_terms: List[str], arc_history: List[str]) -> Tuple[str, ...]:
    arc_extra: List[str] = []
    for arc_hint in arc_history[:2]:
        arc_clean = arc_hint.strip()
        if arc_clean and arc_clean not in arc_cur_terms:
            arc_extra.append(arc_clean)
    return tuple(arc_extra)

