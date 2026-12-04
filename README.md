> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 建筑规范条文零结果放宽检索（`archrelax`）

面向**设计院审图规范检索员**的纯 Python 3.11 标准库后端服务，围绕**建筑消防与节能规范复杂条件检索请求**提供在线检索、目录暂存发布与回滚、禁售与窗口校验、双时点遥测兼容及回执审计能力，最终输出**按受控层级放宽并附人工纠偏与现行废止标识的条文清单**。

## 核心特性

- **零第三方依赖**：全程仅使用 Python 3.11 标准库（`sqlite3`、`http.server.ThreadingHTTPServer`、`dataclasses`、`argparse`、`unittest`），无需联网装包。
- **持久化状态与版本传播**：内置 SQLite WAL 账本与原子 JSON 回执导出，维护 `lexicon`、`catalog`、`restriction`、`telemetry` 四维世代号。
- **双形态交互**：提供结构化 CLI 子命令与 JSON HTTP API，内置 `sample_data/baseline_seed.json` 与 `sample_data/dirty_scenario.json`。

## 模块结构

- **M1 `clause_rewriter`（纠偏词库与字符偏移）**：应用带版本的人工纠偏词库并精确映射原文字符区间。
- **M2 `codebook_store`（规范条文增量与回滚）**：隔离缺条文编号的坏行，按乐观锁签发或回滚规范世代。
- **M3 `superseded_gate`（现行有效与废止硬锁）**：严格拦截已废止或未实施规范，渐进放宽绝不越过废止锁。
- **M4 `relaxed_retriever`（零结果渐进放宽检索）**：严格零命中时按受控层级（纠偏→放宽非硬条件）渐进召回。
- **M5 `citation_metrics`（审图引用双时点统计）**：读取双时点合规的审图高频引用权重并在冷条文时兜底。
- **M6 `relaxation_ranker`（放宽层级与现行排序）**：优先精确命中再按受控放宽层级与引用权重编排条文。
- **M7 `search_trace`（放宽轨迹回执与锁版）**：完整记录放宽步骤与规范世代，废止清单更新后拒用旧回执。
- **M8 `citation_review`（纠偏词复核原引用）**：审图员从放宽回执提交**仅本次试查**的待审纠偏词，比对新旧榜单，输出可沿用条文与依据、被新词挤出榜单但仍适用的原引用、以及废止规则更新后须撤下的失效条目；复核入口对到期/撤销账号拒绝读取结果与提交纠偏。

## 快速开始

```bash
# 1. 初始化数据并检查状态
PYTHONPATH=src python3 -m archrelax init-db
PYTHONPATH=src python3 -m archrelax status

# 2. 执行常规查询与脏数据退化演示
PYTHONPATH=src python3 -m archrelax search-articles --query "避难间加压风道 防烟" --at "2026-12-02T10:00:00Z"
PYTHONPATH=src python3 -m archrelax demo-dirty

# 3. 启动 HTTP 服务（默认端口 18259）
PYTHONPATH=src python3 -m archrelax serve --host 0.0.0.0 --port 18259
```

### 纠偏词复核原引用（M8）

先为审图员登记有效授权（窗口左闭右开），再用常规查询取得放宽回执，然后提交待审纠偏词做一次性试查：

```bash
# 授权（HTTP）：有效账号窗口覆盖复核时刻
curl -s -X POST http://127.0.0.1:18259/api/v1/grants \
  -H 'Content-Type: application/json' \
  -d '{"user_id":"reviewer-01","role":"审图员","win_start":"2026-01-01T00:00:00Z","win_end":"2027-01-01T00:00:00Z","at":"2026-12-02T10:00:00Z"}'

# 常规检索取得回执 TRC-...
curl -s -X POST http://127.0.0.1:18259/api/v1/articles \
  -H 'Content-Type: application/json' \
  -d '{"query":"避难间加压风道 防烟","at":"2026-12-02T10:00:00Z","zone":"建筑防火","limit":3}'

# 提交待审纠偏词（只参与本次试查，不写入现役词库）
curl -s -X POST http://127.0.0.1:18259/api/v1/receipts/TRC-XXXX/corrections \
  -H 'Content-Type: application/json' \
  -d '{"user_id":"reviewer-01","at":"2026-12-02T10:00:00Z","limit":3,"terms":["余压"]}'

# 回读最新复核结果（账号到期返回 403）
curl -s 'http://127.0.0.1:18259/api/v1/receipts/TRC-XXXX/review?user_id=reviewer-01&at=2026-12-02T10:00:00Z'
```

CLI 等价入口：`python3 -m archrelax review-corrections --receipt-id TRC-XXXX --user-id reviewer-01 --term 余压` 与 `review-result --receipt-id TRC-XXXX --user-id reviewer-01`。报告中 `carry_forward`/`usable_articles` 给出可沿用条文及 `basis` 依据，`crowded_out` 标注被挤出榜单但仍适用的原引用及挤入者，`withdrawn` 给出废止撤下原因，`recovered` 为新词找回的漏检条文。

## 运行测试

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
pytest -q
```

## Docker Compose 部署

```bash
docker compose up -d --build
curl -s http://127.0.0.1:18259/healthz
```

更多契约与运维细节请参阅 `docs/SPEC.md`、`docs/DEPTH.md` 与 `docs/RUNBOOK.md`。
