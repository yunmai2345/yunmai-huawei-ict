# 第 7 步：S1 真实只读证据接入协议

## 1. 范围和当前结论

第 7 步完成真实只读证据接入所需的工程协议、配置结构、资源白名单、查询预算、
分页与部分失败语义、`RealReadOnlyEvidenceTransport` 骨架，以及 CES、LTS、
AOM、CTS 四类来源适配接口。

当前没有实现或注册任何真实云客户端：

- 默认执行模式仍为 `s0_offline`。
- 默认 Transport 仍为 `OfflineMockTransport`。
- 未配置完整 S1 运行时，`s1_readonly` 继续 fail-closed。
- 不发起真实 CES/LTS/AOM/CTS 请求。
- 不连接真实 RDS/Redis。
- 不调用 MaaS。
- 不创建云资源，不执行真实动作。
- 契约测试只使用合成页面和假客户端，费用为 `¥0`。

本步骤的“真实只读”指协议已经能承载真实读取，不代表已经完成真实联网验收。

## 2. 运行时结构

```text
配置与能力预检
    → 读取只读资源白名单
    → 校验身份、授权引用、凭据引用
    → 校验查询预算
    → 注册四类来源适配器
    → RealReadOnlyEvidenceTransport
         → CES / LTS / AOM / CTS 客户端接口
    → EvidenceCollector 清洗、脱敏、去重、校验
    → evidence_collections
    → 来源级状态、分页和预算事实
```

启动顺序已调整为：

1. 纯配置能力预检。
2. S0 校验数据库 schema 后启动。
3. S1 还必须具备完整只读就绪状态、真实 Transport 和已认证身份解析器。
4. S1 任何必要条件缺失时直接阻断，不构造真实客户端，不回退到 Mock。

## 3. 配置结构

`config.example.yaml` 和 `.env.example` 保持默认关闭：

```yaml
app:
  execution_mode: s0_offline
  allow_real_reads: false
  allow_real_writes: false
  real_read_authorization_ref: ""
  real_read_identity_mode: none
  real_read_credential_ref: ""
  real_read_policy_path: ./config/read-only-allowlist.example.json
  real_read_max_window_minutes: 60
  real_read_max_pages_per_source: 5
  real_read_max_records_per_source: 500
  real_read_max_bytes_per_source: 1048576
  real_read_max_requests: 20
  real_read_timeout_seconds: 10
  real_read_max_retries: 1
```

`real_read_credential_ref` 只能保存密钥系统中的引用名，不能保存明文凭据。

支持的真实身份模式为：

- `oidc_user`
- `oidc_service_principal`

Header 角色桩和请求体 actor 不能作为 S1 真实读取身份。

## 4. 资源白名单

白名单使用独立 JSON，示例位于
`config/read-only-allowlist.example.json`。示例故意不包含任何真实项目或资源编号。

本地授权文件应命名为：

```text
config/read-only-allowlist.local.json
```

该文件已加入 `.gitignore`。结构如下：

```json
{
  "schema_version": "1",
  "project_id": "授权项目 ID",
  "region": "授权地域",
  "resources": [
    {
      "alias": "app-ces",
      "source_kind": "ces_metric",
      "resource_id": "CES 命名空间或实例标识",
      "attributes": {
        "namespace": "SYS.ECS"
      }
    },
    {
      "alias": "app-lts",
      "source_kind": "lts_log",
      "resource_id": "LTS 日志组标识",
      "attributes": {
        "stream_id": "日志流标识"
      }
    },
    {
      "alias": "app-aom",
      "source_kind": "aom_trace",
      "resource_id": "AOM/APM 应用标识",
      "attributes": {}
    },
    {
      "alias": "app-cts",
      "source_kind": "cts_change",
      "resource_id": "CTS 跟踪器标识",
      "attributes": {}
    }
  ]
}
```

规则：

- `alias` 全局唯一。
- `source_kind` 只能是四类证据之一。
- 请求只能选择 alias，不能提交任意 resource ID 或 endpoint。
- 完整 S1 就绪要求白名单覆盖四类来源。
- 单次请求可选择来源子集，用于受控 smoke。
- 未授权 alias 在调用适配器前拒绝。

## 5. 能力与安全门禁

S1 同时满足以下条件才可能就绪：

- `allow_real_reads=true`
- `allow_real_writes=false`
- `maas_enabled=false`
- 授权引用非空
- 真实身份模式受支持
- 凭据引用非空
- 白名单存在且格式有效
- 白名单项目、地域和四类资源完整
- 所有查询预算在允许范围内
- 四类适配器全部注册
- 已注册身份通过认证、模式和凭据引用一致性校验

能力响应中的只读范围不会返回原始项目 ID、资源 ID 或凭据。项目 ID 只以截断
SHA-256 指纹展示，资源只返回 alias 和来源类型。

## 6. 查询预算

| 预算 | 默认值 | 语义 |
| --- | --- | --- |
| 时间窗口 | 60 分钟 | 超过后拒绝查询 |
| 每来源页数 | 5 | 跨该来源全部资源累计 |
| 每来源记录数 | 500 | 超限时停止，不截断后伪装成功 |
| 每来源字节数 | 1 MiB | 页面加入前检查 |
| 总请求数 | 20 | 四个来源共享 |
| 单请求超时 | 10 秒 | 传给来源适配器 |
| 最大重试数 | 1 | 传给来源适配器，不得隐藏调用 |

分页规则：

1. 适配器返回 `next_cursor=null` 表示结束。
2. 每个资源维护独立游标序列。
3. 游标重复、循环或适配器返回非 `ReadPage` 时记录来源失败。
4. 请求数按页面调用累计。
5. provider request ID 逐页保留，便于后续真实 smoke 对账。

## 7. 部分失败语义

采集批次状态为：

| 状态 | 含义 |
| --- | --- |
| `completed` | 所有请求来源均返回有效记录 |
| `partial` | 至少一个来源失败、部分失败或空结果，但其他来源有有效记录 |
| `failed` | 没有任何有效记录 |

来源状态为：

- `completed`
- `partial`
- `empty`
- `failed`

失败来源会保存稳定的错误码和脱敏错误信息。通用客户端异常不会把原始异常文本
写入响应。任何失败都不会触发 Mock 回填。

## 8. 四类来源接口

`backend/yunmai/read_only.py` 定义：

- `CesMetricReadClient`
- `LtsLogReadClient`
- `AomTraceReadClient`
- `CtsChangeReadClient`
- `ReadSourceAdapter`
- `RealReadOnlyEvidenceTransport`

每个客户端只接收：

- allowlist 项目 ID
- allowlist 地域
- 已授权 `ReadResource`
- 时间窗口
- 分页游标
- 页面大小
- 超时
- 最大重试数

客户端返回：

```python
ReadPage(
    records=(...),
    next_cursor=None,
    bytes_estimate=1234,
    provider_request_id="provider-request-id",
)
```

`RealReadOnlyEvidenceTransport` 本身不包含 URL、HTTP 客户端、AK/SK、IAM Token
或华为云 SDK。真实客户端必须在后续获得明确授权后单独实现并注册。

## 9. 数据模型

schema `005` 在 `evidence_collections` 增加：

- `authorization_ref`
- `requested_by`
- `source_results_json`
- `read_policy_json`
- `partial`
- `window_start`
- `window_end`

在 `evidence_collection_records` 增加：

- `provider_record_id`
- `retrieved_at`
- `normalized_checksum_sha256`
- `redaction_fields_json`
- `truncated`

迁移脚本支持已有 schema `004` 表增量补列，并写入 schema `005`。应用启动仍只
校验 schema，不自动执行 DDL。

## 10. API

### 能力与就绪状态

```text
GET /api/v1/capabilities
GET /api/v1/evidence-sources/readiness
```

S0 返回离线能力与空只读范围。S1 只有完整运行时注册后才可能返回
`S1-readonly`、`real_readonly` 和 `network_read_enabled=true`。

### 采集

```text
POST /api/v1/evidence-collections
GET  /api/v1/evidence-collections/{collection_id}
```

真实只读请求体示例：

```json
{
  "source_kinds": ["ces_metric", "lts_log", "aom_trace", "cts_change"],
  "window_start": "2026-11-18T08:00:00Z",
  "window_end": "2026-11-18T08:15:00Z",
  "resource_aliases": ["app-ces", "app-lts", "app-aom", "app-cts"]
}
```

S1 的所有 `/api/` 请求都必须经已认证身份解析器。客户端不能通过请求体切换
采集模式；模式来自服务端能力清单。

## 11. 验证

```powershell
python scripts\run_tests.py
python scripts\build.py
```

第 7 步契约测试使用：

- 四个合成页面客户端
- 合成 CES/LTS/AOM/CTS 标准记录
- 临时白名单
- 临时 SQLite
- 本地 HTTP 服务器

测试会断言：

- 默认 S0 无外部读取。
- S1 未注册运行时 fail-closed。
- 任一具备门禁缺失时 fail-closed。
- 完整注入运行时显示 `S1-readonly`，真实动作仍为 false。
- 四来源采集 `network_calls=4`，但外部 `urllib.request.urlopen` 未被调用。
- 多页游标和 provider request ID 被保留。
- 总请求预算能停止后续来源。
- 部分失败与空来源不会回填 Mock。
- 未认证 S1 HTTP 请求返回 `403`。
- schema `004` 能增量升级到 `005`。

真实 smoke 仍未执行。执行前必须另行提供项目、地域、资源、身份、只读权限、
时间窗和请求预算，并明确允许联网。

## 12. 明确不在本步范围

- 华为云四类真实 API 客户端实现。
- 真实 CES/LTS/AOM/CTS 网络请求。
- IAM/OIDC 生产登录、令牌签名和组织权限同步。
- 真实 RDS/Redis 连接。
- OBS 大证据写入。
- 真实诊断消费、真实执行器或验证器。
- MaaS 调用。
- 云资源创建、修改或删除。
