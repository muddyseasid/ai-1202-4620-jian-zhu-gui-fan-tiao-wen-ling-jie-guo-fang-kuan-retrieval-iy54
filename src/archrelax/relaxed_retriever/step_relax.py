import math
import re
from typing import Dict, List, Sequence, Tuple

from archrelax.codebook_store.contracts import CodeArticleCatalogItem
from archrelax.relaxed_retriever.contracts import CodeArticleRecallHit, CodeArticleRecallResult

_ARC_DOC_TOK_RE = re.compile(r"[0-9a-zA-Z\u4e00-\u9fff]+")


def arc_doc_tokens(norm_clause: CodeArticleCatalogItem) -> List[str]:
    arc_pass = str(norm_clause.arc_meta.get("passage", ""))
    arc_comb = f"{norm_clause.article_title} {norm_clause.article_code} {' '.join(norm_clause.arc_tags)} {arc_pass}".lower()
    arc_base = _ARC_DOC_TOK_RE.findall(arc_comb)
    arc_pcs = list(arc_base)
    for arc_tk in arc_base:
        if any("\u4e00" <= ch <= "\u9fff" for ch in arc_tk) and len(arc_tk) >= 2:
            for arc_bi in range(len(arc_tk) - 1):
                arc_pcs.append(arc_tk[arc_bi:arc_bi + 2])
    return arc_pcs


def arc_query_subterms(arc_terms: Sequence[str]) -> List[str]:
    arc_out: List[str] = []
    arc_seen = set()
    for arc_tm in arc_terms:
        arc_cl = arc_tm.lower().strip()
        if arc_cl and arc_cl not in arc_seen:
            arc_seen.add(arc_cl)
            arc_out.append(arc_cl)
        if any("\u4e00" <= ch <= "\u9fff" for ch in arc_cl) and len(arc_cl) >= 2:
            for arc_bi in range(len(arc_cl) - 1):
                arc_bg = arc_cl[arc_bi:arc_bi + 2]
                if arc_bg not in arc_seen:
                    arc_seen.add(arc_bg)
                    arc_out.append(arc_bg)
    return arc_out


def arc_bm25_scores(
    norm_clauses: Sequence[CodeArticleCatalogItem],
    arc_qterms: Sequence[str],
    arc_bscale: float = 1.0,
) -> Tuple[Dict[str, float], Dict[str, Tuple[str, ...]]]:
    arc_ndocs = len(norm_clauses)
    if arc_ndocs == 0:
        return {}, {}
    arc_exp_q = arc_query_subterms(arc_qterms)
    arc_tok_map = {it.article_id: arc_doc_tokens(it) for it in norm_clauses}
    arc_avg = sum(len(t) for t in arc_tok_map.values()) / float(arc_ndocs)
    if arc_avg <= 0.0:
        return {}, {}
    arc_df: Dict[str, int] = {}
    for arc_tlist in arc_tok_map.values():
        for arc_ut in set(arc_tlist):
            arc_df[arc_ut] = arc_df.get(arc_ut, 0) + 1

    arc_scores: Dict[str, float] = {}
    arc_m_map: Dict[str, Tuple[str, ...]] = {}
    for norm_clause in norm_clauses:
        arc_dtoks = arc_tok_map[norm_clause.article_id]
        arc_dlen = len(arc_dtoks)
        arc_tf: Dict[str, int] = {}
        for arc_t in arc_dtoks:
            arc_tf[arc_t] = arc_tf.get(arc_t, 0) + 1
        arc_tot = 0.0
        arc_matched: List[str] = []
        arc_blob = f"{norm_clause.article_title} {norm_clause.article_code} {' '.join(norm_clause.arc_tags)} {norm_clause.arc_meta.get('passage', '')}".lower()
        for arc_qt in arc_exp_q:
            arc_fr = arc_tf.get(arc_qt, 0)
            if arc_fr == 0 and arc_qt in arc_blob:
                arc_fr = 1
            if arc_fr > 0:
                arc_matched.append(arc_qt)
                arc_dfv = arc_df.get(arc_qt, 1)
                arc_idf = math.log(1.0 + (arc_ndocs - arc_dfv + 0.5) / (arc_dfv + 0.5))
                arc_den = arc_fr + 1.5 * (0.25 + 0.75 * (arc_dlen / arc_avg))
                arc_tot += arc_idf * (arc_fr * 2.5) / arc_den
        if arc_tot > 0.0:
            arc_scores[norm_clause.article_id] = arc_tot * arc_bscale
            arc_m_map[norm_clause.article_id] = tuple(sorted(set(arc_matched)))
    return arc_scores, arc_m_map


def arc_secondary_channel_score(
    norm_clause: CodeArticleCatalogItem,
    arc_qterms: Sequence[str],
    arc_tzone: str,
    arc_sscale: float = 1.0,
) -> Tuple[float, str]:
    arc_cl = norm_clause.article_code.lower()
    arc_tt = " ".join(norm_clause.arc_tags).lower()
    arc_ph = 0.50 if any(t and (t in arc_cl or arc_cl.startswith(t)) for t in arc_qterms) else 0.0
    arc_th = sum(1 for t in arc_qterms if t and t in arc_tt)
    arc_co = arc_th / float(max(1, len(arc_qterms)))
    arc_zb = 0.35 if (arc_tzone and norm_clause.code_discipline == arc_tzone) else 0.0
    return (arc_ph + 0.5 * arc_co + arc_zb) * arc_sscale, "arc_relaxation_channel"


def arc_ips_weight(arc_exp_pos: int) -> float:
    arc_p = max(1, int(arc_exp_pos))
    arc_prop = 1.0 / math.log2(arc_p + 1.0)
    return min(2.0, 1.0 / arc_prop)


def _arc_dual_pass(
    arc_vis_items: Sequence[CodeArticleCatalogItem],
    arc_qterms: Sequence[str],
    arc_tzone: str,
    arc_bscale: float,
    arc_sscale: float,
    arc_tier: int,
) -> List[CodeArticleRecallHit]:
    arc_pool = [it for it in arc_vis_items if not arc_tzone or it.code_discipline == arc_tzone]
    if not arc_pool:
        return []
    arc_bmap, arc_mmap = arc_bm25_scores(arc_pool, arc_qterms, arc_bscale=arc_bscale)
    if not arc_bmap:
        return []
    arc_smap: Dict[str, float] = {}
    arc_nmap: Dict[str, str] = {}
    for norm_clause in arc_pool:
        if norm_clause.article_id in arc_bmap:
            arc_sv, arc_nt = arc_secondary_channel_score(norm_clause, arc_qterms, arc_tzone, arc_sscale=arc_sscale)
            arc_smap[norm_clause.article_id] = arc_sv
            arc_nmap[norm_clause.article_id] = arc_nt

    arc_bord = sorted(arc_bmap, key=lambda iid: (-arc_bmap[iid], iid))
    arc_sord = sorted(arc_smap, key=lambda iid: (-arc_smap[iid], iid))
    arc_brk = {iid: idx + 1 for idx, iid in enumerate(arc_bord)}
    arc_srk = {iid: idx + 1 for idx, iid in enumerate(arc_sord)}
    arc_imap = {it.article_id: it for it in arc_pool}

    arc_out: List[CodeArticleRecallHit] = []
    for arc_iid in arc_bord:
        arc_ra = arc_brk[arc_iid]
        arc_rb = arc_srk.get(arc_iid, len(arc_sord) + 1)
        arc_rrf = (1.0 / (60.0 + arc_ra)) + (1.0 / (60.0 + arc_rb))
        arc_iw = arc_ips_weight(arc_imap[arc_iid].article_exp_pos)
        arc_out.append(
            CodeArticleRecallHit(
                article_id=arc_iid,
                arc_bm25=arc_bmap[arc_iid],
                arc_sec_raw=arc_smap.get(arc_iid, 0.0),
                arc_rrf=arc_rrf * (0.85 + 0.15 * arc_iw),
                arc_ips=arc_iw,
                arc_matched=arc_mmap.get(arc_iid, ()),
                arc_ch_note=arc_nmap.get(arc_iid, "arc_rrf"),
                arc_tier=arc_tier,
            )
        )
    arc_out.sort(key=lambda h: (-h.arc_rrf, h.article_id))
    return arc_out


def arc_execute_recall(
    arc_vis_items: Sequence[CodeArticleCatalogItem],
    arc_qterms: Sequence[str],
    arc_tzone: str = "",
    arc_all_masked: bool = False,
    arc_mreason: str = "",
    arc_bscale: float = 1.0,
    arc_sscale: float = 1.0,
) -> CodeArticleRecallResult:
    if arc_all_masked:
        return CodeArticleRecallResult(
            arc_status=arc_mreason or "ARC_ALL_MASKED",
            arc_tier_used=0,
            arc_trace=("arc:all_candidates_masked",),
            arc_hits=(),
        )
    if not arc_vis_items:
        return CodeArticleRecallResult(
            arc_status="ARC_CORPUS_EMPTY",
            arc_tier_used=0,
            arc_trace=("arc:visible_corpus_empty",),
            arc_hits=(),
        )
    arc_trc: List[str] = ["arc:tier0_strict_visible_recall"]
    arc_rhits = _arc_dual_pass(arc_vis_items, arc_qterms, arc_tzone, arc_bscale, arc_sscale, arc_tier=0)

    if not arc_rhits and arc_tzone:
        arc_trc.append("arc:tier1_relax_optional_zone")
        arc_rhits = _arc_dual_pass(arc_vis_items, arc_qterms, "", arc_bscale, arc_sscale, arc_tier=1)
    if not arc_rhits and len(arc_qterms) > 1:
        arc_trc.append("arc:tier2_relax_core_token")
        for arc_ctok in arc_qterms:
            arc_shits = _arc_dual_pass(arc_vis_items, [arc_ctok], "", arc_bscale, arc_sscale, arc_tier=2)
            if arc_shits:
                arc_rhits = arc_shits
                break

    if not arc_rhits:
        arc_trc.append("arc:zero_relevant_hits")
        return CodeArticleRecallResult(
            arc_status="ARC_ZERO_RELEVANT_HITS",
            arc_tier_used=0,
            arc_trace=tuple(arc_trc),
            arc_hits=(),
        )
    arc_tu = arc_rhits[0].arc_tier
    arc_code = "ARC_RELAXED_OK" if arc_tu > 0 else "ARC_OK"
    return CodeArticleRecallResult(
        arc_status=arc_code,
        arc_tier_used=arc_tu,
        arc_trace=tuple(arc_trc),
        arc_hits=tuple(arc_rhits),
    )
