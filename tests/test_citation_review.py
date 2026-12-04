"""M8 放宽回执纠偏词复核测试。

覆盖任务陈述的全部业务边界：
1. 审图员从放宽回执提交待审纠偏词，复核原引用能否沿用；
2. 新词找回漏检条文，同时可能把仍适用的原引用挤出榜单（带依据）；
3. 新旧召回不一致时，复核入口给出可沿用条文与依据；
4. 废止规则更新使原引用失效时撤下该条并说明原因；
5. 待审词只参与本次试查，现役词库与在线检索不受影响；
6. 账号权限到期/撤销时，复核入口拒绝读取结果也拒绝提交纠偏。
"""

from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict, Tuple

from archrelax.cli import run_arc_cli
from archrelax.db_store import BuildingCodeLedger
from archrelax.http_app import create_arc_http_server
from archrelax.pipeline import CodeRelaxPipeline
from archrelax.seed_loader import load_arc_baseline_seed
from archrelax.citation_review.contracts import CodeArticleReviewAccessError, CodeArticleReviewNotFoundError

ARC_AT = "2026-12-02T10:00:00Z"

# 确定性挤出场景种子：原查询经现役词库只召回 RV-001/RV-002（limit=2）；
# 待审词“排烟井道”把漏检的 RV-003 召回并顶到榜首，使 RV-002 被挤出榜单。
CROWD_SEED: Dict[str, Any] = {
    "service": "archrelax",
    "seeded_at": "2026-12-01T00:00:00Z",
    "lexicon": [
        {
            "rule_id": "LX-1",
            "source": "常规检索词",
            "canonical": "标准主题甲",
            "priority": 10,
            "equiv_group": "g1",
            "eff_start": "2026-01-01T00:00:00Z",
            "eff_end": "2027-01-01T00:00:00Z",
        }
    ],
    "items": [
        {
            "item_id": "RV-001",
            "title": "GB-RV1 标准主题甲强制条文",
            "zone": "建筑防火",
            "code": "GB-RV-001",
            "tags": ["标准主题甲", "防火", "现行"],
            "base_metric": 0.90,
            "base_score": 0.90,
            "exposure_pos": 1,
            "is_new": False,
            "window_start": "2026-01-01T00:00:00Z",
            "window_end": "2027-06-01T00:00:00Z",
        },
        {
            "item_id": "RV-002",
            "title": "GB-RV2 标准主题甲余压条文",
            "zone": "建筑防火",
            "code": "GB-RV-002",
            "tags": ["标准主题甲", "余压", "现行"],
            "base_metric": 0.85,
            "base_score": 0.80,
            "exposure_pos": 2,
            "is_new": False,
            "window_start": "2026-01-01T00:00:00Z",
            "window_end": "2027-06-01T00:00:00Z",
        },
        {
            "item_id": "RV-003",
            "title": "GB-RV3 排烟井道专项条文",
            "zone": "建筑防火",
            "code": "GB-RV-003",
            "tags": ["排烟井道", "专项", "现行"],
            "base_metric": 0.95,
            "base_score": 0.99,
            "exposure_pos": 4,
            "is_new": True,
            "window_start": "2026-01-01T00:00:00Z",
            "window_end": "2027-06-01T00:00:00Z",
        },
        {
            "item_id": "RV-004",
            "title": "GB-RV4 标准主题甲旧版条文",
            "zone": "建筑防火",
            "code": "GB-RV-004",
            "tags": ["标准主题甲", "旧版", "现行"],
            "base_metric": 0.80,
            "base_score": 0.70,
            "exposure_pos": 3,
            "is_new": False,
            "window_start": "2026-01-01T00:00:00Z",
            "window_end": "2027-06-01T00:00:00Z",
        },
    ],
    "restrictions": [],
    "telemetry": [],
}


def _build_pipeline(tmp_dir: Path, seed: Dict[str, Any] | None = None) -> Tuple[BuildingCodeLedger, CodeRelaxPipeline, Path]:
    db_path = tmp_dir / "review.sqlite3"
    store = BuildingCodeLedger(db_path)
    if seed is None:
        load_arc_baseline_seed(store.connection)
    else:
        seed_path = tmp_dir / "custom_seed.json"
        seed_path.write_text(json.dumps(seed, ensure_ascii=False), encoding="utf-8")
        load_arc_baseline_seed(store.connection, seed_path=seed_path)
    return store, CodeRelaxPipeline(store), db_path


def _grant(pipe: CodeRelaxPipeline, user_id: str, win_end: str = "2027-01-01T00:00:00Z",
           win_start: str = "2026-01-01T00:00:00Z", revoked: bool = False,
           at: str = ARC_AT) -> None:
    pipe.upsert_arc_grant(
        {
            "user_id": user_id,
            "role": "reviewer",
            "win_start": win_start,
            "win_end": win_end,
            "revoked": revoked,
        },
        at=at,
    )


class TestCodeArticleCitationReviewPipeline(unittest.TestCase):
    """管道/服务级复核契约测试。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.store, self.pipe, self.db_path = _build_pipeline(self.tmp_dir, CROWD_SEED)
        _grant(self.pipe, "reviewer-ok")
        self.q = self.pipe.execute_arc_query(
            query_text="常规检索词 防火",
            at=ARC_AT,
            zone="建筑防火",
            limit=2,
            user_id="reviewer-ok",
        )
        self.rid = self.q["receipt"]["receipt_id"]
        self.assertEqual(self.q["receipt"]["item_ids"], ["RV-001", "RV-002"])

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_new_words_recover_missed_and_displace_original_with_basis(self) -> None:
        """新词找回 RV-003，仍适用的 RV-002 被挤出 Top2，报告给出可沿用结论与依据。"""
        report = self.pipe.submit_arc_citation_review(
            self.rid,
            {"user_id": "reviewer-ok", "at": ARC_AT, "zone": "建筑防火", "limit": 2, "terms": ["排烟井道"]},
        )
        self.assertEqual(report["status"], "ARC_REVIEW_COMPLETED")
        self.assertTrue(report["diverged"])
        summary = report["summary"]
        self.assertEqual(summary["original_count"], 2)
        self.assertEqual(summary["carry_forward_count"], 2)
        self.assertEqual(summary["still_listed_count"], 1)
        self.assertEqual(summary["displaced_count"], 1)
        self.assertEqual(summary["withdrawn_count"], 0)
        self.assertEqual(summary["recovered_count"], 1)

        self.assertEqual(report["trial"]["ranked_ids"], ["RV-003", "RV-001"])
        self.assertEqual(report["recovered_ids"], ["RV-003"])
        recovered = report["recovered"][0]
        self.assertEqual(recovered["article_id"], "RV-003")
        self.assertEqual(recovered["trial_rank"], 1)
        self.assertIn("排烟井道", recovered["matched_terms"] + recovered["trigger_terms"])

        verdicts = {v["article_id"]: v for v in report["verdicts"]}
        listed = verdicts["RV-001"]
        self.assertEqual(listed["disposition"], "carry_forward_listed")
        self.assertTrue(listed["reusable"])
        self.assertEqual(listed["trial"]["trial_rank_in_ranking"], 2)
        self.assertIn("gate", listed["basis"])

        displaced = verdicts["RV-002"]
        self.assertEqual(displaced["disposition"], "carry_forward_displaced")
        self.assertEqual(displaced["verdict_code"], "ARC_CITATION_CARRY_FORWARD_DISPLACED")
        self.assertTrue(displaced["reusable"])
        self.assertEqual(displaced["reason_code"], "ARC_CROWDED_OUT_OF_RANKING")
        self.assertIsNone(displaced["trial"]["trial_rank_in_ranking"])
        self.assertEqual(displaced["trial"]["trial_recall_rank"], 3)
        self.assertEqual(displaced["basis"]["cutoff_limit"], 2)
        crowders = displaced["basis"]["crowded_by"]
        newcomer = next(c for c in crowders if c["article_id"] == "RV-003")
        self.assertEqual(newcomer["trial_rank"], 1)
        self.assertTrue(newcomer["is_newly_recovered"])
        self.assertIn("RV-001", [c["article_id"] for c in crowders])
        self.assertTrue(displaced["reason"])

        # 原回执核验入口视角：可沿用条文与依据齐备。
        self.assertEqual(report["carry_forward_ids"], ["RV-001", "RV-002"])
        self.assertEqual(report["displaced_ids"], ["RV-002"])
        self.assertEqual(len(report["usable_articles"]), 2)
        for usable in report["usable_articles"]:
            self.assertTrue(usable["reason_code"])
            self.assertIn("basis", usable)

    def test_mapping_correction_is_ephemeral_and_attributed(self) -> None:
        """映射类纠偏词以高优先级临时规则参与试查并归因，不写现役词库。"""
        report = self.pipe.submit_arc_citation_review(
            self.rid,
            {
                "user_id": "reviewer-ok",
                "at": ARC_AT,
                "zone": "建筑防火",
                "limit": 2,
                "corrections": [
                    {"source": "纠偏排烟", "canonical": "排烟井道专项", "priority": 999}
                ],
            },
        )
        self.assertEqual(report["recovered_ids"], ["RV-003"])
        corr = report["corrections"][0]
        self.assertEqual(corr["kind"], "mapping")
        self.assertTrue(corr["rule_id"].startswith("ARC-PENDING-"))
        self.assertEqual(report["lexicon"]["pending_rule_count"], 1)
        self.assertTrue(report["lexicon"]["generation_unchanged"])
        self.assertFalse(report["lexicon"]["written_to_active_lexicon"])

        active_ids = {r["rule_id"] for r in self.pipe.list_arc_lexicon_rules()}
        self.assertEqual(active_ids, {"LX-1"})
        self.assertEqual(self.pipe.read_arc_status()["editions"]["lexicon"], 1)
        leaked = self.store.connection.execute(
            "SELECT COUNT(1) FROM arc_lexicon_rules WHERE arc_rule_id LIKE 'ARC-PENDING-%'"
        ).fetchone()[0]
        self.assertEqual(int(leaked), 0)

    def test_pending_words_do_not_change_online_search(self) -> None:
        """待审词只参与本次试查：复核后在线检索结果与回执编号保持不变。"""
        before = self.pipe.execute_arc_query(
            query_text="常规检索词 防火", at=ARC_AT, zone="建筑防火", limit=2, user_id="reviewer-ok"
        )
        before_rid = before["receipt"]["receipt_id"]
        self.pipe.submit_arc_citation_review(
            self.rid,
            {"user_id": "reviewer-ok", "at": ARC_AT, "zone": "建筑防火", "limit": 2, "terms": ["排烟井道"]},
        )
        after = self.pipe.execute_arc_query(
            query_text="常规检索词 防火", at=ARC_AT, zone="建筑防火", limit=2, user_id="reviewer-ok"
        )
        self.assertEqual(after["receipt"]["receipt_id"], before_rid)
        self.assertEqual(after["receipt"]["item_ids"], ["RV-001", "RV-002"])
        self.assertEqual(self.pipe.read_arc_status()["editions"]["lexicon"], 1)

    def test_expired_and_revoked_account_refused_both_operations(self) -> None:
        """账号权限到期/撤销：提交纠偏与读取复核结果均被拒绝，且不落复核记录。"""
        _grant(self.pipe, "reviewer-exp", win_end="2026-12-01T00:00:00Z", at="2026-12-01T00:00:00Z")
        _grant(self.pipe, "reviewer-revoked", revoked=True)

        with self.assertRaises(CodeArticleReviewAccessError) as ctx:
            self.pipe.submit_arc_citation_review(
                self.rid, {"user_id": "reviewer-exp", "at": ARC_AT, "terms": ["排烟井道"]}
            )
        self.assertEqual(ctx.exception.arc_reason_code, "ARC_ACCOUNT_EXPIRED")
        with self.assertRaises(CodeArticleReviewAccessError) as ctx2:
            self.pipe.get_arc_citation_review(self.rid, user_id="reviewer-exp", at=ARC_AT)
        self.assertEqual(ctx2.exception.arc_reason_code, "ARC_ACCOUNT_EXPIRED")

        with self.assertRaises(CodeArticleReviewAccessError) as ctx3:
            self.pipe.submit_arc_citation_review(
                self.rid, {"user_id": "reviewer-revoked", "at": ARC_AT, "terms": ["排烟井道"]}
            )
        self.assertEqual(ctx3.exception.arc_reason_code, "ARC_ACCOUNT_REVOKED")
        with self.assertRaises(CodeArticleReviewAccessError):
            self.pipe.list_arc_citation_reviews(self.rid, user_id="reviewer-revoked", at=ARC_AT)

        review_rows = self.store.connection.execute(
            "SELECT COUNT(1) FROM arc_citation_reviews"
        ).fetchone()[0]
        self.assertEqual(int(review_rows), 0)

        # 同一账号在授权窗口内（到期前）仍可正常提交，体现左闭右开窗口语义。
        ok = self.pipe.submit_arc_citation_review(
            self.rid,
            {"user_id": "reviewer-exp", "at": "2026-11-15T00:00:00Z", "zone": "建筑防火", "limit": 2, "terms": ["排烟井道"]},
        )
        self.assertEqual(ok["permission"]["reason_code"], "ARC_ACCOUNT_ACTIVE")

    def test_review_persisted_and_reloadable_after_reopen(self) -> None:
        report = self.pipe.submit_arc_citation_review(
            self.rid,
            {"user_id": "reviewer-ok", "at": ARC_AT, "zone": "建筑防火", "limit": 2, "terms": ["排烟井道"]},
        )
        review_id = report["review_id"]
        self.store.close()
        reopened = BuildingCodeLedger(self.db_path)
        try:
            pipe2 = CodeRelaxPipeline(reopened)
            loaded = pipe2.get_arc_citation_review(self.rid, user_id="reviewer-ok", at=ARC_AT)
            self.assertEqual(loaded["review_id"], review_id)
            self.assertEqual(loaded["summary"]["displaced_count"], 1)
            by_id = pipe2.read_arc_citation_review(
                self.rid, user_id="reviewer-ok", at=ARC_AT, review_id=review_id
            )
            self.assertEqual(by_id["review_id"], review_id)
            listing = pipe2.list_arc_citation_reviews(self.rid, user_id="reviewer-ok", at=ARC_AT)
            self.assertEqual(listing["review_count"], 1)
        finally:
            reopened.close()

    def test_missing_receipt_and_empty_corrections(self) -> None:
        with self.assertRaises(CodeArticleReviewNotFoundError):
            self.pipe.submit_arc_citation_review(
                "TRC-MISSING-000", {"user_id": "reviewer-ok", "at": ARC_AT, "terms": ["x"]}
            )
        with self.assertRaises(ValueError):
            self.pipe.submit_arc_citation_review(
                self.rid, {"user_id": "reviewer-ok", "at": ARC_AT, "terms": []}
            )
        with self.assertRaises(CodeArticleReviewNotFoundError):
            self.pipe.get_arc_citation_review(self.rid, user_id="reviewer-ok", at=ARC_AT)


class TestCodeArticleAbolitionWithdrawal(unittest.TestCase):
    """废止规则更新导致原引用失效时撤下并说明原因（基线种子）。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.store, self.pipe, _ = _build_pipeline(self.tmp_dir, None)
        _grant(self.pipe, "reviewer-ok")
        self.q = self.pipe.execute_arc_query(
            query_text="避难间加压风道 防烟", at=ARC_AT, zone="", limit=5, user_id="reviewer-ok"
        )
        self.rid = self.q["receipt"]["receipt_id"]
        self.assertIn("ARC-2001", self.q["receipt"]["item_ids"])
        self.original_ids = list(self.q["receipt"]["item_ids"])

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_abolition_rule_update_withdraws_original_citation_with_reason(self) -> None:
        # 复核前新增针对 ARC-2001 的废止/禁售规则并推进 restriction 世代。
        self.pipe.set_arc_restriction(
            {
                "article_id": "ARC-2001",
                "reason": "CODE_SUPERSEDED_ABOLISHED",
                "win_start": "2026-12-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": True,
            },
            at="2026-12-02T09:00:00Z",
        )
        report = self.pipe.submit_arc_citation_review(
            self.rid,
            {"user_id": "reviewer-ok", "at": ARC_AT, "limit": 5, "terms": ["防烟"]},
        )
        self.assertEqual(report["summary"]["withdrawn_count"], 1)
        withdrawn = report["withdrawn"][0]
        self.assertEqual(withdrawn["article_id"], "ARC-2001")
        self.assertEqual(withdrawn["reason_code"], "CODE_SUPERSEDED_ABOLISHED")
        self.assertFalse(withdrawn["reusable"])
        self.assertIn("废止", withdrawn["reason"])
        self.assertEqual(
            withdrawn["basis"]["gate"]["restriction_rule"]["reason_code"],
            "CODE_SUPERSEDED_ABOLISHED",
        )
        self.assertTrue(withdrawn["basis"]["gate"]["restriction_rule"]["active_at_review"])
        self.assertIn("ARC-2001", report["withdrawn_ids"])
        self.assertIn("ARC-2001", report["removed"])
        self.assertNotIn("ARC-2001", report["carry_forward_ids"])

        # 其余原引用仍现行有效，全部给出可沿用结论。
        for aid in self.original_ids:
            if aid == "ARC-2001":
                continue
            self.assertIn(aid, report["carry_forward_ids"])
        self.assertEqual(set(report["carry_forward_ids"]), set(self.original_ids) - {"ARC-2001"})

        # 旧回执世代已漂移，但复核不拒绝，而是以现行废止锁重新判定。
        self.assertIn("restriction", report["receipt_stale_slots"])


class TestCodeArticleCitationReviewHttp(unittest.TestCase):
    """HTTP API 端到端：路由别名、状态码、权限闸与结果回读。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.store, self.pipe, _ = _build_pipeline(self.tmp_dir, None)
        self.server = create_arc_http_server("127.0.0.1", 0, self.pipe)
        self.port = int(self.server.server_address[1])
        self._thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        self._thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=2.0)
        self.store.close()
        self._tmp.cleanup()

    def _http(
        self,
        method: str,
        path: str,
        body: Dict[str, Any] | None = None,
        extra_headers: Dict[str, str] | None = None,
    ) -> Tuple[int, Dict[str, Any]]:
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        if extra_headers:
            headers.update(extra_headers)
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                return int(resp.status), json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return int(err.code), json.loads(err.read().decode("utf-8"))

    def _receipt(self) -> str:
        st, qr = self._http(
            "POST",
            "/api/v1/articles",
            {"text": "避难间加压风道 防烟", "at": ARC_AT, "zone": "建筑防火", "limit": 3},
        )
        self.assertEqual(st, 200)
        return qr["receipt"]["receipt_id"]

    def test_http_submit_read_aliases_routes_and_receipt_embedding(self) -> None:
        self.assertEqual(
            self._http("POST", "/api/v1/grants",
                       {"user_id": "rev-ok", "win_start": "2026-01-01T00:00:00Z",
                        "win_end": "2027-01-01T00:00:00Z", "at": ARC_AT})[0],
            200,
        )
        self.assertEqual(
            self._http("POST", "/api/v1/grants",
                       {"user_id": "rev-exp", "win_start": "2026-01-01T00:00:00Z",
                        "win_end": "2026-12-01T00:00:00Z", "at": "2026-12-01T00:00:00Z"})[0],
            200,
        )
        rid = self._receipt()

        st, report = self._http(
            "POST", f"/api/v1/receipts/{rid}/corrections",
            {"user_id": "rev-ok", "at": ARC_AT, "limit": 3, "terms": ["余压"]},
        )
        self.assertEqual(st, 200, report)
        review_id = report["review_id"]
        self.assertTrue(review_id.startswith("REV-"))
        self.assertEqual(report["receipt_id"], rid)
        self.assertTrue(report["pending_only"])

        st, got = self._http("GET", f"/api/v1/receipts/{rid}/review?user_id=rev-ok&at={ARC_AT}")
        self.assertEqual(st, 200)
        self.assertEqual(got["review_id"], review_id)

        st, by_id = self._http("GET", f"/api/v1/reviews/{review_id}?user_id=rev-ok&at={ARC_AT}")
        self.assertEqual(st, 200)
        self.assertEqual(by_id["review_id"], review_id)

        st, listing = self._http("GET", f"/api/v1/receipts/{rid}/reviews?user_id=rev-ok&at={ARC_AT}")
        self.assertEqual(st, 200)
        self.assertEqual(listing["review_count"], 1)

        # 别名入口：POST /receipts/<rid>/review + pending_terms；GET 同路径读最新。
        st, second = self._http(
            "POST", f"/api/v1/receipts/{rid}/review",
            {"user_id": "rev-ok", "at": ARC_AT, "pending_terms": ["补风口"]},
        )
        self.assertEqual(st, 200)
        st, latest = self._http("GET", f"/api/v1/receipts/{rid}/review?user_id=rev-ok&at={ARC_AT}")
        self.assertEqual(st, 200)
        self.assertEqual(latest["review_id"], second["review_id"])

        # 顶层别名入口 POST /api/v1/reviews。
        st, via_top = self._http(
            "POST", "/api/v1/reviews",
            {"receipt_id": rid, "user_id": "rev-ok", "at": ARC_AT, "words": ["余压"]},
        )
        self.assertEqual(st, 200)
        self.assertEqual(via_top["receipt_id"], rid)

        # 原回执核验入口内嵌最新复核摘要。
        st, chk = self._http("GET", f"/api/v1/receipts/{rid}")
        self.assertEqual(st, 200)
        self.assertTrue(chk["valid"])
        self.assertIsNotNone(chk.get("citation_review"))
        self.assertEqual(chk["citation_review"]["review_id"], via_top["review_id"])

        st, routes = self._http("GET", "/routes")
        self.assertEqual(st, 200)
        paths = {r["path"] for r in routes["routes"]}
        self.assertIn("/api/v1/receipts/<receipt_id>/corrections", paths)
        self.assertIn("/api/v1/receipts/<receipt_id>/review", paths)
        self.assertIn("/api/v1/reviews/<review_id>", paths)

    def test_http_expired_account_read_and_submit_403(self) -> None:
        self._http("POST", "/api/v1/grants",
                   {"user_id": "rev-exp", "win_start": "2026-01-01T00:00:00Z",
                    "win_end": "2026-12-01T00:00:00Z", "at": "2026-12-01T00:00:00Z"})
        self._http("POST", "/api/v1/grants",
                   {"user_id": "rev-ok", "win_start": "2026-01-01T00:00:00Z",
                    "win_end": "2027-01-01T00:00:00Z", "at": ARC_AT})
        rid = self._receipt()
        st, ok_report = self._http(
            "POST", f"/api/v1/receipts/{rid}/corrections",
            {"user_id": "rev-ok", "at": ARC_AT, "terms": ["防烟"]},
        )
        self.assertEqual(st, 200)
        review_id = ok_report["review_id"]

        st, body = self._http(
            "POST", f"/api/v1/receipts/{rid}/corrections",
            {"user_id": "rev-exp", "at": ARC_AT, "terms": ["x"]},
        )
        self.assertEqual(st, 403)
        self.assertEqual(body["reason_code"], "ARC_ACCOUNT_EXPIRED")

        st, body = self._http("GET", f"/api/v1/receipts/{rid}/review?user_id=rev-exp&at={ARC_AT}")
        self.assertEqual(st, 403)
        self.assertEqual(body["reason_code"], "ARC_ACCOUNT_EXPIRED")

        st, body = self._http("GET", f"/api/v1/receipts/{rid}/reviews?user_id=rev-exp&at={ARC_AT}")
        self.assertEqual(st, 403)
        self.assertEqual(body["reason_code"], "ARC_ACCOUNT_EXPIRED")

        st, body = self._http("GET", f"/api/v1/reviews/{review_id}?user_id=rev-exp&at={ARC_AT}")
        self.assertEqual(st, 403)
        self.assertEqual(body["reason_code"], "ARC_ACCOUNT_EXPIRED")

        # 撤销账号同样拒绝。
        self._http("POST", "/api/v1/grants",
                   {"user_id": "rev-revoked", "revoked": True,
                    "win_start": "2026-01-01T00:00:00Z", "win_end": "2027-01-01T00:00:00Z",
                    "at": ARC_AT})
        st, body = self._http(
            "POST", f"/api/v1/receipts/{rid}/corrections",
            {"user_id": "rev-revoked", "at": ARC_AT, "terms": ["x"]},
        )
        self.assertEqual(st, 403)
        self.assertEqual(body["reason_code"], "ARC_ACCOUNT_REVOKED")

    def test_http_not_found_and_bad_request(self) -> None:
        self._http("POST", "/api/v1/grants",
                   {"user_id": "rev-ok", "win_start": "2026-01-01T00:00:00Z",
                    "win_end": "2027-01-01T00:00:00Z", "at": ARC_AT})
        rid = self._receipt()

        st, body = self._http(
            "POST", "/api/v1/receipts/TRC-NOPE/corrections",
            {"user_id": "rev-ok", "at": ARC_AT, "terms": ["x"]},
        )
        self.assertEqual(st, 404)
        self.assertEqual(body["error"], "ARC_RECEIPT_NOT_FOUND")

        st, body = self._http(
            "GET", "/api/v1/receipts/TRC-NOPE/review?user_id=rev-ok&at=" + ARC_AT,
        )
        self.assertEqual(st, 404)
        self.assertEqual(body["error"], "ARC_REVIEW_NOT_FOUND")

        st, body = self._http(
            "POST", f"/api/v1/receipts/{rid}/corrections",
            {"user_id": "rev-ok", "at": ARC_AT, "terms": []},
        )
        self.assertEqual(st, 400)
        self.assertIn("ARC_EMPTY_CORRECTIONS", body["error"])

    def test_http_abolition_withdrawal_end_to_end(self) -> None:
        self._http("POST", "/api/v1/grants",
                   {"user_id": "rev-ok", "win_start": "2026-01-01T00:00:00Z",
                    "win_end": "2027-01-01T00:00:00Z", "at": ARC_AT})
        st, qr = self._http(
            "POST", "/api/v1/articles",
            {"text": "避难间加压风道 防烟", "at": ARC_AT, "zone": "", "limit": 5},
        )
        self.assertEqual(st, 200)
        rid = qr["receipt"]["receipt_id"]
        self.assertIn("ARC-2001", qr["receipt"]["item_ids"])

        st, _ = self._http(
            "POST", "/api/v1/restrictions",
            {"article_id": "ARC-2001", "reason": "CODE_SUPERSEDED_ABOLISHED",
             "win_start": "2026-12-01T00:00:00Z", "win_end": "2027-01-01T00:00:00Z",
             "suspended": True, "at": "2026-12-02T09:00:00Z"},
        )
        self.assertEqual(st, 200)

        st, report = self._http(
            "POST", f"/api/v1/receipts/{rid}/corrections",
            {"user_id": "rev-ok", "at": ARC_AT, "limit": 5, "terms": ["防烟"]},
        )
        self.assertEqual(st, 200, report)
        self.assertEqual(report["summary"]["withdrawn_count"], 1)
        self.assertEqual(report["withdrawn"][0]["article_id"], "ARC-2001")
        self.assertEqual(report["withdrawn"][0]["reason_code"], "CODE_SUPERSEDED_ABOLISHED")

        st, reread = self._http("GET", f"/api/v1/receipts/{rid}/review?user_id=rev-ok&at={ARC_AT}")
        self.assertEqual(st, 200)
        self.assertEqual(reread["withdrawn_ids"], ["ARC-2001"])

    def test_http_header_actor_and_receipt_entry_embedded_gate(self) -> None:
        self._http("POST", "/api/v1/grants",
                   {"user_id": "hdr-ok", "win_start": "2026-01-01T00:00:00Z",
                    "win_end": "2027-01-01T00:00:00Z", "at": ARC_AT})
        self._http("POST", "/api/v1/grants",
                   {"user_id": "hdr-exp", "win_start": "2026-01-01T00:00:00Z",
                    "win_end": "2026-12-01T00:00:00Z", "at": "2026-12-01T00:00:00Z"})
        rid = self._receipt()

        # 请求体不带 user_id，改用 X-User-Id 请求头标识账号。
        st, report = self._http(
            "POST", f"/api/v1/receipts/{rid}/corrections",
            {"at": ARC_AT, "terms": ["防烟"]},
            extra_headers={"X-User-Id": "hdr-ok"},
        )
        self.assertEqual(st, 200, report)
        self.assertEqual(report["user_id"], "hdr-ok")

        # Authorization: Bearer 回退同样识别到期账号并拒绝读取。
        st, body = self._http(
            "GET", f"/api/v1/receipts/{rid}/review?at={ARC_AT}",
            extra_headers={"Authorization": "Bearer hdr-exp"},
        )
        self.assertEqual(st, 403)
        self.assertEqual(body["reason_code"], "ARC_ACCOUNT_EXPIRED")

        # 原回执核验入口带到期身份访问内嵌复核结果时同样 403。
        st, body = self._http("GET", f"/api/v1/receipts/{rid}?user_id=hdr-exp&at={ARC_AT}")
        self.assertEqual(st, 403)
        self.assertEqual(body["reason_code"], "ARC_ACCOUNT_EXPIRED")

        # 无身份的既有回执核验保持 200 且内嵌摘要。
        st, chk = self._http("GET", f"/api/v1/receipts/{rid}")
        self.assertEqual(st, 200)
        self.assertIsNotNone(chk.get("citation_review"))


class TestCodeArticleReviewCli(unittest.TestCase):
    """CLI 复核子命令与到期退出码。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = self.tmp_dir / "cli_review.sqlite3"
        store = BuildingCodeLedger(self.db_path)
        load_arc_baseline_seed(store.connection)
        pipe = CodeRelaxPipeline(store)
        _grant(pipe, "cli-rev")
        _grant(pipe, "cli-exp", win_end="2026-12-01T00:00:00Z", at="2026-12-01T00:00:00Z")
        q = pipe.execute_arc_query(
            query_text="避难间加压风道 防烟", at=ARC_AT, zone="", limit=3, user_id="cli-rev"
        )
        self.rid = q["receipt"]["receipt_id"]
        store.close()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run_cli(self, argv: list[str]) -> Tuple[int, Dict[str, Any]]:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = run_arc_cli(["--db", str(self.db_path), *argv])
        return rc, json.loads(buf.getvalue())

    def test_cli_submit_and_read_review(self) -> None:
        rc, out = self._run_cli(
            [
                "review-corrections",
                "--receipt-id", self.rid,
                "--user-id", "cli-rev",
                "--at", ARC_AT,
                "--limit", "3",
                "--term", "余压",
                "--term", "补风口",
            ]
        )
        self.assertEqual(rc, 0, out)
        self.assertTrue(out["review_id"].startswith("REV-"))
        self.assertEqual(out["receipt_id"], self.rid)
        review_id = out["review_id"]

        rc2, read_out = self._run_cli(
            ["review-result", "--receipt-id", self.rid, "--user-id", "cli-rev", "--at", ARC_AT]
        )
        self.assertEqual(rc2, 0, read_out)
        self.assertEqual(read_out["review_id"], review_id)

        rc3, by_id = self._run_cli(
            ["review-result", "--review-id", review_id, "--user-id", "cli-rev", "--at", ARC_AT]
        )
        self.assertEqual(rc3, 0, by_id)
        self.assertEqual(by_id["review_id"], review_id)

    def test_cli_expired_account_returns_error_exit(self) -> None:
        rc, out = self._run_cli(
            [
                "review-corrections",
                "--receipt-id", self.rid,
                "--user-id", "cli-exp",
                "--at", ARC_AT,
                "--term", "x",
            ]
        )
        self.assertEqual(rc, 2)
        self.assertEqual(out["reason_code"], "ARC_ACCOUNT_EXPIRED")

        rc2, out2 = self._run_cli(
            ["review-result", "--receipt-id", self.rid, "--user-id", "cli-exp", "--at", ARC_AT]
        )
        self.assertEqual(rc2, 2)
        self.assertEqual(out2["reason_code"], "ARC_ACCOUNT_EXPIRED")


if __name__ == "__main__":
    unittest.main()
