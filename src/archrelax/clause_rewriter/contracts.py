from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class CodeArticleTermRule:
    arc_rule_id: str
    arc_alias_src: str
    arc_canon_dst: str
    arc_rule_prio: int
    arc_equiv_grp: str
    arc_eff_start: str
    arc_eff_end: str

    def serialize_arc_rule(self) -> Dict[str, Any]:
        return {
            "rule_id": self.arc_rule_id,
            "source_phrase": self.arc_alias_src,
            "canonical_phrase": self.arc_canon_dst,
            "priority": self.arc_rule_prio,
            "equiv_group": self.arc_equiv_grp,
            "eff_start": self.arc_eff_start,
            "eff_end": self.arc_eff_end,
        }


@dataclass(frozen=True)
class CodeArticleTokenSpan:
    arc_surface: str
    arc_normalized: str
    arc_orig_start: int
    arc_orig_end: int
    arc_rewritten: str
    arc_rule_id: str = ""

    def serialize_arc_span(self) -> Dict[str, Any]:
        return {
            "surface": self.arc_surface,
            "normalized": self.arc_normalized,
            "orig_start": self.arc_orig_start,
            "orig_end": self.arc_orig_end,
            "rewritten": self.arc_rewritten,
            "rule_id": self.arc_rule_id,
        }


@dataclass(frozen=True)
class CodeArticleOverlapWarning:
    arc_alias_src: str
    arc_first_rule: str
    arc_second_rule: str
    arc_ov_start: str
    arc_ov_end: str

    def serialize_arc_overlap(self) -> Dict[str, Any]:
        return {
            "source_phrase": self.arc_alias_src,
            "first_rule_id": self.arc_first_rule,
            "second_rule_id": self.arc_second_rule,
            "overlap_start": self.arc_ov_start,
            "overlap_end": self.arc_ov_end,
        }


@dataclass(frozen=True)
class CodeArticleParsedQuery:
    article_query: str
    arc_norm_query: str
    arc_rewritten_query: str
    arc_lex_gen: int
    arc_spans: Tuple[CodeArticleTokenSpan, ...] = field(default_factory=tuple)
    arc_terms: Tuple[str, ...] = field(default_factory=tuple)
    arc_equiv_map: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    arc_overlaps: Tuple[CodeArticleOverlapWarning, ...] = field(default_factory=tuple)
    arc_carryover: Tuple[str, ...] = field(default_factory=tuple)

    def serialize_arc_query(self) -> Dict[str, Any]:
        return {
            "raw_text": self.article_query,
            "normalized_text": self.arc_norm_query,
            "rewritten_text": self.arc_rewritten_query,
            "lexicon_generation": self.arc_lex_gen,
            "spans": [sp.serialize_arc_span() for sp in self.arc_spans],
            "expanded_terms": list(self.arc_terms),
            "equivalence_classes": {k: list(v) for k, v in self.arc_equiv_map.items()},
            "overlaps": [ow.serialize_arc_overlap() for ow in self.arc_overlaps],
            "context_carryover": list(self.arc_carryover),
        }
