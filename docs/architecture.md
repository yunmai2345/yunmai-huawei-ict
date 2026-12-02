# 架构与边界

## 端到端闭环

```text
CES / LTS / AOM / CTS 模拟数据
   │
   ├── 清洗 / 脱敏 / 去重
   ├── 告警聚合 ──────► 内存或 Redis 去重
   └── 变更前后窗口关联
          │
          ▼
diagnostic_runs + diagnostic_alerts + diagnostic_evidence
          │
          │ 仅消费四类脱敏证据
          ▼
OfflineMasterControlAgent
  ├── metrics-agent（CES_METRIC）
  ├── log-agent（LTS_LOG）
  ├── topology-agent（AOM_TRACE）
  ├── change-agent（CTS_CHANGE）
  └── sop-agent（本地 SOP 示例知识）
          │
          ▼
incidents ──► open → diagnosing
                         ├── 低置信度 → awaiting_manual_review → cancelled
                         └── 高置信度 → awaiting_approval
                                              │
                                              ▼
remediation_plans ─────► approvals（申请人 ≠ 审批人）
                                              │
                                              ▼
                                       recovering
                          ┌───────────────────┴───────────────────┐
                          ▼                                       ▼
              recovery_drills verified                 恢复模拟快照并 rolled_back
                          │
                          ▼
                      resolved
```

所有状态变化同时追加 `incident_events`。恢复运行状态和幂等占位使用 `Cache`，最终状态、请求摘要和验证结果以数据库记录为准。

## 代码边界

业务接口只依赖 `Database` 和 `Cache` 协议：

- 离线：`SQLiteDatabase + InMemoryCache`。
- 适配器：`MySQLDatabase + RedisCache`，不改变业务服务接口。
- 诊断：第 2 步 `DiagnosticService` 继续生成四类证据，不做真实云 API 访问。
- 离线 Agent：`offline_agent.py` 保留确定性规则核心；`agent_fabric.py` 提供主控和五类专家编排，全部只接收 `DiagnosticEvidenceBundle`，网络调用为 0。
- SOP：`agent/knowledge/sops.json` 为本地示例知识，仅作确定性检索和模拟建议，不允许用于生产自动处置。
- 身份：S0 所有人和 Agent 均标记 `offline_simulated_non_production`，不代表生产认证。
- 处置编排：`remediation.py` 把 Agent 结论写入事件、诊断、证据、处置和审批。
- 恢复执行：`RecoverySimulator` 只生成模拟状态和指标；`IndependentRecoveryVerifier` 独立判定恢复条件。
- MaaS：`MaaSClient` 保留未来接口，但本步骤未接入 Agent，也没有真实调用路径。
- 能力预检：`capabilities.py` 生成不可静默回退的 `CapabilityManifest`；S1 需要真实身份、资源白名单、四类适配器和真实 Transport 同时注册，否则 fail-closed。
- 证据契约：`EvidenceCollector` 与 `EvidenceTransport` 定义来源无关接口，默认 `OfflineMockTransport` 不打开网络连接。
- 真实只读协议：`read_only.py` 定义四类来源客户端、适配器、预算、分页、资源白名单和部分失败报告；模块本身不包含云 SDK、URL 或凭据。
- 只读客户端边界：`read_only_providers.py` 使用固定 endpoint 注册表、短时凭据租约、注入式 HTTP 执行器和显式客户端工厂；默认工厂为空，导入和启动均不联网。
- provider 契约：`backend/fixtures/readonly/provider-contract-v1.json` 是明确标注 `fixture_only=true` 的离线映射夹具，不得表述为真实云观测。
- 安全桩：`StubIdentityProvider` 只验证 Header 角色拒绝边界；统一 HTTP 限流由 `Cache.check_rate_limit()` 执行，两者都不是生产认证或配额系统。
- 迁移：`scripts/migrate.py` 显式执行 schema；应用启动只校验 `schema_versions=005`、关键表和字段。

真实 RDS/Redis 驱动延迟导入，离线运行不需要安装云 SDK 或第三方包。

## 状态与职责分离

事件状态机：

```text
open → diagnosing → awaiting_approval → recovering → resolved
         │                    │                        └──► rolled_back
         └► awaiting_manual_review ──► cancelled
                              └──────► awaiting_approval
```

控制约束：

1. 只有已完成的第 2 步诊断和已持久化证据可以建立处置。
2. 低置信度不得自动审批，必须由非申请人复核。
3. 审批人不得等于申请人；审批到期后状态为 `expired`，事件为 `cancelled`。
4. 恢复执行人也不得是申请人。
5. 只有有效批准才能 dry-run 或执行模拟恢复。
6. 执行器成功不构成验证成功；必须由独立验证器逐项判定。
7. 验证失败立即恢复演练前模拟快照，事件进入 `rolled_back`。

## 安全边界

当前代码没有真实执行器，也没有真实云写路径：

- 不重启容器，不操作发布系统。
- 不修改 RDS 参数，不执行 SQL、DDL 或终止会话。
- 不创建 RDS、Redis、EIP、NAT、ELB 或其他付费资源。
- 不调用真实 CES/LTS/AOM/CTS API。
- 不调用 MaaS；`maas_called=false`。
- 本地运行费用为 `¥0`。
- 旧 `/api/incidents/{incident_id}/recoveries` 路由返回 `410`，不能绕过独立验证器。
- `s1_readonly` 和 `s2_controlled` 在真实 Transport/执行器缺失时启动阻断，不会回退到模拟成功。

`force_*` 一类真实执行开关不存在；第 4 步即使接入真实能力，也必须继续经过显式授权和费用门禁。

## 扩展点

- 真实身份：IAM、组织角色、签名审批与不可抵赖审计。
- 真实证据：实现 `CesMetricReadClient`、`LtsLogReadClient`、`AomTraceReadClient`、`CtsChangeReadClient`，并注册到一个经认证的 `RealReadOnlyEvidenceTransport`。
- 证据：大对象写入 OBS，数据库只保存 URI、摘要和 SHA-256。
- 告警/通知：SMN 发送前做稳定指纹去重。
- 观测：APM/LTS/CES 只读采集，验证器读取独立观测源。
- 执行：最小权限临时凭据、变更编排、快照回滚和流量保护。
- 模型：实现 `DiagnosticAgent` 的新适配器，并增加独立授权、预算与网络门禁。
