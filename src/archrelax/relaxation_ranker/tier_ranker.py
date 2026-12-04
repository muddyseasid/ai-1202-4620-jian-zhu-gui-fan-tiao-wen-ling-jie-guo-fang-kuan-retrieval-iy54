import hashlib
import math
from typing import Dict, List, Sequence, Tuple

from archrelax.codebook_store.contracts import CodeArticleCatalogItem
from archrelax.relaxed_retriever.contracts import CodeArticleRecallHit
from archrelax.citation_metrics.contracts import CodeArticleResolvedSignal
from archrelax.relaxation_ranker.contracts import CodeArticleRankedEntry


def arc_stable_softmax(arc_logits: Sequence[float], arc_temp: float = 1.0) -> List[float]:
    if not arc_logits:
        return []
    arc_t = max(1e-6, float(arc_temp))
    arc_sc = [float(x) / arc_t for x in arc_logits]
    arc_pk = max(arc_sc)
    arc_ex = [math.exp(x - arc_pk) for x in arc_sc]
    arc_dn = sum(arc_ex)
    if arc_dn <= 0.0:
        return [1.0 / len(arc_logits) for _ in arc_logits]
    return [v / arc_dn for v in arc_ex]


def arc_select_entries(
    arc_hits: Sequence[CodeArticleRecallHit],
    arc_imap: Dict[str, CodeArticleCatalogItem],
    arc_smap: Dict[str, CodeArticleResolvedSignal],
    arc_limit: int,
) -> List[CodeArticleRankedEntry]:
    arc_sc: List[Tuple[float, CodeArticleCatalogItem, CodeArticleRecallHit, CodeArticleResolvedSignal]] = []
    for arc_hit in arc_hits:
        norm_clause = arc_imap[arc_hit.article_id]
        arc_sig = arc_smap[arc_hit.article_id]
        arc_tp = arc_hit.arc_tier * 0.25
        arc_val = (arc_hit.arc_rrf * 32.0) + (norm_clause.arc_base_score * 1.2) + max(-0.4, min(0.4, arc_sig.arc_zscore * 0.15)) - arc_tp
        arc_sc.append((arc_val, norm_clause, arc_hit, arc_sig))
    arc_sc.sort(key=lambda r: (-r[0], r[1].article_id))
    arc_prs = arc_stable_softmax([r[0] for r in arc_sc], arc_temp=1.0)
    arc_res: List[CodeArticleRankedEntry] = []
    for arc_idx, (arc_val, norm_clause, arc_hit, arc_sig) in enumerate(arc_sc[:arc_limit]):
        arc_rsn = "ARC_RELAXED_RANKED" if arc_hit.arc_tier > 0 else "ARC_DIRECT_RANKED"
        arc_res.append(
            CodeArticleRankedEntry(
                article_id=norm_clause.article_id,
                article_title=norm_clause.article_title,
                code_discipline=norm_clause.code_discipline,
                arc_score=arc_val,
                arc_prob=arc_prs[arc_idx],
                arc_sig_val=arc_sig.arc_canon_val,
                arc_sig_src=arc_sig.arc_src_kind,
                arc_fb_reason=arc_sig.arc_fb_reason,
                arc_dec_reason=arc_rsn,
            )
        )
    return arc_res

