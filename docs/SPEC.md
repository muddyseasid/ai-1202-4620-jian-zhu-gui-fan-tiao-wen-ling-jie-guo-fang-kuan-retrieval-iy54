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
- `GET /api/v1/receipts/<receipt_id>` → `200 OK`（有效） / `409 Conflict`（世代已漂移） / `404 Not Found`。
- `POST /api/v1/receipts/<receipt_id>/feedback` → `200 OK` / `409 Conflict`（陈旧回执拦截）。

## 4. CLI 子命令约定

- `python3 -m archrelax init-db [--force]`：建表并幂等装载 `sample_data/baseline_seed.json`。
- `python3 -m archrelax status`：打印当前数据库状态与四维世代。
- `python3 -m archrelax search-articles --query "..." [--at ...] [--zone ...]`：执行单次查询并输出结构化 JSON。
- `python3 -m archrelax demo-dirty`：一键演示脏查询退化、零结果轨迹与坏行隔离。
- `python3 -m archrelax stage / publish / restore / verify-receipt / feedback`：直接从终端验证目录发布、回滚与回执防漂移。
