# 第 6 步：S1 接入就绪与安全边界

## 1. 范围

第 6 步保持 `s0_offline` 为唯一可运行模式，默认只使用 SQLite、内存缓存和离线 Mock Transport。本步骤不连接真实 RDS、Redis、CES、LTS、AOM、CTS，不调用 MaaS，不创建资源，费用为 `¥0`。

本步骤交付的是真实接入前的安全边界和契约，不是生产认证、真实证据读取或真实恢复执行。

## 2. ExecutionMode 与 CapabilityManifest

支持声明的模式：

| 模式 | 当前状态 | 说明 |
| --- | --- | --- |
| `s0_offline` | 可运行 | 合成数据、离线 Agent、模拟恢复、费用 `¥0` |
| `s1_readonly` | fail-closed | 真实只读 Transport 尚不存在，即使打开相关开关也拒绝启动 |
| `s2_controlled` | fail-closed | 真实写执行器不实现、不开放 |

`CapabilityManifest` 同时包含实际数据保真度、证据 Transport、网络读取、MaaS、真实动作、资源创建、身份就绪度、费用与阻断项。HTTP 响应头和 `/api/health` 从该对象生成，避免配置变化后继续宣称 S0。

响应头包括：

```text
X-Yunmai-Execution-Mode
X-Yunmai-Data-Fidelity
X-Yunmai-Evidence-Transport
X-Yunmai-Identity-Mode
X-Yunmai-Authorization-Mode
X-Yunmai-Authenticated
X-Yunmai-Production-Identity
X-Yunmai-Simulation-Only
X-Yunmai-Real-Actions-Enabled
X-Yunmai-Cloud-Resources-Created
X-Yunmai-Estimated-Cost-CNY
```

默认响应为 `S0-offline`、`offline_synthetic`、`offline_mock_transport`、未认证、非生产身份、模拟数据、无真实动作、未创建资源、费用 `0`。

## 3. EvidenceCollector 契约

`backend/yunmai/evidence_collector.py` 定义：

- `EvidenceQuery`：场景、注入批次、来源集合和可选锚点；
- `EvidenceTransport`：只负责从指定来源获取原始记录；
- `EvidenceCollector`：负责清洗、脱敏、去重、来源完整性和标准化；
- `EvidenceBatch`：标准化记录、点数、Transport、网络调用、数据保真度和费用事实。

默认 `OfflineMockTransport` 直接调用本地合成数据生成器，`network_calls=0`，不会解析域名或发起网络请求。契约测试要求默认 Transport 在 `urllib.request.urlopen` 被监视时保持零调用。

schema `004` 使用 `evidence_collections` 和 `evidence_collection_records` 持久化批次事实。当前 API 只允许离线 Mock 采集：

```text
GET  /api/evidence/collectors
POST /api/v1/evidence-collections
GET  /api/v1/evidence-collections/{collection_id}
```

采集结果尚未替代第 2 步模拟遥测进入诊断；后续步骤再评估是否把标准化证据接入诊断链路。

## 4. 显式迁移与运行时校验

迁移和启动已分离：

```powershell
python scripts\migrate.py --config config.example.yaml
python backend\main.py --config config.example.yaml
```

迁移脚本调用 `Database.migrate()`；应用启动调用 `Database.require_schema()`，只查询 schema，不执行 DDL。运行时要求：

- `schema_versions` 包含 `001`、`002`、`003`、`004`；
- 关键表存在；
- 关键字段存在。

任一条件不满足时启动返回阻断信息和迁移命令，不回退到空数据库或自动建表。

## 5. 身份、角色与限流桩

`StubIdentityProvider` 支持两个非生产路径：

1. 未提供身份 Header 时，为兼容现有 S0 控制台，将请求体中的 actor 标记为 `s0_request_body_compatibility`，仅用于本地演示。
2. 提供 `X-Yunmai-Actor-Id` 和 `X-Yunmai-Roles` 时，服务端按角色执行拒绝。

支持的角色为 `viewer / operator / applicant / reviewer / approver / executor`。Header actor 与请求体 actor 不一致时返回 `403`。

该机制明确为 `authenticated=false`、`production_ready=false`，Header 可被客户端伪造，不构成 IAM、SSO、签名审批或生产鉴权。

所有 `/api/` 请求经过统一固定窗口限流桩，默认每主体每分钟 `600` 次，超限返回 `429`。未认证模式下主体来自 Header actor，因此也可被轮换伪造；生产配额仍需接入可信主体和集中限流。

## 6. 旧恢复路由隔离

`POST /api/incidents/{incident_id}/recoveries` 会信任调用方提交的验证结果并直接完成事件，因此第 6 步在 HTTP 层废弃该路由并返回 `410`。

恢复只允许通过：

```text
POST /api/recovery-drills
```

该链路要求有效审批、执行人职责分离和 `IndependentRecoveryVerifier` 判定。

## 7. 测试

新增测试覆盖：

- S0/S1/S2 能力矩阵和 fail-closed；
- 真实读/写/MaaS 开关在 S0 下被阻断；
- 四类来源的离线采集契约、零网络、零费用和持久化；
- Header 角色拒绝、actor 不一致和未知角色；
- 统一 HTTP 限流 `429`；
- 旧恢复路由 `410` 且不改变事件状态；
- 未迁移数据库拒绝启动、显式迁移成功、缺失 schema 版本被检出。

## 8. 明确不在范围

- 真实 CES/LTS/AOM/CTS 请求；
- 真实 RDS/Redis 连接及服务端兼容性验收；
- MaaS 网络调用；
- 生产 IAM、签名审批、SSO；
- 真实恢复执行、真实指标验证和不可抵赖审计；
- 创建 EIP、NAT、ELB、RDS、Redis 或任何付费资源。
