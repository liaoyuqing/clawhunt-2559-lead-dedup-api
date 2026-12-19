# clawhunt-2559-lead-dedup-api

会员空间平台 · 线索查重接口与合并/关联/排除动作（工单 S5-SAI-017）。

模块在会员空间线索池里做三件事：召回疑似重复线索、给出分级候选列表、把业务员的处理动作
（合并 / 关联 / 排除 / 暂缓）落到自己的数据表，并把合并请求交给 CRM 侧执行字段级合并。
本模块从不直接改写 CRM 线索字段。

## 1. 本单范围与实现对照

| 需求条目 | 实现位置 | 说明 |
| --- | --- | --- |
| POST /api/sai/leads/{lead_id}/dedup 执行召回 | `app/api/dedup.py`、`app/services/dedup.py` | 规则召回后若存在 `needs_ai` 候选，写一条 `lead_dedup` 任务入队并返回 `queued`；无候选返回 `no_duplicates`；纯规则命中返回 `completed` |
| 新线索创建复用 lead.created 事件 | `app/services/events.py`、`app/services/dedup.py` | 创建接口发布 `lead.created`，事件总线订阅者复用同一套召回逻辑 |
| GET /api/sai/leads/{lead_id}/duplicates | `app/services/dedup.py` | 合并规则关系与 AI 判定，按 exact → same_entity → affiliated → uncertain 排序，排除已处理与未到期暂缓 |
| POST .../duplicates/{candidate_id}/resolve | `app/services/resolve.py` | merge / link / not_duplicate / later 四个动作 |
| L1 与 L2 复核 | `app/services/resolve.py` | 普通 resolve 即业务员复核（L1）；merge 对象是已签约客户时挂起为 L2，招商主管审批后才提交合并请求 |
| 审计日志 | `app/services/audit.py` | 每次召回与处理都写一行：操作人、角色、动作、候选对、AI relation 与置信度、规则关系、明细 |
| sai_dedup_exclusion 模型与迁移 | `app/models.py`、`migrations/versions/0002_dedup_core.py` | 有序对唯一约束，not_duplicate 后同一对不再出现 |
| CRM 合并接口桩 | `app/services/crm_client.py` | 本地桩返回 `crm-mrg-*` 请求号；真实环境通过环境变量切换 |
| 接口测试与 README | `tests/`、`README.md` | 66 条 pytest 用例、openapi 导出、冒烟脚本与证据 |

## 2. 技术栈与目录

- Python 3.11+，FastAPI 0.115，SQLAlchemy 2.0，Alembic 1.14，pydantic v2，pytest 8。
- 开发与测试默认内存 SQLite；设置 `SAI_DATABASE_URL` 为 PostgreSQL 连接串后，同一套 66 条用例改跑在 PostgreSQL 16 上（驱动 psycopg 3）。

```
app/
  api/dedup.py          接口层（召回、候选列表、处理、复核、审计、队列运维）
  services/             召回规则、AI 桩、CRM 桩、事件总线、队列、审计
  models.py             9 张业务表（含 sai_dedup_exclusion）
  schemas.py            请求/响应模型
  config.py             环境变量配置
migrations/versions/    0001 线索投影、0002 查重核心表
scripts/                冒烟脚本、openapi 导出、仓库卫生扫描
tests/                  66 条接口/单元/迁移/契约/卫生用例
docs/                   证据（运行日志、openapi、走查日志、迁移日志、验收矩阵）
```

## 3. 依赖与运行环境

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python -m alembic upgrade head
.venv/Scripts/python -m uvicorn app.main:app --port 8000
```

配置全部来自环境变量（不写死、不入库、不提交密钥）：

| 变量 | 默认值 | 用途 |
| --- | --- | --- |
| `SAI_DATABASE_URL` | `sqlite+pysqlite:///./sai_dedup.db` | 数据库连接；生产示例 `postgresql+psycopg://<user>:<secret>@<host>:5432/<db>` |
| `SAI_ORG_ID` | `org-demo-space` | 本模块服务的会员空间组织 |
| `SAI_SITE_ID` | `site-demo-a` | 站点标识，写入所有业务行 |
| `SAI_CRM_MODE` | `stub` | `stub` 用本地桩，`http` 走真实 CRM 合并接口 |
| `SAI_CRM_BASE_URL` | 空 | CRM 合并接口地址（`SAI_CRM_MODE=http` 时必填） |
| `SAI_AI_MODE` | `stub` | `stub` 用本地判定桩，`http` 走 AI 网关 |
| `SAI_AI_GATEWAY_URL` | 空 | AI 网关地址（`SAI_AI_MODE=http` 时必填） |
| `SAI_DEDUP_FUZZY_THRESHOLD` | `0.72` | 名称相似度进入 uncertain 的阈值 |
| `SAI_DEDUP_DEFER_DAYS` | `7` | `later` 动作的暂缓天数 |
| `SAI_DEDUP_LEVEL2_ROLES` | `supervisor` | 可审批 L2 的角色，逗号分隔 |

### 3.1 在 PostgreSQL 16 上跑迁移与全部测试（第 1 次返修）

```bash
export SAI_DATABASE_URL='postgresql+psycopg://postgres@<pg16-host>:15433/a0_2559_r1'
.venv/Scripts/python -m alembic upgrade head
.venv/Scripts/python -m alembic current          # 0002_dedup_core (head)
.venv/Scripts/python -m alembic downgrade base   # 验证可回退
.venv/Scripts/python -m alembic upgrade head
.venv/Scripts/python -m pytest -q
```

- 未设置 `SAI_DATABASE_URL` 时，每条用例仍使用独立的内存 SQLite，行为与返修前一致。
- 设置 PostgreSQL URL 后，`tests/conftest.py` 的 `engine` fixture 对每条用例执行 `drop_all` + `create_all` 并清理 `alembic_version`，共享同一个库时用例仍互相隔离；pytest 结束摘要打印后端驱动与 `select version()` 的结果。
- `tests/test_migration.py` 的 3 条迁移用例由 Alembic 子进程直接驱动该 PostgreSQL 库：先清空到 base，再 `upgrade head` 校验 9 张业务表以及 `sai_dedup_exclusion`、`sai_dedup_candidate` 的唯一约束；`downgrade base` 后校验表已删除；`heads` 校验单头。
- 实测（PostgreSQL 16.16）：`alembic upgrade head` 退出码 0，`current` 为 `0002_dedup_core (head)`；`downgrade base` 后仅剩 `alembic_version`，业务表 0 张；再 `upgrade head` 恢复 9 张业务表。全量 pytest 见 `docs/pg16-test-run.log`，迁移输出见 `docs/migration.log` 与 `docs/pg16-migrate.log`。

## 4. 接口

### 4.1 POST /api/sai/leads/{lead_id}/dedup

对指定线索立即召回。响应 `status` 三种取值：

- `no_duplicates`：候选池为空；
- `queued`：存在需要 AI 判定的候选，已写入 `lead_dedup` 任务，`task_id` 可查任务状态；
- `completed`：全部候选由规则定性，无需 AI。

响应同时带 `run_id`、`candidate_count`、`ai_needed_count` 与本次候选 `items`。

### 4.2 GET /api/sai/leads/{lead_id}/duplicates

返回当前候选列表。每条候选含 `tier`（exact / same_entity / affiliated / uncertain）、
`rule_relation`、`rule_hits`、`name_similarity`、AI 判定结果（`ai_status`、`ai_relation`、
`ai_confidence`）与处理状态（`status`、`deferred_until`）。列表按 tier 优先级排序，
`counts` 给出各档数量；已 `resolved` 的候选与未到期 `deferred` 候选不出现。

### 4.3 POST /api/sai/leads/{lead_id}/duplicates/{candidate_id}/resolve

请求体：`{"action": "merge|link|not_duplicate|later", "note": "...", "merge_fields": {...}}`。

| 动作 | 行为 | 响应 |
| --- | --- | --- |
| `merge` | 调 CRM 合并接口提交**请求**，字段级合并由 CRM 执行，本模块不改任何 CRM 字段；对象是已签约客户时转 L2 | `resolved` + `crm_request_id`，或 `pending_review` + `review_task_id` |
| `link` | 建关联主体关系 `sai_lead_relation` | `resolved` |
| `not_duplicate` | 写 `sai_dedup_exclusion`（有序对唯一），同对今后不再提示 | `resolved` |
| `later` | 暂缓 `SAI_DEDUP_DEFER_DAYS` 天，到期重新出现 | `deferred` + `deferred_until` |

重复处理同一候选返回 409 `candidate_not_open`；线索或候选不属于该组织返回 404 `not_found`。

### 4.4 复核与辅助接口

- `POST /api/sai/dedup/review-tasks/{task_id}/decision`：L2 复核，`{"decision": "approve|reject"}`，仅 `SAI_DEDUP_LEVEL2_ROLES` 内角色可调，其他角色 403。
- `GET /api/sai/leads/{lead_id}/dedup/audit`：审计读模型，按时间倒序，`limit` 上限 200。
- `GET /api/sai/dedup/tasks/{task_id}`：`lead_dedup` 任务状态。
- `POST /api/sai/dedup/tasks/drain`：队列运维钩子，同步处理待办任务（worker 也可调用）。
- `GET /healthz`：健康检查。

## 5. 召回规则与分级

召回先走带索引的 SQL 预筛（规范名等值、规范名前 4 字前缀、统一社会信用代码、电话、邮箱、
公司域名、集团编号），再对命中的每一对做规则判定：

| tier | 命中条件 | AI |
| --- | --- | --- |
| `exact` | 信用代码相同，或公司名相同且地址相同 | 不需要 |
| `same_entity` | 公司名相同、电话相同、邮箱相同 | 不需要 |
| `affiliated` | 集团编号相同，或公司域名相同（免费邮箱域不计） | 不需要 |
| `uncertain` | 名称相似度 ≥ 阈值且无强键命中 | 需要 |

名称相似度 = 去括号去后缀后的字符级相似度，包含关系给固定 0.92，否则用 difflib 比值。
AI 桩按置信度回填：≥0.90 判 `same_entity`，≥0.80 判 `affiliated`，其余 `uncertain`；
AI 结果只提升 tier 或保持，不会把规则确证的 exact 降级。

## 6. 数据表

`sai_lead`（CRM 线索投影）、`sai_dedup_run`、`sai_dedup_candidate`、`sai_dedup_exclusion`、
`sai_dedup_task`、`sai_dedup_review_task`、`sai_merge_request`、`sai_lead_relation`、`sai_audit_log`。
每张表都带 `id`(UUID)、`org_id`、`site_id`、`created_at`、`created_by`、`updated_at`、`deleted_at`。

`sai_dedup_exclusion` 关键列：

| 列 | 类型 | 说明 |
| --- | --- | --- |
| `lead_id_a` / `lead_id_b` | UUID | 规范化有序对，`a < b`，唯一约束 `uq_sai_dedup_exclusion_pair` |
| `reason` | varchar(240) | 业务员填写的排除原因 |
| `source` | varchar(40) | 默认 `dedup_resolve` |

迁移：`alembic upgrade head` 从空库建 9 张表；`alembic downgrade base` 可回退。

## 7. 与其他单的对接点

依赖项均以桩实现，替换点集中在 `app/services/`，接口签名不变即可切换：

- **S2-CRM**：`app/services/crm_client.py`。`StubCrmClient.submit_merge` 返回 `crm-mrg-*` 请求号；`SAI_CRM_MODE=http` 时改用 `HttpCrmClient`，向 `SAI_CRM_BASE_URL` 发 POST，字段级合并规则由 CRM 决定。线索字段在本模块只读，`sai_lead` 是 CRM 线索的投影表。
- **S2-IAM**：`app/api/dedup.py` 的 `get_actor`。当前从网关注入的 `X-Actor-Id` / `X-Actor-Role` 头取操作人，接入 IAM 后改为解析网关签发的身份上下文，`Actor` 结构不变。
- **S2-AUDIT**：`app/services/audit.py`。本地 `sai_audit_log` 是审计 outbox，平台审计服务按 `created_at` 增量拉取后写入统一审计库。
- **S5-GW**：网关负责鉴权、限流与路由，本服务只暴露 `/api/sai/**` 与 `/healthz`，不自行实现网关职责。

## 8. 队列

召回命中需要 AI 判定的候选时写 `sai_dedup_task`（`task_type=lead_dedup`，状态 `queued`），
接口用 FastAPI `BackgroundTasks` 在响应后立即 drain，测试环境里响应体仍是 `queued` 而任务已完成。
生产可把 drain 换成独立 worker 轮询 `sai_dedup_task`，`POST /api/sai/dedup/tasks/drain` 保留为
手动补跑入口。任务失败会记录 `last_error` 并保留重试计数。

## 9. 测试与证据

```bash
# 默认：内存 SQLite，66 条
.venv/Scripts/python -m pytest -q

# PostgreSQL 16：先迁移（含 downgrade 校验），再跑同一套 66 条
export SAI_DATABASE_URL='postgresql+psycopg://postgres@<pg16-host>:15433/a0_2559_r1'
.venv/Scripts/python scripts/migration_evidence.py
.venv/Scripts/python -m pytest -q

.venv/Scripts/python scripts/export_openapi.py
.venv/Scripts/python scripts/smoke_demo.py --log docs/api-walkthrough.log
.venv/Scripts/python scripts/hygiene_scan.py
```

`scripts/migration_evidence.py` 在设置 `SAI_DATABASE_URL` 时对 PostgreSQL 执行 upgrade / current / heads / 表与唯一约束检查 / downgrade / 再 upgrade，并写 `docs/migration.log`；未设置时回退到一次性 SQLite 文件。

干净副本复现：把仓库复制到新目录（不带 `.venv` 与缓存），执行 `python -m venv .venv`、
`pip install -r requirements.txt`、`python -m pytest -q`，结果见 `docs/clean-run.log`。

证据文件：

| 文件 | 内容 |
| --- | --- |
| `docs/test-run.log` | 默认内存 SQLite 路径的全量 pytest 输出与通过数（返修后回归） |
| `docs/pg16-test-run.log` | 设置 `SAI_DATABASE_URL` 后 PostgreSQL 16.16 上的全量 pytest 原始输出，含 `select version()`、后端驱动与通过数 |
| `docs/migration.log` | `scripts/migration_evidence.py` 在 PostgreSQL 16.16 上生成的迁移证据：upgrade head、current、heads、表与唯一约束、downgrade base、再 upgrade |
| `docs/pg16-migrate.log` | PostgreSQL 16.16 上 `alembic upgrade head` / `downgrade base` 与系统目录（表、唯一约束、索引）查询的原始输出 |
| `docs/openapi.json` | 服务实际导出的 OpenAPI 文档 |
| `docs/api-walkthrough.log` | 11 步端到端走查，含真实请求/响应值 |
| `docs/hygiene-scan.log` | 禁用词、密钥前缀、裸 IP、预留标记扫描结果 |
| `docs/evidence/ac-matrix.csv` | 需求条目 × 产物 × 证据对照 |
| `docs/clean-run.log` | 独立副本重建虚拟环境后的依赖安装、66 条测试与卫生扫描结果 |

## 10. 已知边界

- 默认配置与未设置 `SAI_DATABASE_URL` 的测试仍跑内存 SQLite；设置 `SAI_DATABASE_URL` 后，迁移与全部 66 条用例已在 PostgreSQL 16.16 上实跑通过（见 `docs/pg16-test-run.log`、`docs/pg16-migrate.log`）。pgvector 与 Redis 本单未使用；真实并发与压力测试未做。
- AI 判定当前是确定性桩，阈值与档位映射写在 `app/services/ai_judge.py`，接真实网关时只替换该文件。
- 召回预筛前缀固定 4 字，超长名称的前缀噪声用相似度阈值兜底；如线索量级上升，可把前缀检索换成 pg_trgm 索引。
- LLM 判定的最终一致性与重试由队列负责，单次 HTTP 请求内不阻塞等待 AI。

## 11. 返修记录（第 1 次）

- [major] 统一技术约定 PostgreSQL 16（接口测试）：原 `tests/conftest.py` 固定内存 SQLite，迁移用例与 `docs/migration.log` 也只在 SQLite 上跑过。现测试可通过 `SAI_DATABASE_URL` 连接 PostgreSQL 16；未设置时行为不变。`tests/test_migration.py` 的 upgrade / downgrade 在 PostgreSQL 上真实执行，`scripts/migration_evidence.py` 同步支持 PostgreSQL 并增加 downgrade 校验。实测 PostgreSQL 16.16：迁移 upgrade/downgrade 均退出码 0，全量 66 条 pytest 通过；默认 SQLite 路径 66 条同样通过。证据：`docs/pg16-migrate.log`、`docs/pg16-test-run.log`、`docs/migration.log`、`docs/test-run.log`。接口、业务逻辑与表结构未改动。
