# 建筑规范条文零结果放宽检索架构与工程深度登记

- **所属领域**：AI/ML — 搜索与推荐（零结果查询渐进放宽与人工纠偏词库）
- **服务角色**：面向设计院审图规范检索员，承接建筑消防与节能规范复杂条件检索请求并输出按受控层级放宽并附人工纠偏与现行废止标识的条文清单
- **运行依赖**：Python 3.11 纯标准库（零第三方依赖），持久化基于 SQLite WAL 与原子 JSON 导出
- **跨模块版本传播**：词典（lexicon）、目录（catalog）、限制/授权（restriction）、遥测（telemetry）四维世代号经 SQLite 台账单调推进，并在回执核验与反馈提交时严格校对

## 功能模块

| 编号 | 模块名称 | 职责摘要 | 核心文件 | 验证测试 |
| --- | --- | --- | --- | --- |
| M1 | 纠偏词库与字符偏移 | 应用带版本的人工纠偏词库并精确映射原文字符区间。 | `src/archrelax/clause_rewriter/contracts.py`, `src/archrelax/clause_rewriter/override_lexicon.py`, `src/archrelax/clause_rewriter/service.py` | `tests/test_clause_rewriter.py` |
| M2 | 规范条文增量与回滚 | 隔离缺条文编号的坏行，按乐观锁签发或回滚规范世代。 | `src/archrelax/codebook_store/contracts.py`, `src/archrelax/codebook_store/standard_delta.py`, `src/archrelax/codebook_store/service.py` | `tests/test_codebook_store.py` |
| M3 | 现行有效与废止硬锁 | 严格拦截已废止或未实施规范，渐进放宽绝不越过废止锁。 | `src/archrelax/superseded_gate/contracts.py`, `src/archrelax/superseded_gate/abolish_guard.py`, `src/archrelax/superseded_gate/service.py` | `tests/test_superseded_gate.py` |
| M4 | 零结果渐进放宽检索 | 严格零命中时按受控层级（纠偏→放宽非硬条件）渐进召回。 | `src/archrelax/relaxed_retriever/contracts.py`, `src/archrelax/relaxed_retriever/step_relax.py`, `src/archrelax/relaxed_retriever/service.py` | `tests/test_relaxed_retriever.py` |
| M5 | 审图引用双时点统计 | 读取双时点合规的审图高频引用权重并在冷条文时兜底。 | `src/archrelax/citation_metrics/contracts.py`, `src/archrelax/citation_metrics/reference_feed.py`, `src/archrelax/citation_metrics/service.py` | `tests/test_citation_metrics.py` |
| M6 | 放宽层级与现行排序 | 优先精确命中再按受控放宽层级与引用权重编排条文。 | `src/archrelax/relaxation_ranker/contracts.py`, `src/archrelax/relaxation_ranker/tier_ranker.py`, `src/archrelax/relaxation_ranker/service.py` | `tests/test_relaxation_ranker.py` |
| M7 | 放宽轨迹回执与锁版 | 完整记录放宽步骤与规范世代，废止清单更新后拒用旧回执。 | `src/archrelax/search_trace/contracts.py`, `src/archrelax/search_trace/relax_audit.py`, `src/archrelax/search_trace/service.py` | `tests/test_search_trace.py` |
| M8 | 纠偏词复核原引用 | 从放宽回执提交仅本次试查的待审词，比对新旧榜单，给出可沿用条文与依据、挤出依据与废止撤下原因，并对复核入口做账号到期闸。 | `src/archrelax/citation_review/contracts.py`, `src/archrelax/citation_review/review_diff.py`, `src/archrelax/citation_review/service.py` | `tests/test_citation_review.py` |

## 深度陷阱登记表

| 陷阱编号 | 业务边界与故障场景 | 处理位置 | 验证测试 |
| --- | --- | --- | --- |
| TRAP-19 | 禁售与授权有效窗口严格按左闭右开 [start, end) 判定，起止边界不误放也不误杀 | `src/archrelax/superseded_gate/abolish_guard.py` | `tests/test_superseded_gate.py::TestCodeArticleRestriction::test_half_open_window_boundary` |
| TRAP-23 | 目录发布与回滚校验预期世代号（乐观锁），冲突返回冲突异常，回滚时世代继续单调递增 | `src/archrelax/codebook_store/service.py` | `tests/test_codebook_store.py::TestCodeArticleCatalog::test_optimistic_lock_and_monotonic_restore` |
| TRAP-25 | 输入含全角字符或 Unicode 组合音标时先做规范化匹配，并精确回溯原始字符偏移区间 | `src/archrelax/clause_rewriter/override_lexicon.py` | `tests/test_clause_rewriter.py::TestCodeArticleLexicon::test_unicode_nfkc_preserves_char_spans` |
| TRAP-26 | 回执与审计快照经临时文件刷盘后原子替换写入，服务重启后可完整回读状态 | `src/archrelax/search_trace/relax_audit.py` | `tests/test_search_trace.py::TestCodeArticleAudit::test_atomic_receipt_export_and_reload` |
| TRAP-35 | 回执绑定词典/目录/限制/遥测四维世代摘要，任一上游变更后沿用旧回执立即拦截 | `src/archrelax/search_trace/service.py` | `tests/test_search_trace.py::TestCodeArticleAudit::test_stale_receipt_rejected_after_mutation` |
| TRAP-42 | 结合词条倒排与代码编码双路召回并采用倒数秩融合（RRF）生成稳定候选集 | `src/archrelax/relaxed_retriever/step_relax.py` | `tests/test_relaxed_retriever.py::TestCodeArticleRecall::test_dual_channel_rrf_fusion` |
| TRAP-43 | 禁售/停权规则独立于目录快照持久化，目录回滚至旧世代后不会复活已禁售项 | `src/archrelax/superseded_gate/service.py` | `tests/test_superseded_gate.py::TestCodeArticleRestriction::test_restriction_survives_catalog_restore` |
| TRAP-45 | 严格匹配无命中时按预设层级记录放宽轨迹或返回明确零结果/拒答状态码 | `src/archrelax/relaxed_retriever/step_relax.py` | `tests/test_relaxed_retriever.py::TestCodeArticleRecall::test_zero_result_or_relaxation_trace` |
| TRAP-50 | 监测实验分组流量配比偏斜（SRM）及异常失败率，超阈值立即触发护栏告警与熔断 | `src/archrelax/citation_metrics/reference_feed.py` | `tests/test_citation_metrics.py::TestCodeArticleTelemetry::test_srm_guardrail_breach_detection` |
| TRAP-53 | 上游词典、目录、禁售或遥测任一变更均推进对应世代位并向回执与审计模块实时传播 | `src/archrelax/search_trace/service.py` | `tests/test_search_trace.py::TestCodeArticleAudit::test_edition_vector_propagation` |
| TRAP-54 | 脏查询、空白字符或过期凭据进入请求链时优雅退化并返回清晰可观测状态，不崩溃 | `src/archrelax/clause_rewriter/service.py` | `tests/test_clause_rewriter.py::TestCodeArticleLexicon::test_dirty_query_graceful_degradation` |
| TRAP-56 | 待审纠偏词只以内存临时规则/追加词参与一次性试查，绝不写入 `arc_lexicon_rules`、不推进 lexicon 世代、不签发新回执；在线检索照用现役词库且回执编号不变 | `src/archrelax/citation_review/review_diff.py` | `tests/test_citation_review.py::TestCodeArticleCitationReviewPipeline::test_pending_words_do_not_change_online_search` |
| TRAP-57 | 新词找回漏检条文的同时可能把仍现行适用的原引用挤出榜单截断位；复核必须把该原引用判为 `carry_forward_displaced` 并附 `crowded_by`/分数/召回位次依据，而非误判失效 | `src/archrelax/citation_review/review_diff.py` | `tests/test_citation_review.py::TestCodeArticleCitationReviewPipeline::test_new_words_recover_missed_and_displace_original_with_basis` |
| TRAP-58 | 复核入口读取复核结果与提交纠偏都强制账号授权窗口左闭右开校验；到期 `ARC_ACCOUNT_EXPIRED`、撤销 `ARC_ACCOUNT_REVOKED` 一律 403，且被拒提交不落复核记录 | `src/archrelax/citation_review/service.py` | `tests/test_citation_review.py::TestCodeArticleCitationReviewHttp::test_http_expired_account_read_and_submit_403` |
| TRAP-59 | 复核以现行废止/禁售规则重新判定原引用：废止规则更新命中后该条判 `ARC_CITATION_WITHDRAWN` 撤下，`reason_code` 与规则窗口写入 `basis.gate`；旧回执世代漂移不阻断复核 | `src/archrelax/citation_review/review_diff.py` | `tests/test_citation_review.py::TestCodeArticleAbolitionWithdrawal::test_abolition_rule_update_withdraws_original_citation_with_reason` |
