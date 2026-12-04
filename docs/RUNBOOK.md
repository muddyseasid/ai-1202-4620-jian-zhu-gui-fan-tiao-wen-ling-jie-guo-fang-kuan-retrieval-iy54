# 建筑规范条文零结果放宽检索运行与验收手册

## 1. 本地直接运行（零装包）

```bash
PYTHONPATH=src python3 -m archrelax init-db --force
PYTHONPATH=src python3 -m archrelax status
PYTHONPATH=src python3 -m archrelax search-articles --query "避难间加压风道 防烟" --at "2026-12-02T10:00:00Z"
PYTHONPATH=src python3 -m archrelax demo-dirty
```

## 2. 本地测试验证

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
pytest -q
```

## 3. 容器化启动与重启持久化检查

```bash
docker compose up -d --build
curl -s http://127.0.0.1:18259/healthz
curl -s http://127.0.0.1:18259/routes
docker compose restart
curl -s http://127.0.0.1:18259/api/v1/editions
docker compose down -v --remove-orphans
```

## 4. 常见问题排查

- **409 冲突（目录发布或回滚失败）**：先请求 `GET /api/v1/editions` 获取最新 `catalog` 世代号，再填入 `expected_generation`。
- **409 陈旧回执（反馈被拒）**：词典、目录、禁售约束或遥测读数之一发生过更新，需重新调用 `/api/v1/articles` 获取新回执。
- **SQLite 路径覆盖**：通过环境变量 `ARCHRELAX_DB_PATH` 或命令行 `--db` 指定独立数据文件路径。

## 5. 纠偏词复核原引用（M8）

- 流程：常规查询取得 `TRC-...` 放宽回执 → `POST /api/v1/grants` 登记审图员授权 → `POST /api/v1/receipts/<rid>/corrections` 提交待审纠偏词 → `GET /api/v1/receipts/<rid>/review` 回读报告。
- **待审词隔离**：复核只在内存中叠加临时规则/追加词并落 `arc_citation_reviews` 台账；`arc_lexicon_rules` 与 `lexicon` 世代不变，随后的在线检索结果与回执编号保持一致。
- **处置含义**：`carry_forward_listed` 榜内可沿用；`carry_forward_displaced` 仍现行但被新词找回条文挤出截断位（看 `basis.crowded_by`）；`withdrawn` 已被废止/禁售/窗口规则撤下（看 `reason_code` 与 `basis.gate`）；`recovered` 为本次找回的漏检条文。
- **403 `ARC_ACCOUNT_EXPIRED` / `ARC_ACCOUNT_REVOKED`**：复核入口读写均校验授权窗口 `[win_start, win_end)` 与 `revoked`；请用 `/api/v1/grants` 刷新有效窗口或换有效账号，到期账号的提交不会产生复核记录。
- **404 `ARC_REVIEW_NOT_FOUND`**：该回执尚无复核记录，先调用 corrections 提交；`ARC_RECEIPT_NOT_FOUND` 表示回执编号不存在。
