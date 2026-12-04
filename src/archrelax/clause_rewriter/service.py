import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from archrelax.clause_rewriter.contracts import CodeArticleParsedQuery, CodeArticleTermRule
from archrelax.clause_rewriter.override_lexicon import (
    arc_build_equivalence_classes,
    arc_detect_rule_overlaps,
    arc_merge_dialog_context,
    arc_rewrite_with_spans,
    arc_select_best_rules,
)


class CodeArticleLexiconService:
    def __init__(self, arc_conn: sqlite3.Connection) -> None:
        self._arc_conn = arc_conn

    def current_arc_lex_gen(self) -> int:
        arc_row = self._arc_conn.execute(
            "SELECT arc_generation FROM arc_edition_ledger WHERE arc_domain_slot = ?",
            ("lexicon",),
        ).fetchone()
        return int(arc_row[0]) if arc_row else 1

    def list_arc_rules(self) -> List[CodeArticleTermRule]:
        arc_rows = self._arc_conn.execute(
            "SELECT arc_rule_id, arc_alias_src, arc_canon_dst, arc_rule_prio, arc_equiv_grp, arc_eff_start, arc_eff_end "
            "FROM arc_lexicon_rules ORDER BY arc_rule_prio DESC, arc_rule_id ASC"
        ).fetchall()
        return [
            CodeArticleTermRule(
                arc_rule_id=r[0],
                arc_alias_src=r[1],
                arc_canon_dst=r[2],
                arc_rule_prio=int(r[3]),
                arc_equiv_grp=r[4],
                arc_eff_start=r[5],
                arc_eff_end=r[6],
            )
            for r in arc_rows
        ]

    def upsert_arc_rule(self, arc_payload: Dict[str, Any], arc_at: str) -> Dict[str, Any]:
        arc_rid = str(arc_payload.get("rule_id", "")).strip()
        arc_src = str(arc_payload.get("source", arc_payload.get("source_phrase", ""))).strip()
        arc_dst = str(arc_payload.get("canonical", arc_payload.get("canonical_phrase", ""))).strip()
        if not arc_rid or not arc_src or not arc_dst:
            raise ValueError("ARC_INVALID_LEXICON_RULE")
        arc_prio = int(arc_payload.get("priority", 10))
        arc_grp = str(arc_payload.get("equiv_group", "")).strip()
        arc_es = str(arc_payload.get("eff_start", "2026-01-01T00:00:00Z")).strip()
        arc_ee = str(arc_payload.get("eff_end", "2027-01-01T00:00:00Z")).strip()
        if arc_ee <= arc_es:
            raise ValueError("ARC_INVALID_EFFECTIVE_WINDOW")
        with self._arc_conn:
            self._arc_conn.execute(
                "INSERT INTO arc_lexicon_rules "
                "(arc_rule_id, arc_alias_src, arc_canon_dst, arc_rule_prio, arc_equiv_grp, arc_eff_start, arc_eff_end) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(arc_rule_id) DO UPDATE SET "
                "arc_alias_src=excluded.arc_alias_src, arc_canon_dst=excluded.arc_canon_dst, "
                "arc_rule_prio=excluded.arc_rule_prio, arc_equiv_grp=excluded.arc_equiv_grp, "
                "arc_eff_start=excluded.arc_eff_start, arc_eff_end=excluded.arc_eff_end",
                (arc_rid, arc_src, arc_dst, arc_prio, arc_grp, arc_es, arc_ee),
            )
            self._arc_conn.execute(
                "UPDATE arc_edition_ledger SET arc_generation = arc_generation + 1, arc_updated_at = ? WHERE arc_domain_slot = ?",
                (arc_at, "lexicon"),
            )
        arc_gen = self.current_arc_lex_gen()
        arc_ovs = arc_detect_rule_overlaps(self.list_arc_rules())
        return {
            "rule_id": arc_rid,
            "lexicon_generation": arc_gen,
            "overlap_count": len(arc_ovs),
            "overlaps": [o.serialize_arc_overlap() for o in arc_ovs],
        }

    def parse_arc_request(
        self,
        article_query: str,
        arc_at: str,
        arc_history: Optional[Sequence[str]] = None,
        arc_extra_rules: Optional[Sequence[CodeArticleTermRule]] = None,
        arc_extra_terms: Optional[Sequence[str]] = None,
    ) -> CodeArticleParsedQuery:
        arc_rules = self.list_arc_rules()
        if arc_extra_rules:
            arc_rules = list(arc_rules) + [
                arc_rule for arc_rule in arc_extra_rules
                if arc_rule is not None and str(arc_rule.arc_alias_src or "").strip() and str(arc_rule.arc_canon_dst or "").strip()
            ]
        arc_amap = arc_select_best_rules(arc_rules, arc_at)
        arc_ntxt, arc_rtxt, arc_sp, arc_exp = arc_rewrite_with_spans(article_query, arc_amap)
        for arc_extra_term in arc_extra_terms or ():
            arc_clean = str(arc_extra_term or "").strip()
            if arc_clean and arc_clean not in arc_exp:
                arc_exp.append(arc_clean)
        arc_carry = arc_merge_dialog_context(arc_exp, list(arc_history or ()))
        for arc_ct in arc_carry:
            if arc_ct not in arc_exp:
                arc_exp.append(arc_ct)
        arc_eq = arc_build_equivalence_classes(arc_rules)
        arc_ovs = arc_detect_rule_overlaps(arc_rules)
        return CodeArticleParsedQuery(
            article_query=article_query,
            arc_norm_query=arc_ntxt,
            arc_rewritten_query=arc_rtxt,
            arc_lex_gen=self.current_arc_lex_gen(),
            arc_spans=tuple(arc_sp),
            arc_terms=tuple(arc_exp),
            arc_equiv_map=arc_eq,
            arc_overlaps=tuple(arc_ovs),
            arc_carryover=arc_carry,
        )
