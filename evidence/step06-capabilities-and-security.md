# 第 6 步 S1 接入就绪与安全边界验收

日期：2026-11-18  
构建编号：`20261118T103237Z`  
构建状态：`passed`

## 交付范围

- 默认执行模式仍为 `s0_offline`，费用为 `¥0`。
- 新增 `ExecutionMode`、`CapabilityManifest` 和启动前 `preflight`；响应头与 `/api/health` 从实际能力生成。
- 新增 `EvidenceCollector`、`EvidenceTransport` 协议和 `OfflineMockTransport`，四类合成证据可标准化并持久化。
- schema `004` 新增 `evidence_collections` 与 `evidence_collection_records`。
- 建表迁移拆分为 `python scripts\migrate.py`；应用启动只执行 schema 版本、关键表和关键字段校验。
- 旧 `/api/incidents/{incident_id}/recoveries` HTTP 路由废弃并返回 `410`，避免绕过独立验证器。
- 新增 Header 身份/角色拒绝桩和统一 HTTP 固定窗口限流桩，明确不是生产认证。

## 自动化验证

命令：

```powershell
python scripts\run_tests.py
python scripts\build.py
```

结果：

- `58/58` 测试通过，退出码 `0`。
- 原有第 1 至第 5 步 `37/37` 测试全部保留并通过。
- 新增 21 项能力预检、数据采集契约、身份角色、迁移、旧路由和限流测试。
- `compileall=true`。
- 源码指纹：`6748821336cefe415b1626b2fc88e3d95b1652ff5db85bb31ca6fe4d576f9445`。

## 显式迁移

命令：

```powershell
python scripts\migrate.py --config config.example.yaml
```

本地 SQLite 结果：

```json
{
  "ok": true,
  "driver": "sqlite",
  "required_version": "004",
  "schema_version": "004",
  "missing_tables": [],
  "missing_versions": [],
  "missing_columns": [],
  "error": null
}
```

迁移测试同时验证：

- 未迁移数据库不会被运行时校验偷偷建表；
- 缺失 schema 版本会阻断；
- 缺失关键字段会阻断；
- 显式迁移后关键表和版本完整。

## 能力接口与安全事实

| 项目 | 结果 |
| --- | --- |
| 执行模式 | `S0-offline` |
| 数据保真度 | `offline_synthetic` |
| 证据 Transport | `offline_mock_transport` |
| 网络读取 | `false` |
| MaaS 网络调用 | `false` |
| 真实动作 | `0` |
| 真实云资源创建 | `0` |
| 生产身份 | `false` |
| 生产认证就绪 | `false` |
| 预估费用 | `¥0` |

`s1_readonly` 与 `s2_controlled` 只能声明、不能运行；真实 Transport 或执行器缺失时 preflight 直接阻断，不静默回退到 S0。

## 无头浏览器回归

命令：

```powershell
python scripts\headless_ui_check.py `
  --base-url http://127.0.0.1:18765 `
  --output evidence\step06-ui-check.json `
  --evidence-prefix step06
```

结果：`passed`。

| 检查项 | 结果 |
| --- | --- |
| 场景、六节点 Agent、四类证据 | 通过 |
| 正常恢复 | `resolved / verified / executed` |
| 残留异常回滚 | `rolled_back / rolled_back` |
| 桌面横向溢出 | `false` |
| `390×844` 移动端横向溢出 | `false` |
| 移动端场景、Agent、证据列数 | 均为 `1` 列 |
| 浏览器异常 | `0` |

机器证据：[step06-ui-check.json](step06-ui-check.json)

## 截图与 SHA-256

| 文件 | SHA-256 |
| --- | --- |
| `step06-cockpit-initial.png` | `21666D851AD200345FDC6576A844F72996383FDCDE19DA88A85CB6E693D6E482` |
| `step06-cockpit-resolved.png` | `74BFD549947827FE983173B6A5A7FE18614EA40FC40B44F61120005DA74E8BC9` |
| `step06-cockpit-rolled-back.png` | `106C4410E30448A404A7B3F5483532F21E0F0053A6803A45AF4FE93AD916353C` |
| `step06-cockpit-mobile.png` | `9DD7DAED476DB86BA0CF3B6DDED59C2F7770BA250E8B7456843E75EFF2BE3DD3` |

## 安全与费用

- MaaS 调用：`0`。
- 真实 CES/LTS/AOM/CTS 访问：`0`。
- 真实 RDS/Redis 连接：`0`。
- 容器重启、SQL、RDS 参数或真实版本回滚：`0`。
- 付费云资源创建：`0`。
- 真实动作执行：`0`。
- 本步骤费用：`¥0`。

## 未完成/人工项

- Header 身份与角色只为拒绝边界测试，不是 IAM、SSO、签名审批或生产鉴权。
- 统一 HTTP 限流是单实例缓存桩，主体可被未认证客户端声明或轮换，不是生产配额系统。
- 标准化证据集合尚未接入诊断根因链路。
- MySQL、Redis 和真实云采集器仍未连接真实服务端。
- CodeArts 平台 UI 留痕仍不可用，继续保留为人工待办；本证据不代表 CodeArts 平台任务或构建已执行。
