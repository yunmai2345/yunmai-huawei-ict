# 第 8 步 S1 只读客户端离线适配验收

日期：2026-11-18  
构建编号：`20261118T105407Z`  
构建状态：`passed`  
源码指纹：`df7d78f39ffe352451d90b890a8c17e8e1e71cd8adef211e8e10884aa5bd186f`

## 交付范围

- 新增 `read_only_providers.py`，包含 CES、LTS、AOM、CTS 固定 endpoint 注册表。
- endpoint 由服务端固定注册表生成；请求不能提交或覆盖 host、URL 或 endpoint。
- 新增 `ReadCredentialProvider` 和短时 `CredentialLease` 协议；授权头不出现在
  对象 `repr` 或公开摘要中。
- 新增 `ReadHttpExecutor` 注入边界，但没有交付可直接联网的执行器。
- 新增四类请求构造、provider 响应映射和统一 `ReadPage`。
- 新增分页、provider request ID、429/5xx/超时重试、401/403 不重试和错误归一化。
- 新增单响应字节上限，并同时传给外部执行器和客户端做二次检查。
- 新增字段/文本脱敏、`redaction_fields`、错误文本脱敏和长度限制。
- 新增显式 `ReadOnlyClientFactory`；默认无注册客户端，未注册来源立即阻断。
- 新增离线 provider 契约夹具
  `backend/fixtures/readonly/provider-contract-v1.json`。
- 新增受控 smoke runbook 和联网前授权材料清单。

## 自动化验证

命令：

```powershell
python scripts\run_tests.py
python scripts\step08_contract.py
python scripts\build.py
```

结果：

- `85/85` 测试通过，退出码 `0`。
- 原有 `71/71` 测试全部保留并通过。
- 新增第 8 步离线契约测试 `14/14` 通过。
- `compileall=true`。
- 构建状态 `passed`。

第 8 步测试覆盖：

- 四类 provider 请求与响应映射。
- 固定 endpoint、非法 region 和客户端不可覆盖 host。
- 凭据引用为空时在执行器调用前失败关闭。
- 多页游标续读和 provider request ID。
- 429 重试、5xx 重试耗尽、超时和 401/403 不重试。
- 部分失败与有效来源并存，不回填 Mock。
- 敏感日志脱敏和 `redaction_fields`。
- 响应大小超限、重复游标和非法 JSON。
- 客户端工厂默认关闭、显式注册和未注册阻断。
- provider 客户端经 `RealReadOnlyEvidenceTransport` 集成，外部
  `urllib.request.urlopen` 未被调用。

## 机器证据

[step08-provider-contract.json](step08-provider-contract.json)

| 项目 | 结果 |
| --- | --- |
| 契约模式 | `contract_only=true` |
| provider 夹具 | `fixture_only=true` |
| provider 在线验证 | `live_verified=false` |
| 契约修订 | `fixture-v1` |
| 默认执行模式 | `S0-offline` |
| 默认数据保真度 | `offline_synthetic` |
| 默认只读网络 | `false` |
| 默认客户端工厂注册数 | `0` |
| 第 8 步契约测试 | `14/14` |
| 全量测试 | `85/85` |
| 真实云请求 | `0` |
| MaaS 调用 | `0` |
| 真实动作 | `0` |
| 云资源创建 | `0` |
| 预估费用 | `¥0` |

## 安全与保真度声明

- 本步骤没有使用任何云凭据，没有构造真实网络客户端，没有发起真实
  CES/LTS/AOM/CTS 请求。
- 测试中的 S1 运行态、provider 页面和 Bearer token 均由本地夹具注入，只证明
  接口、映射和门禁行为。
- 离线夹具、Mock、固定 endpoint 契约和本地测试结果都不是真实云执行。
- 默认应用仍选择 `OfflineMockTransport`；客户端工厂不会被导入、启动或默认能力
  预检自动注册。
- 本步骤没有连接真实 RDS/Redis，没有调用 MaaS，没有创建或修改工作负载、
  VPC、EIP、NAT、ELB、RDS、Redis、OBS 或任何付费资源。
- 当前真实动作、资源创建和费用仍为 `0`。

## 未完成与后续确切缺口

真实 smoke 当前状态：`NOT_AUTHORIZED / NOT_RUN`。

继续联网前至少需要：

1. 书面授权编号、批准人和执行时间窗。
2. 明确项目 ID、地域、四类资源 allowlist 和最小只读权限。
3. 真实 OIDC principal、Secret Manager 凭据引用和短时租约。
4. 经安全审查的 `ReadHttpExecutor`，负责 TLS、出口白名单、代理、超时和流式
   字节上限。
5. 四类服务实际 API 版本、路径、分页和响应字段的在线核验记录。
6. 账户余额/代金券与查询费用上限。
7. 审计日志、脱敏、证据保留和立即停止流程。

完整材料与执行顺序见
[受控 smoke Runbook](../docs/step08-controlled-smoke-runbook.md)。

工作区仍保留第 1 至第 8 步的未提交修改；本证据不表示已形成 Git 提交。
