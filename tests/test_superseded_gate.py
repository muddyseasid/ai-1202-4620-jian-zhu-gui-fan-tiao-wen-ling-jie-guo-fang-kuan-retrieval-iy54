"""M3 现行有效与废止硬锁单元测试（覆盖 TRAP-19 / TRAP-43）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from archrelax.db_store import BuildingCodeLedger
from archrelax.seed_loader import load_arc_baseline_seed
from archrelax.codebook_store.service import CodeArticleCatalogService
from archrelax.superseded_gate.service import CodeArticleRestrictionService


class TestCodeArticleRestriction(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = BuildingCodeLedger(Path(self._tmp.name) / "archrelax.sqlite3")
        load_arc_baseline_seed(self.store.connection)
        self.cat = CodeArticleCatalogService(self.store.connection)
        self.svc = CodeArticleRestrictionService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_half_open_window_boundary(self) -> None:
        """TRAP-19: 左闭右开有效窗 [start, end) 在起点生效、终点精确释放。"""
        self.svc.set_arc_restriction(
            {
                "item_id": "ARC-2001",
                "reason": "ARC_WINDOW_TEST",
                "win_start": "2026-12-02T11:00:00Z",
                "win_end": "2026-12-02T12:00:00Z",
                "suspended": True,
            },
            "2026-12-02T11:50:00Z",
        )
        items = self.cat.list_arc_items()
        vis_start = self.svc.evaluate_arc_items(items, "2026-12-02T11:00:00Z", None)
        vis_end = self.svc.evaluate_arc_items(items, "2026-12-02T12:00:00Z", None)
        self.assertNotIn("ARC-2001", vis_start.arc_visible_ids)
        self.assertIn("ARC-2001", vis_end.arc_visible_ids)

    def test_restriction_survives_catalog_restore(self) -> None:
        """TRAP-43: 独立禁售约束不随目录回滚至旧世代而复活已禁售项。"""
        valid_rows = [{'item_id': 'ARC-2006', 'title': 'GB55037-4.3.6 高层建筑避难层防烟楼梯间正压送风联动风阀', 'zone': '建筑防火', 'code': 'GB55037-436', 'tags': ['高层建筑避难层防烟楼梯间正压送风', '风阀', '防烟', '现行'], 'base_metric': 0.93, 'base_score': 0.91, 'exposure_pos': 2, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}]
        self.cat.stage_arc_batch("b-r1", valid_rows, "2026-12-02T11:00:00Z")
        self.cat.publish_arc_batch("b-r1", 1, "2026-12-02T11:05:00Z")
        self.svc.set_arc_restriction(
            {
                "item_id": "ARC-2001",
                "reason": "ARC_PERSISTENT_HOLD",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T11:06:00Z",
        )
        self.cat.restore_arc_generation(1, 2, "2026-12-02T11:07:00Z")
        vis = self.svc.evaluate_arc_items(self.cat.list_arc_items(), "2026-12-02T11:08:00Z", None)
        self.assertNotIn("ARC-2001", vis.arc_visible_ids)
        self.assertNotIn("ARC-2004", vis.arc_visible_ids)

    def test_set_restriction_increments_generation(self) -> None:
        g0 = self.svc.current_arc_rest_gen()
        res = self.svc.set_arc_restriction(
            {
                "item_id": "ARC-2001",
                "reason": "ARC_TEMP_BLOCK",
                "win_start": "2026-02-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T10:00:00Z",
        )
        self.assertEqual(res["restriction_generation"], g0 + 1)

    def test_release_restriction_restores_visibility(self) -> None:
        self.svc.set_arc_restriction(
            {
                "item_id": "ARC-2004",
                "reason": "ARC_RELEASED",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": False,
            },
            "2026-12-02T10:00:00Z",
        )
        vis = self.svc.evaluate_arc_items(self.cat.list_arc_items(), "2026-12-02T10:10:00Z", None)
        self.assertIn("ARC-2004", vis.arc_visible_ids)

    def test_grant_expiry_and_revocation(self) -> None:
        self.svc.upsert_arc_grant(
            {
                "user_id": "auditor-temp",
                "tenant": "default",
                "role": "reviewer",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "revoked": True,
            },
            "2026-12-02T10:00:00Z",
        )
        grant = self.svc.get_arc_grant("auditor-temp")
        self.assertIsNotNone(grant)
        vis = self.svc.evaluate_arc_items(self.cat.list_arc_items(), "2026-12-02T10:05:00Z", "auditor-temp")
        self.assertTrue(vis.arc_all_masked)
        self.assertEqual(len(vis.arc_visible_ids), 0)

    def test_invalid_restriction_window_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.set_arc_restriction(
                {
                    "item_id": "ARC-2001",
                    "win_start": "2026-12-10T00:00:00Z",
                    "win_end": "2026-12-01T00:00:00Z",
                },
                "2026-12-02T10:00:00Z",
            )


if __name__ == "__main__":
    unittest.main()
