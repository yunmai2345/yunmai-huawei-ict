# 第 7 步 S1 真实只读证据协议验收

日期：2026-11-18  
构建编号：`20261118T104543Z`  
构建状态：`passed`  
源码指纹：`103e38fe1a6fba875f850e797dfc358ad01a2fb53a2fc72299c4a4304dbf8717`

## 交付范围

- 新增 `RealReadOnlyEvidenceTransport`，本身不包含 URL、云 SDK、AK/SK 或 Token。
- 新增 CES、LTS、AOM、CTS 四类来源客户端与适配器接口。
- 新增资源白名单、项目/地域绑定、来源 alias 和服务端策略快照。
- 新增时间窗口、每来源页数/记录数/字节数、总请求数、超时和重试预算。
- 新增分页游标、provider request ID、循环游标和预算超限处理。
- 新增 `completed / partial / failed` 批次状态和
  `completed / partial / empty / failed` 来源状态。
- 部分失败或空来源不使用 Mock 补齐。
- schema `005` 保存授权引用、策略快照、来源结果和归一化证据事实。
- S1 未注册完整运行时继续 fail-closed；默认仍为 S0。
- 启动顺序改为能力预检先于数据库连接。

## 自动化验证

命令：

```powershell
python scripts\run_tests.py
python scripts\build.py
```

结果：

- `71/71` 测试通过，退出码 `0`。
- 原第 1 至第 6 步 `58/58` 测试全部保留并通过。
- 新增第 7 步只读契约测试 `12/12` 通过。
- `compileall=true`。
- 构建状态 `passed`。

第 7 步测试覆盖：

- 默认 S0 与 S1 未注册运行时 fail-closed。
- 读写、MaaS、授权引用、身份、凭据和预算门禁。
- 完整注入状态下显示 `S1-readonly`，真实动作仍为 false。
- 四来源合成契约采集与本地持久化。
- 多页游标和 provider request ID。
- 总请求预算和循环游标。
- 来源失败、来源部分失败和空结果。
- 资源 alias 白名单与时间窗口限制。
- 未认证 S1 HTTP 请求返回 `403`。
- schema `004` 增量升级到 `005`。

## 离线契约结果

脚本：

```powershell
python scripts\step07_contract.py
```

机器证据：[step07-readonly-contract.json](step07-readonly-contract.json)

| 项目 | 结果 |
| --- | --- |
| 契约模式 | `contract_only=true` |
| 默认执行模式 | `S0-offline` |
| 默认数据保真度 | `offline_synthetic` |
| 默认只读网络 | `false` |
| 默认真实动作 | `false` |
| 第 7 步契约测试 | `12/12` |
| 真实云请求 | `0` |
| MaaS 调用 | `0` |
| 真实动作 | `0` |
| 云资源创建 | `0` |
| 预估费用 | `¥0` |

契约测试中的 `S1-readonly` 由假客户端、合成页面和临时白名单注入，仅证明
协议与门禁行为，不代表真实云连通性。

## 默认运行冒烟

本地 `create_server` 独立端口冒烟结果：

```json
{
  "status": "healthy",
  "execution_mode": "S0-offline",
  "data_fidelity": "offline_synthetic",
  "network_read_enabled": false,
  "real_actions_enabled": false,
  "cloud_resources_created": false,
  "estimated_cost_cny": 0,
  "readiness_blockers": [],
  "transport_id": "offline-mock-evidence-transport/v1",
  "transport_network_calls": 0
}
```

`readiness_blockers=[]` 表示默认 S0 的离线路径本身可用；S1 仍需注册真实
身份、白名单、四类适配器和真实 Transport，不能从 S0 静默切换。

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
  "required_version": "005",
  "schema_version": "005",
  "missing_tables": [],
  "missing_versions": [],
  "missing_columns": [],
  "error": null
}
```

迁移测试同时验证已有 schema `004` 表可增量补列，不要求删除业务记录。

## 安全与费用

- 真实 CES/LTS/AOM/CTS 请求：`0`。
- 真实 RDS/Redis 连接：`0`。
- MaaS 调用：`0`。
- 云资源创建、修改或删除：`0`。
- 真实动作执行：`0`。
- 当前费用：`¥0`。
- 工作区仍保留第 1 至第 7 步的未提交修改，本证据不表示已形成 Git 提交。

## 未完成和真实 smoke 前置

- 尚未实现华为云四类真实 API 客户端。
- 尚未执行真实身份验证和真实网络 smoke。
- 真实 smoke 需要授权项目、地域、资源 ID、时间窗、只读权限、凭据引用和请求预算。
- 真实 RDS/Redis、OBS、MaaS 和真实执行器仍不在本步骤范围。
