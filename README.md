# 云脉 Yunmai

云脉是“数据库故障诊断与受控恢复”的最小可运行项目。第 7 步完成 S1 真实只读
证据接入协议、资源白名单、查询预算、分页与部分失败语义，以及四类来源适配接口；
未注册真实客户端，默认仍为 S0，真实联网、MaaS 和真实动作保持关闭。

当前默认仅使用 SQLite 与进程内缓存，不需要云账号、第三方 Python 包或模型调用。所有模拟数据均由本地代码生成，费用为 **¥0**。

## 参赛提交状态

- 团队：逐光者2456
- 项目：云脉——基于华为云的数据中心异常诊断智能体
- 候选版本：`v1.0.0-final-candidate`
- 默认模式：`S0-offline`
- 自动化测试：`87/87` 通过
- 公网 Demo：<http://121.36.70.93:8080>
- 云端存储：真实 RDS MySQL + DCS Redis
- MaaS 调用、真实恢复动作：均为 `0`
- 许可证：MIT
- CodeArts 实际操作截图：已归档并脱敏；精确任务/构建/部署编号仍需补录

提交 ZIP、SHA-256、文件清单和最终检查表由 `python scripts\build_submission.py` 与
`python scripts\fresh_environment_check.py` 生成到 `dist/`。Git 推送和比赛平台提交
需要人工确认账号、远端与授权。

云端验收证据见
[competition-step04-cloud-deployment-complete.md](evidence/competition-step04-cloud-deployment-complete.md)。
云端部署资源由 CodeArts 创建，应用运行在华为云 S0 模拟诊断模式：业务数据真实写入
RDS/Redis，故障遥测和恢复动作仍为合成/模拟数据。健康响应中的
`cloud_resources_created=false` 表示“应用自身没有创建云资源”，不代表实际环境
没有云资源。

## 文档入口

- [API 参考](docs/api-reference.md)
- [安装、运行与使用](docs/getting-started.md)
- [系统架构](docs/architecture.md)
- [部署说明](docs/deployment-ai-developer-space-devbridge.md)
- [华为云容器部署与验收](deploy/cloud/README.md)
- [测试与验收](docs/testing-and-acceptance.md)
- [安全边界](docs/security-boundaries.md)
- [成本与资源门禁](docs/cost-gate-and-release.md)
- [演示材料、截图与录制脚本](demo/README.md)
- [第三方声明](THIRD_PARTY_NOTICES.md)
- [原创贡献与生成内容说明](CONTRIBUTORS.md)
- [提交检查表](SUBMISSION_CHECKLIST.md)

## 第 3 步能力

- `app-release-regression`：应用发布后 CPU/内存持续增长，触发容器重启和调用超时。
- `rds-slow-query`：新增慢 SQL 长时间占用连接，导致 RDS 连接池耗尽、错误率和响应时间上升。
- 每个场景生成 `CES` 指标、`LTS` 日志、`AOM` 调用链和 `CTS` 变更数据。
- 自动执行数据清洗、无效/重复样本剔除、密钥脱敏、告警指纹聚合、变更前后窗口关联和证据提取。
- 诊断结果建立故障事件，生命周期覆盖 `open → diagnosing → awaiting_approval → recovering → resolved / rolled_back`，并支持 `awaiting_manual_review`、`cancelled`。
- 离线编排只消费第 2 步已脱敏的四类证据，不读取原始遥测、不调用 MaaS；低置信度自动转人工复核。
- 两类故障均生成影响范围、模拟动作、回滚方法和恢复验证条件。
- 审批人必须不同于申请人；审批过期写为 `expired`，重复决策和执行冲突返回 `409`。
- 支持 dry-run、幂等重试、模拟恢复指标合成和独立验证；验证失败自动恢复模拟快照。
- 恢复动作只更新模拟注入状态和演练记录，不会重启真实容器、修改 RDS 参数、执行 SQL 或操作云资源。
- 诊断与处置写入可切换的 SQLite/MySQL；运行状态、告警去重和恢复幂等使用可切换的内存/Redis 缓存。
- 前端控制台可分别演示两类故障的正向恢复和残留异常回滚。
- 不调用 MaaS，不访问真实 RDS/Redis/CES/LTS/AOM/CTS，不创建任何付费云资源。

## 第 4 步 S0 离线多 Agent 基线

- 默认由 `master-control-agent` 编排指标、日志、拓扑、变更、SOP 五类专家 Agent。
- 五类专家均使用确定性 Mock 适配器，只消费第 2 步已持久化的脱敏证据。
- SOP Agent 从本地 `agent/knowledge/sops.json` 检索两类故障的示例知识。
- 处置评估持久化完整 `agent_trace`、专家输入边界和 `sop_matches`。
- 所有参与者标记为 `offline_simulated_non_production`，明确不是生产身份。
- `GET /api/agents/topology` 可查看 Agent 结构、适配器和离线边界。
- MaaS 真实调用门禁保留且默认关闭；第 4 步不联网、费用为 `¥0`。

详细说明：[S0 离线多 Agent 基线](docs/agent-fabric-s0.md)。

## 第 5 步 S0 可视化驾驶舱与安全处置

- 两类故障支持一键注入、诊断、Agent 研判、独立审批、dry-run 和模拟恢复/回滚。
- 驾驶舱展示主控与五类专家的运行状态、摘要和进度，轨迹来自本地运行缓存和持久化 `agent_trace`。
- CES、LTS、AOM、CTS 四类证据各有独立面板，并显示合成数据标识、摘要与校验和。
- 每类故障提供 Top-3 根因候选、支持信号和反证，处置动作附带风险等级、风险说明和缓解措施。
- 后端继续强制申请人不能自审、审批过期不能执行、独立验证失败必须回滚。
- 增加仅限默认离线模式的审批过期演示接口，事件进入 `cancelled` 并写入审计时间线。
- 页面顶部、状态带和页脚持续标识 `SIMULATED DATA`、`REAL ACTIONS 0`、`MaaS 0 calls` 和 `¥0`。
- 无头 Edge 验收覆盖正常恢复、残留异常回滚、桌面和 `390 × 844` 移动视口。

详细说明：[S0 可视化驾驶舱与安全处置](docs/cockpit-and-safety-step05.md)。

## 第 6 步 S1 接入就绪与安全边界

- 默认执行模式为 `s0_offline`，只使用本地 SQLite、内存缓存和离线 Mock Transport。
- 新增 `ExecutionMode`、`CapabilityManifest` 和启动前 `preflight`；响应头与健康接口从实际能力生成。
- 新增 `EvidenceCollector`、`EvidenceTransport` 协议及 `OfflineMockTransport`，四类证据先清洗、脱敏和校验，再写入通用证据集合表。
- 启动不再自动建表：管理员通过 `python scripts\migrate.py` 显式迁移，应用启动只校验 schema `004`。
- 可绕过独立验证的旧 `/api/incidents/{incident_id}/recoveries` HTTP 路由已废弃并返回 `410`。
- 新增仅用于边界验证的非生产 Header 身份/角色桩和统一 API 限流桩，不构成 IAM、SSO、签名审批或生产鉴权。
- 当前仍不连接真实 RDS/Redis/CES/LTS/AOM/CTS，不调用 MaaS，不创建资源，费用为 `¥0`。

详细说明：[第6步接入就绪与安全边界](docs/step06-capabilities-and-security.md)。

## 第 7 步 S1 真实只读证据协议

- 新增 `RealReadOnlyEvidenceTransport` 骨架，不内置 URL、云 SDK、AK/SK 或 Token。
- 新增 CES、LTS、AOM、CTS 四类来源客户端及适配器接口。
- 新增独立资源白名单；请求只接受 alias，项目、地域和资源由服务端策略决定。
- 新增时间窗口、页数、记录数、字节数、总请求数、超时和重试预算。
- 分页支持游标续读和 provider request ID；循环游标会失败关闭。
- 采集结果区分 `completed / partial / failed`，来源区分 `completed / partial / empty / failed`。
- 真实来源失败不会回填 Mock 数据，部分结果明确标记 `partial=true`。
- schema `005` 保存授权引用、策略快照、来源结果、分页和归一化校验事实。
- 默认仍为 `s0_offline`；未注册完整 S1 运行时则启动阻断。
- 本步骤未发起真实云请求，未连接 RDS/Redis，未调用 MaaS，未创建资源或执行动作，费用 `¥0`。

详细说明：[第 7 步只读证据接入协议](docs/step07-readonly-evidence.md)

## 第 8 步 S1 只读客户端离线适配边界

- 新增 CES、LTS、AOM、CTS 固定 endpoint 注册表；请求不能提交或覆盖 host。
- 新增短时凭据提供者协议；凭据缺失、过期或格式错误时在执行器调用前失败关闭。
- 新增四类请求/响应映射、分页游标、429/5xx/超时归一化和 provider request ID。
- 新增单响应字节上限、累计字节预算、请求脱敏和响应体双重大小检查。
- 新增显式客户端工厂；新建工程默认零注册，导入模块或启动服务不会联网。
- 新增四类离线 provider 契约夹具和 14 项边界测试；夹具明确不是真实云执行。
- 默认仍为 `s0_offline`；真实 HTTP 执行器、真实凭据提供者和联网 smoke 尚未启用。
- 本步骤真实云请求、MaaS 调用、真实动作、资源创建和费用均为 `0`。

详细说明：[第 8 步只读客户端离线适配边界](docs/step08-readonly-provider-boundary.md)。
真实联网前必须完成[受控 smoke Runbook](docs/step08-controlled-smoke-runbook.md)
中的授权材料清单，当前状态为 `NOT_AUTHORIZED / NOT_RUN`。

详细字段、状态机、API 和设计说明见：

- [模拟与诊断说明](docs/simulation-and-diagnostics.md)
- [诊断闭环与受控恢复](docs/remediation-and-recovery.md)

## 快速运行

```powershell
python scripts\migrate.py --config config.example.yaml
python scripts\run_tests.py
python backend\main.py --config config.example.yaml
```

浏览器访问 <http://127.0.0.1:8080>，健康接口为 <http://127.0.0.1:8080/api/health>。

控制台可分别选择两类故障，按 01 → 06 逐步演示，或点击“一键完成完整演示”。命令行也可直接完成两类故障的闭环：

```powershell
python scripts\demo_recovery.py `
  --scenario both `
  --verification-profile normal `
  --output evidence\step03-demo-runs.json
```

## 主要 API

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| `GET` | `/api/v1/capabilities` | 查询执行模式、数据保真度、网络/写操作/费用能力和阻断项 |
| `GET` | `/api/v1/identity` | 查看非生产 Header 身份桩解析结果 |
| `GET` | `/api/evidence/collectors` | 查询当前采集器和 Transport 契约 |
| `GET` | `/api/v1/evidence-sources/readiness` | 查询只读来源、白名单和门禁状态，不发起云请求 |
| `POST` | `/api/v1/evidence-collections` | 按服务端模式采集；默认使用离线 Mock，S1 需完整注册真实只读运行时 |
| `GET` | `/api/v1/evidence-collections/{collection_id}` | 查询标准化证据集合 |
| `GET` | `/api/agents/topology` | 查看主控与五类离线专家 Agent、身份和费用边界 |
| `GET` | `/api/agents/runs/{run_id}` | 查询六节点 Agent 运行进度和结构化轨迹 |
| `GET` | `/api/diagnostics/scenarios` | 场景、标准根因、处置和恢复条件 |
| `POST` | `/api/simulations/inject` | 注入指定场景，可先清空旧模拟数据 |
| `POST` | `/api/simulations/reset` | 清空全部模拟遥测、运行、告警和证据 |
| `GET` | `/api/simulations/injections` | 查看模拟注入记录 |
| `POST` | `/api/diagnostics/runs` | 执行诊断并写入持久化结果 |
| `GET` | `/api/diagnostics/runs/{run_id}` | 查询运行状态、结果、缓存状态和证据 |
| `GET` | `/api/diagnostics/runs` | 查看最近诊断运行 |
| `GET` | `/api/remediations` | 查询最近处置方案 |
| `POST` | `/api/remediations` | 消费诊断证据，建立事件并生成处置/审批 |
| `GET` | `/api/remediations/{plan_id}` | 查询处置、审批、证据、演练和事件时间线 |
| `POST` | `/api/remediations/{plan_id}/review` | 低置信度方案的人工复核 |
| `POST` | `/api/remediations/{plan_id}/simulate-expiry` | 仅限默认离线模式的审批过期演示 |
| `POST` | `/api/approvals/{approval_id}/decision` | 独立审批或拒绝 |
| `POST` | `/api/recovery-drills` | 执行 dry-run 或模拟恢复演练 |
| `GET` | `/api/recovery-drills/{drill_id}` | 查询恢复状态、合成指标和独立验证结果 |

诊断 API 当前同步执行，成功返回 `201`；运行状态同时写入数据库与缓存，可通过状态 API 读取 `running/completed/failed`、`progress`、`step` 和 `result_ref`。

## 一键重置和注入

```powershell
# 应用资源耗尽场景
.\scripts\reset-and-inject.ps1 -Scenario app-release-regression

# RDS 慢 SQL / 连接池耗尽场景
.\scripts\reset-and-inject.ps1 -Scenario rds-slow-query

# 跨平台等价命令
python scripts\simulate_fault.py reset-and-inject --scenario rds-slow-query
python scripts\simulate_fault.py reset
```

注入固定编号便于重复实验：

```powershell
.\scripts\reset-and-inject.ps1 `
  -Scenario app-release-regression `
  -InjectionId "SIM-DEMO-APP-001"
```

## 存储切换

默认配置：

```text
YUNMAI_DB_DRIVER=sqlite
YUNMAI_SQLITE_PATH=./data/yunmai.db
YUNMAI_CACHE_DRIVER=memory
```

诊断、处置、证据、审批和演练通过 `Database` 协议写入 SQLite；配置 `YUNMAI_DB_DRIVER=mysql` 并安装 `requirements-real.txt` 后，同一业务层改为写 RDS/MySQL。

首次运行或升级 schema 时，先运行 `python scripts\migrate.py`。当前 schema 为
`005`；应用启动只校验 schema 版本、关键表和关键字段，不会自动申请 DDL 权限；
校验失败会直接拒绝启动。

运行状态、告警去重和恢复幂等通过 `Cache` 协议写入内存；配置 `YUNMAI_CACHE_DRIVER=redis` 和 `YUNMAI_REDIS_URL` 后改为写 Redis。真实 RDS/Redis 属于后续授权范围，第 3 步没有连接或创建它们。

## 测试与构建

```powershell
python scripts\run_tests.py
python scripts\build.py
```

第 3 步本地验收覆盖两套场景、四类证据、状态机、审批冲突/过期、低置信度复核、dry-run、幂等重试、正向恢复、验证失败回滚、缓存状态回读与 HTTP API。最终数量和构建号记录在 `evidence/step03-local-recovery.md` 和 `dist/build-report.json`。

第 7 步保留原 58 项测试，并新增只读门禁、资源白名单、查询预算、分页、
部分失败、真实 Transport 骨架和 HTTP 认证边界测试，共 `71/71` 项通过。
无头浏览器检查命令：

```powershell
python scripts\headless_ui_check.py --base-url http://127.0.0.1:8080
```

## 目录

| 路径 | 用途 |
| --- | --- |
| `backend/yunmai/` | API、诊断、离线 Agent、处置编排、恢复引擎和存储适配器 |
| `backend/tests/` | 离线自动化测试 |
| `frontend/` | 无构建依赖的演示前端 |
| `db/` | RDS MySQL `init.sql` 与 SQLite 本地方案 |
| `agent/` | Agent 角色、约束和只读诊断边界 |
| `deploy/` | AI Developer Space + DevBridge 零 EIP 部署方案 |
| `evidence/` | CodeArts、构建和费用放行证据 |
| `docs/` | 架构、数据契约、Redis 键和费用门禁 |
| `scripts/migrate.py` | 显式执行 SQLite/MySQL schema 迁移 |
| `scripts/headless_ui_check.py` | Edge 无头驾驶舱与移动端验收 |

## 安全与费用边界

当前版本不包含生产认证。Header 身份/角色桩只验证拒绝边界，不能证明调用者身份；旧恢复 HTTP 路由已禁用，恢复演练仍由独立验证器控制。恢复动作只作用于模拟状态，不会自动重启容器、改写 RDS 参数、终止 SQL 或创建云资源。真实部署前必须加入组织身份认证、签名审批、审批人鉴权、最小权限、真实执行器、独立可观测验证、操作审计和证据脱敏。

MaaS 保持关闭；默认路径不发起任何模型网络调用。真实云资源和 `MaaS` 启用仍须满足 `docs/cost-gate-and-release.md` 的全部费用与授权门禁。
