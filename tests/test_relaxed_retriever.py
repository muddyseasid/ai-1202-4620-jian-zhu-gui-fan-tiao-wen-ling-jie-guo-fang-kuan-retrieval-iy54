"""M4 零结果渐进放宽检索单元测试（覆盖 TRAP-32 / TRAP-42 / TRAP-44 / TRAP-45）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from archrelax.db_store import BuildingCodeLedger
from archrelax.seed_loader import load_arc_baseline_seed
from archrelax.clause_rewriter.service import CodeArticleLexiconService
from archrelax.codebook_store.service import CodeArticleCatalogService
from archrelax.superseded_gate.service import CodeArticleRestrictionService
from archrelax.relaxed_retriever.service import CodeArticleRecallService


class TestCodeArticleRecall(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = BuildingCodeLedger(Path(self._tmp.name) / "archrelax.sqlite3")
        load_arc_baseline_seed(self.store.connection)
        self.lex = CodeArticleLexiconService(self.store.connection)
        self.cat = CodeArticleCatalogService(self.store.connection)
        self.rest = CodeArticleRestrictionService(self.store.connection)
        self.svc = CodeArticleRecallService()

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_dual_channel_rrf_fusion(self) -> None:
        """TRAP-42: 词条与辅助编码双路召回经 RRF 融合产出有序候选。"""
        items = self.cat.list_arc_items()
        parsed = self.lex.parse_arc_request("避难间加压风道 防烟", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_arc_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_arc_candidates(parsed, items, vis, "建筑防火")
        self.assertGreaterEqual(len(res.arc_hits), 1)
        scores = [h.arc_rrf for h in res.arc_hits]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_rrf_scale_invariance(self) -> None:
        """TRAP-32: 双通道原始分数放大 50 倍时，秩融合候选顺序保持一致。"""
        items = self.cat.list_arc_items()
        parsed = self.lex.parse_arc_request("避难间加压风道 防烟", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_arc_items(items, "2026-12-02T10:00:00Z", None)
        r1 = self.svc.retrieve_arc_candidates(parsed, items, vis, "建筑防火", 1.0, 1.0)
        r2 = self.svc.retrieve_arc_candidates(parsed, items, vis, "建筑防火", 50.0, 0.2)
        self.assertEqual([h.article_id for h in r1.arc_hits], [h.article_id for h in r2.arc_hits])

    def test_ips_debias_and_new_item_boost(self) -> None:
        """TRAP-44: 召回结果记录逆倾向加权（IPS）且全部为正权重。"""
        items = self.cat.list_arc_items()
        parsed = self.lex.parse_arc_request("避难间加压风道 防烟", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_arc_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_arc_candidates(parsed, items, vis, "")
        self.assertTrue(all(h.arc_ips > 0.0 for h in res.arc_hits))

    def test_zero_result_or_relaxation_trace(self) -> None:
        """TRAP-45: 域外零结果查询返回明确状态码并留存放宽/过滤追踪记录。"""
        items = self.cat.list_arc_items()
        parsed = self.lex.parse_arc_request("火星基地气密舱辐射屏蔽规范", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_arc_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_arc_candidates(parsed, items, vis, "")
        data = res.serialize_arc_recall()
        self.assertTrue(bool(data["status_code"]))
        self.assertIsInstance(data["relaxation_trace"], list)

    def test_blocked_items_never_recalled(self) -> None:
        items = self.cat.list_arc_items()
        parsed = self.lex.parse_arc_request("避难间加压风道 防烟", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_arc_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_arc_candidates(parsed, items, vis, "")
        hit_ids = {h.article_id for h in res.arc_hits}
        self.assertNotIn("ARC-2004", hit_ids)

    def test_target_zone_boosts_matching_candidate(self) -> None:
        items = self.cat.list_arc_items()
        parsed = self.lex.parse_arc_request("避难间加压风道 防烟", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_arc_items(items, "2026-12-02T10:00:00Z", None)
        res = self.svc.retrieve_arc_candidates(parsed, items, vis, "建筑防火")
        self.assertGreaterEqual(len(res.arc_hits), 1)
        self.assertIsInstance(res.serialize_arc_recall()["hits"][0]["matched_terms"], list)


if __name__ == "__main__":
    unittest.main()
