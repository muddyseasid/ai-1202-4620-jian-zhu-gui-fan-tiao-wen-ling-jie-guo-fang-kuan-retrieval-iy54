"""M7 放宽轨迹回执与锁版单元测试（覆盖 TRAP-26 / TRAP-35 / TRAP-53）。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from archrelax.db_store import BuildingCodeLedger
from archrelax.seed_loader import load_arc_baseline_seed
from archrelax.clause_rewriter.service import CodeArticleLexiconService
from archrelax.codebook_store.service import CodeArticleCatalogService
from archrelax.superseded_gate.service import CodeArticleRestrictionService
from archrelax.relaxed_retriever.service import CodeArticleRecallService
from archrelax.citation_metrics.service import CodeArticleTelemetryService
from archrelax.relaxation_ranker.service import CodeArticleRankerService
from archrelax.search_trace.service import CodeArticleAuditService, CodeArticleStaleReceiptError


class TestCodeArticleAudit(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "archrelax.sqlite3"
        self.store = BuildingCodeLedger(self.db_path)
        load_arc_baseline_seed(self.store.connection)
        self.lex = CodeArticleLexiconService(self.store.connection)
        self.cat = CodeArticleCatalogService(self.store.connection)
        self.rest = CodeArticleRestrictionService(self.store.connection)
        self.recall = CodeArticleRecallService()
        self.tel = CodeArticleTelemetryService(self.store.connection)
        self.ranker = CodeArticleRankerService(self.store.connection)
        self.svc = CodeArticleAuditService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _issue_sample(self, export_path: Path | None = None):
        items = self.cat.list_arc_items()
        parsed = self.lex.parse_arc_request("避难间加压风道 防烟", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_arc_items(items, "2026-12-02T10:00:00Z", None)
        rec = self.recall.retrieve_arc_candidates(parsed, items, vis, "建筑防火")
        bundle = self.tel.resolve_arc_bundle(items, "2026-12-02T10:00:00Z")
        plan = self.ranker.rank_arc_candidates(rec, items, bundle, 5, "subj-audit", "layer_a", "2026-12-02T10:00:00Z")
        return self.svc.issue_arc_receipt(
            parsed, vis, plan, self.cat.current_arc_cat_gen(), bundle.arc_tel_gen, "2026-12-02T10:00:00Z", export_path
        )

    def test_atomic_receipt_export_and_reload(self) -> None:
        """TRAP-26: 原子 JSON 导出回执且重建数据库连接后可完整回读。"""
        out_file = Path(self._tmp.name) / "receipt_export.json"
        slip = self._issue_sample(export_path=out_file)
        self.assertTrue(out_file.is_file())
        exported = json.loads(out_file.read_text(encoding="utf-8"))
        self.assertEqual(exported["receipt_id"], slip.arc_receipt_id)
        reopened = BuildingCodeLedger(self.db_path)
        try:
            reloaded = CodeArticleAuditService(reopened.connection).load_arc_receipt(slip.arc_receipt_id)
            self.assertIsNotNone(reloaded)
            self.assertEqual(reloaded.arc_edition_digest, slip.arc_edition_digest)
        finally:
            reopened.close()

    def test_stale_receipt_rejected_after_mutation(self) -> None:
        """TRAP-35: 上游词典变更推进世代后，沿用旧回执提交反馈立即触发陈旧异常。"""
        slip = self._issue_sample()
        self.lex.upsert_arc_rule(
            {
                "rule_id": "L-MUT-01",
                "source": "变更验证词",
                "canonical": "新版标准词",
                "priority": 12,
                "equiv_group": "grp-mut",
                "eff_start": "2026-01-01T00:00:00Z",
                "eff_end": "2027-01-01T00:00:00Z",
            },
            "2026-12-02T10:30:00Z",
        )
        chk = self.svc.verify_arc_receipt(slip.arc_receipt_id)
        self.assertFalse(chk.arc_valid)
        self.assertIn("lexicon", chk.arc_mismatched)
        with self.assertRaises(CodeArticleStaleReceiptError):
            self.svc.submit_arc_feedback(slip.arc_receipt_id, "stale-note", "2026-12-02T10:35:00Z")

    def test_edition_vector_propagation(self) -> None:
        """TRAP-53: 限制项更新推进 restriction 世代并反映在四维版本向量中。"""
        ed0 = self.svc.read_arc_editions()
        self.rest.set_arc_restriction(
            {
                "item_id": "ARC-2001",
                "reason": "ARC_PROP_TEST",
                "win_start": "2026-05-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T10:20:00Z",
        )
        ed1 = self.svc.read_arc_editions()
        self.assertEqual(ed1.arc_res_g, ed0.arc_res_g + 1)

    def test_feedback_accepted_on_live_receipt(self) -> None:
        slip = self._issue_sample()
        res = self.svc.submit_arc_feedback(slip.arc_receipt_id, "confirm_ok", "2026-12-02T10:05:00Z")
        self.assertTrue(res["accepted"])
        self.assertEqual(res["feedback_count"], 1)

    def test_missing_receipt_returns_not_found(self) -> None:
        chk = self.svc.verify_arc_receipt("TRC-MISSING-000")
        self.assertFalse(chk.arc_valid)
        self.assertEqual(chk.arc_block_reason, "ARC_RECEIPT_NOT_FOUND")

    def test_receipt_digest_deterministic(self) -> None:
        s1 = self._issue_sample()
        s2 = self._issue_sample()
        self.assertEqual(s1.arc_edition_digest, s2.arc_edition_digest)
        self.assertEqual(s1.arc_receipt_id, s2.arc_receipt_id)


if __name__ == "__main__":
    unittest.main()
