"""M2 规范条文增量与回滚单元测试（覆盖 TRAP-05 / TRAP-23）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from archrelax.db_store import BuildingCodeLedger
from archrelax.seed_loader import load_arc_baseline_seed
from archrelax.codebook_store.service import CodeArticleCatalogConflictError, CodeArticleCatalogService


class TestCodeArticleCatalog(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = BuildingCodeLedger(Path(self._tmp.name) / "archrelax.sqlite3")
        load_arc_baseline_seed(self.store.connection)
        self.svc = CodeArticleCatalogService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_stage_isolates_dirty_rows(self) -> None:
        """TRAP-05: 暂存批次自动隔离缺编号或非法坏行，同时保留合法行且不改在线目录。"""
        before_ids = {it.article_id for it in self.svc.list_arc_items()}
        rows = [{'item_id': 'ARC-2006', 'title': 'GB55037-4.3.6 高层建筑避难层防烟楼梯间正压送风联动风阀', 'zone': '建筑防火', 'code': 'GB55037-436', 'tags': ['高层建筑避难层防烟楼梯间正压送风', '风阀', '防烟', '现行'], 'base_metric': 0.93, 'base_score': 0.91, 'exposure_pos': 2, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}, {'item_id': '', 'title': '缺国标编号脏条文', 'zone': '建筑防火', 'code': '', 'tags': [], 'base_metric': -1.0, 'base_score': 0.1}]
        summary = self.svc.stage_arc_batch("batch-dirty-01", rows, "2026-12-02T11:00:00Z")
        self.assertEqual(summary.arc_accepted_n, 1)
        self.assertEqual(len(summary.arc_rejected_rows), 1)
        after_ids = {it.article_id for it in self.svc.list_arc_items()}
        self.assertEqual(before_ids, after_ids)

    def test_optimistic_lock_and_monotonic_restore(self) -> None:
        """TRAP-23: 发布与回滚强制校验预期世代，回滚后目录世代继续单调递增。"""
        valid_rows = [{'item_id': 'ARC-2006', 'title': 'GB55037-4.3.6 高层建筑避难层防烟楼梯间正压送风联动风阀', 'zone': '建筑防火', 'code': 'GB55037-436', 'tags': ['高层建筑避难层防烟楼梯间正压送风', '风阀', '防烟', '现行'], 'base_metric': 0.93, 'base_score': 0.91, 'exposure_pos': 2, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}]
        self.svc.stage_arc_batch("batch-v2", valid_rows, "2026-12-02T11:00:00Z")
        with self.assertRaises(CodeArticleCatalogConflictError):
            self.svc.publish_arc_batch("batch-v2", expected_gen := 99, "2026-12-02T11:01:00Z")
        pub = self.svc.publish_arc_batch("batch-v2", 1, "2026-12-02T11:02:00Z")
        self.assertEqual(pub.arc_generation, 2)
        with self.assertRaises(CodeArticleCatalogConflictError):
            self.svc.restore_arc_generation(1, 1, "2026-12-02T11:03:00Z")
        rest = self.svc.restore_arc_generation(1, 2, "2026-12-02T11:04:00Z")
        self.assertEqual(rest.arc_generation, 3)
        self.assertEqual(self.svc.current_arc_cat_gen(), 3)

    def test_publish_updates_active_catalog_and_snapshot(self) -> None:
        valid_rows = [{'item_id': 'ARC-2006', 'title': 'GB55037-4.3.6 高层建筑避难层防烟楼梯间正压送风联动风阀', 'zone': '建筑防火', 'code': 'GB55037-436', 'tags': ['高层建筑避难层防烟楼梯间正压送风', '风阀', '防烟', '现行'], 'base_metric': 0.93, 'base_score': 0.91, 'exposure_pos': 2, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}]
        new_id = valid_rows[0]["item_id"]
        self.svc.stage_arc_batch("batch-live", valid_rows, "2026-12-02T11:00:00Z")
        ed = self.svc.publish_arc_batch("batch-live", 1, "2026-12-02T11:05:00Z")
        self.assertEqual(ed.arc_generation, 2)
        ids = {it.article_id for it in self.svc.list_arc_items()}
        self.assertIn(new_id, ids)

    def test_publish_empty_batch_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.publish_arc_batch("non-existent-batch", 1, "2026-12-02T11:05:00Z")

    def test_restore_missing_generation_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.restore_arc_generation(999, 1, "2026-12-02T11:05:00Z")

    def test_stage_empty_batch_id_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.stage_arc_batch("   ", [], "2026-12-02T11:05:00Z")


if __name__ == "__main__":
    unittest.main()
