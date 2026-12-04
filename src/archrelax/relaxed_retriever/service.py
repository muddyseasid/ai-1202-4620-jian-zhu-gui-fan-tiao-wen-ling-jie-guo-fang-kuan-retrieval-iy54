from typing import Sequence

from archrelax.clause_rewriter.contracts import CodeArticleParsedQuery
from archrelax.codebook_store.contracts import CodeArticleCatalogItem
from archrelax.superseded_gate.contracts import CodeArticleVisibilitySnapshot
from archrelax.relaxed_retriever.contracts import CodeArticleRecallResult
from archrelax.relaxed_retriever.step_relax import arc_execute_recall


class CodeArticleRecallService:
    def retrieve_arc_candidates(
        self,
        arc_parsed: CodeArticleParsedQuery,
        norm_clauses: Sequence[CodeArticleCatalogItem],
        arc_vis: CodeArticleVisibilitySnapshot,
        arc_tzone: str = "",
        arc_bscale: float = 1.0,
        arc_sscale: float = 1.0,
    ) -> CodeArticleRecallResult:
        arc_vset = set(arc_vis.arc_visible_ids)
        arc_vitems = [it for it in norm_clauses if it.article_id in arc_vset]
        return arc_execute_recall(
            arc_vis_items=arc_vitems,
            arc_qterms=arc_parsed.arc_terms,
            arc_tzone=arc_tzone,
            arc_all_masked=arc_vis.arc_all_masked,
            arc_mreason=arc_vis.arc_mask_reason,
            arc_bscale=arc_bscale,
            arc_sscale=arc_sscale,
        )
