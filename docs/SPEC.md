# 建筑规范条文零结果放宽检索接口与数据契约规范

## 1. 服务定位

- **包名**：`archrelax`
- **使用角色**：设计院审图规范检索员
- **主业务对象**：建筑消防与节能规范复杂条件检索请求
- **主业务结果**：按受控层级放宽并附人工纠偏与现行废止标识的条文清单
- **核心指标字段**：`citation_weight`（标准单位 `weight`，兼容辅助单位 `pct`，换算倍率 `0.01`）
- **业务分区字段**：`code_discipline`

## 2. SQLite WAL 数据表清单

| 表名 | 角色 | 主键 / 唯一约束 |
| --- | --- | --- |
| `arc_edition_ledger` | 四维世代台账（lexicon/catalog/restriction/telemetry） | `PRIMARY KEY (arc_domain_slot)` |
| `arc_lexicon_rules` | 词典映射与生效时间窗规则 | `PRIMARY KEY (arc_rule_id)` |
| `arc_active_articles` | 在线主目录记录 | `PRIMARY KEY (article_id)` |
| `arc_staged_articles` | 暂存待发布批次（坏行已隔离） | `PRIMARY KEY (arc_batch_id, article_id)` |
| `arc_catalog_snapshots` | 历史目录世代全量快照 | `PRIMARY KEY (arc_generation)` |
| `arc_restriction_rules` | 禁售/停权独立约束表（不随目录回滚覆盖） | `PRIMARY KEY (article_id, arc_win_start)` |
| `arc_telemetry_feed` | 双时点（采样/到达）遥测与实验观测流水 | 索引 `(article_id, arc_sampled_at)` |
| `arc_issued_receipts` | 已签发回执与四维世代摘要台账 | `PRIMARY KEY (arc_receipt_id)` |
| `arc_runtime_state` | 授权凭据、Schema 版本与熔断开关状态 | `PRIMARY KEY (arc_state_key)` |
| `arc_citation_reviews` | 放宽回执纠偏词复核记录（待审词、复核报告 JSON、序号） | `PRIMARY KEY (arc_review_id)`，索引 `(arc_receipt_id, arc_created_seq)` |

## 3. HTTP API 端点与状态码

- `GET /healthz` → `200 OK`：返回 WAL 模式、各表计数、四维世代与熔断状态。
- `GET /routes` → `200 OK`：返回全部已注册路由清单。
- `GET /api/v1/editions` → `200 OK`：返回当前四维世代号与有效 Schema。
- `GET|POST /api/v1/articles` → `200 OK`：执行主查询，返回 `matched_articles`、词典解析、可见性决策、召回轨迹、遥测摘要及绑定世代的 `receipt`。
- `POST /api/v1/lexicon` → `200 OK` / `400 Bad Request`：写入或更新词典规则并递增 `lexicon` 世代。
- `POST /api/v1/catalog/stage` → `200 OK`：校验待发布批次，合法行写入暂存表，非法行原样返回至 `rejected`。
- `POST /api/v1/catalog/publish` → `200 OK` / `409 Conflict`：校验 `expected_generation` 乐观锁后签发新世代。
- `POST /api/v1/catalog/restore` → `200 OK` / `409 Conflict`：按历史快照恢复主目录并继续递增目录世代号，保留独立禁售约束。
- `POST /api/v1/restrictions` / `POST /api/v1/grants` / `POST /api/v1/telemetry` → `200 OK`：分别推进 `restriction` / `telemetry` 世代。
- `GET /api/v1/receipts/<receipt_id>` → `200 OK`（有效） / `409 Conflict`（世代已漂移） / `404 Not Found`；存在复核记录时响应内嵌 `citation_review` 摘要，带 `user_id` 且账号到期/撤销时返回 `403 Forbidden`。
- `POST /api/v1/receipts/<receipt_id>/feedback` → `200 OK` / `409 Conflict`（陈旧回执拦截）。
- `POST /api/v1/receipts/<receipt_id>/corrections`（别名 `/review`、`/recheck`、`/correction`、`/citation-review` 等；顶层 `POST /api/v1/reviews` 以 `receipt_id` 字段等价）→ `200 OK` / `400 Bad Request`（纠偏词为空或格式非法） / `403 Forbidden`（账号权限到期或撤销） / `404 Not Found`（回执不存在）。请求体支持 `terms`/`corrections`/`pending_terms`/`words` 等字段别名，词项可为纯词字符串或 `{source, canonical}` 临时映射；`user_id`、`at`（或 `evaluated_at`）、`zone`、`limit` 为可选试查上下文。
- `GET /api/v1/receipts/<receipt_id>/review`（别名 `/result`、`/corrections`、`/recheck`）→ `200 OK` 返回最新复核报告 / `403 Forbidden`（账号权限到期或撤销） / `404 Not Found`（尚无复核结果）；`GET /api/v1/receipts/<receipt_id>/reviews` 列出全部复核记录；`GET /api/v1/reviews/<review_id>` 按复核编号回读。
- 纠偏复核语义：待审词以内存临时规则/追加词仅参与本次试查，**不写入 `arc_lexicon_rules`、不递增 `lexicon` 世代、不签发新回执**；报告对每条原引用给出 `verdicts` 处置——`ARC_CITATION_CARRY_FORWARD_LISTED`（榜内可沿用）、`ARC_CITATION_CARRY_FORWARD_DISPLACED`（仍现行但被新词找回的条文挤出榜单，附 `basis.crowded_by` 依据）、`ARC_CITATION_CARRY_FORWARD_NOT_RECALLED`（仍现行但本次未召回）、`ARC_CITATION_WITHDRAWN`（废止/禁售/生效窗口更新失效，撤下并在 `reason_code`/`reason`/`basis.gate` 说明原因）；`carry_forward`/`usable_articles` 即“可沿用条文和依据”，`withdrawn`/`removed` 为撤下条目，`recovered` 为新词找回的漏检条文，`diverged` 标注新旧榜单是否不一致。
- 复核入口账号闸沿用授权窗口左闭右开 `[win_start, win_end)` 与 `revoked` 标记：到期返回 `ARC_ACCOUNT_EXPIRED`、未生效返回 `ARC_ACCOUNT_NOT_YET_VALID`、撤销返回 `ARC_ACCOUNT_REVOKED`，HTTP 状态码统一 `403`，且读取复核结果与提交纠偏同等拒绝。

## 4. CLI 子命令约定

- `python3 -m archrelax init-db [--force]`：建表并幂等装载 `sample_data/baseline_seed.json`。
- `python3 -m archrelax status`：打印当前数据库状态与四维世代。
- `python3 -m archrelax search-articles --query "..." [--at ...] [--zone ...]`：执行单次查询并输出结构化 JSON。
- `python3 -m archrelax demo-dirty`：一键演示脏查询退化、零结果轨迹与坏行隔离。
- `python3 -m archrelax stage / publish / restore / verify-receipt / feedback`：直接从终端验证目录发布、回滚与回执防漂移。
- `python3 -m archrelax review-corrections --receipt-id <rid> [--term 词 ...] [--input payload.json] [--user-id uid] [--at ...] [--zone ...] [--limit N]`（别名 `review`/`recheck`/`review-receipt`）：提交待审纠偏词并输出原引用复核报告；账号到期/撤销时输出 `ARC_ACCOUNT_PERMISSION_DENIED` 并以退出码 2 拒绝。
- `python3 -m archrelax review-result --receipt-id <rid> [--review-id REV-...] [--user-id uid] [--at ...]`（别名 `review-read`）：回读最新或指定复核结果，同样受账号权限闸约束。
