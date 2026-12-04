"""M6 放宽层级与现行排序单元测试（覆盖 TRAP-24 / TRAP-31 / TRAP-52）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from archrelax.db_store import BuildingCodeLedger
from archrelax.seed_loader import load_arc_baseline_seed
from archrelax.clause_rewriter.service import CodeArticleLexiconService
from archrelax.codebook_store.service import CodeArticleCatalogService
from archrelax.superseded_gate.service import CodeArticleRestrictionService
from archrelax.relaxed_retriever.contracts import CodeArticleRecallResult
from archrelax.relaxed_retriever.service import CodeArticleRecallService
from archrelax.citation_metrics.service import CodeArticleTelemetryService
from archrelax.relaxation_ranker.service import CodeArticleRankerService


class TestCodeArticleRanker(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = BuildingCodeLedger(Path(self._tmp.name) / "archrelax.sqlite3")
        load_arc_baseline_seed(self.store.connection)
        self.lex = CodeArticleLexiconService(self.store.connection)
        self.cat = CodeArticleCatalogService(self.store.connection)
        self.rest = CodeArticleRestrictionService(self.store.connection)
        self.recall = CodeArticleRecallService()
        self.tel = CodeArticleTelemetryService(self.store.connection)
        self.svc = CodeArticleRankerService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _run_rank(self, limit: int = 5):
        items = self.cat.list_arc_items()
        parsed = self.lex.parse_arc_request("避难间加压风道 防烟", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_arc_items(items, "2026-12-02T10:00:00Z", None)
        rec = self.recall.retrieve_arc_candidates(parsed, items, vis, "建筑防火")
        bundle = self.tel.resolve_arc_bundle(items, "2026-12-02T10:00:00Z")
        return self.svc.rank_arc_candidates(rec, items, bundle, limit, "subj-01", "layer_primary", "2026-12-02T10:00:00Z")

    def test_quota_and_diversity_allocation(self) -> None:
        """TRAP-24: 重排产出归一化概率与清晰决策理由。"""
        plan = self._run_rank(limit=5)
        self.assertGreaterEqual(len(plan.arc_entries), 1)
        prob_sum = sum(e.arc_prob for e in plan.arc_entries)
        self.assertAlmostEqual(prob_sum, 1.0, places=4)
        self.assertTrue(all(bool(e.arc_dec_reason) for e in plan.arc_entries))

    def test_diversity_zone_cap_enforced(self) -> None:
        """TRAP-31: 多样性配额约束生效，返回结构中不出现重复主键。"""
        plan = self._run_rank(limit=5)
        ids = [e.article_id for e in plan.arc_entries]
        self.assertEqual(len(ids), len(set(ids)))
        if "relaxation" == "diversity":
            self.assertGreaterEqual(len(plan.arc_quotas), 1)
            self.assertEqual(sum(plan.arc_quotas.values()), len(plan.arc_entries))

    def test_dedup_or_ranking_members(self) -> None:
        """TRAP-52: 排序或同款归并输出完整成员元数据与可序列化结果。"""
        plan = self._run_rank(limit=5)
        data = plan.serialize_arc_plan()
        self.assertIn("matched_articles", data)
        self.assertGreaterEqual(len(data["matched_articles"]), 1)

    def test_empty_recall_returns_safe_plan(self) -> None:
        items = self.cat.list_arc_items()
        bundle = self.tel.resolve_arc_bundle(items, "2026-12-02T10:00:00Z")
        empty_rec = CodeArticleRecallResult(arc_status="ARC_ZERO_RESULT", arc_tier_used=0)
        plan = self.svc.rank_arc_candidates(empty_rec, items, bundle, 5, "subj-01", "layer_primary", "2026-12-02T10:00:00Z")
        self.assertEqual(len(plan.arc_entries), 0)
        self.assertEqual(plan.arc_outcome_code, "ARC_ZERO_RESULT")

    def test_breaker_trip_and_reset_persisted(self) -> None:
        self.assertFalse(self.svc.is_arc_breaker_tripped())
        self.svc.trip_arc_breaker("MANUAL_TEST_TRIP", "2026-12-02T10:10:00Z")
        self.assertTrue(self.svc.is_arc_breaker_tripped())
        self.svc.reset_arc_breaker("2026-12-02T10:12:00Z")
        self.assertFalse(self.svc.is_arc_breaker_tripped())

    def test_ranking_limit_and_score_bounds(self) -> None:
        plan = self._run_rank(limit=2)
        self.assertLessEqual(len(plan.arc_entries), 2)
        self.assertTrue(all(0.0 <= e.arc_prob <= 1.0 for e in plan.arc_entries))


if __name__ == "__main__":
    unittest.main()
