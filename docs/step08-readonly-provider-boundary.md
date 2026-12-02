# 第 8 步：S1 只读客户端离线适配边界

## 1. 结论与边界

第 8 步新增了 CES、LTS、AOM、CTS 四类客户端的可替换边界、固定 endpoint
注册表、短时凭据租约协议、请求/响应契约映射、分页与错误归一化、响应大小
限制、脱敏、客户端工厂和离线 provider 夹具。

本步骤没有实现或注册可直接联网的生产 HTTP 执行器，也没有实现真实 Secret
系统凭据提供者。真实 smoke 未执行，因此以下事实仍然成立：

- 默认执行模式为 `s0_offline`。
- 默认 Transport 仍为 `OfflineMockTransport`。
- 新建的客户端工厂默认不注册任何客户端。
- 导入模块、启动服务或运行测试不会自动构建真实客户端。
- 真实 CES/LTS/AOM/CTS 请求为 `0`。
- MaaS 调用、真实动作、云资源创建和实际费用均为 `0`。
- 离线夹具、合成凭据、固定 endpoint 契约和本地测试结果都不是真实云执行。

## 2. 分层

```text
S1 能力门禁 / allowlist / principal / 查询预算
                  |
        ReadOnlyClientFactory
                  |
  +--------+--------+--------+--------+
  | CES    | LTS    | AOM    | CTS    |
  | client | client | client | client |
  +--------+--------+--------+--------+
                  |
     CredentialProvider (短时 Bearer 租约)
                  |
     ReadHttpExecutor (外部显式注入)
                  |
     固定 ProviderEndpoint + 契约映射
                  |
        ReadPage / ReadOnlySourceError
                  |
          RealReadOnlyEvidenceTransport
```

`ReadHttpExecutor` 是边界，不是本步骤交付的生产网络客户端。获得真实联网授权
后，仍需由获授权实现者提供受审计执行器，并验证 TLS、代理、出口白名单、
超时、流式读取大小限制和请求日志。执行器不得接受请求体或 allowlist 中的任意
URL，也不得回显 `Authorization`。

## 3. 固定 endpoint 注册表

模块：

```text
backend/yunmai/read_only_providers.py
```

注册表只保存固定的 HTTPS host 模板、来源操作、路径模板和响应字段约定：

| 来源 | endpoint id | 方法 | host 模板 |
| --- | --- | --- | --- |
| CES | `ces-metric-data-v1` | `GET` | `ces.{region}.myhuaweicloud.com` |
| LTS | `lts-log-query-v2` | `POST` 只读查询 | `lts.{region}.myhuaweicloud.com` |
| AOM | `aom-apm-spans-v1` | `GET` | `aom.{region}.myhuaweicloud.com` |
| CTS | `cts-trace-list-v3` | `GET` | `cts.{region}.myhuaweicloud.com` |

规则：

1. 请求不能提交 host、URL、endpoint 或任意查询目标。
2. region 必须匹配固定 token 格式，不能是 URL。
3. project 和 allowlist 资源值经过独立校验和 URL 编码。
4. 客户端只读取模块内的不可变注册表，不允许构造参数覆盖 endpoint。
5. LTS 的 `POST` 只表示日志查询 API 的方法，不具备写能力。
6. 当前路径和响应字段是离线契约夹具，`live_verified=false`；真实联网前必须
   对照授权地域与服务 API 版本重新核验。

## 4. 凭据提供者

`ReadCredentialProvider.issue()` 只接收：

- `credential_ref`
- allowlist `project_id`
- allowlist `region`

返回 `CredentialLease`，其中只允许短时 `Bearer` 授权头；`repr` 不输出授权头。
凭据引用为空、提供者异常、返回值类型错误、租约过期或 Bearer token 为空时，
客户端在调用 `ReadHttpExecutor` 之前失败关闭。

本仓库不包含 Secret Manager、IAM、OIDC 登录或 AK/SK 读取实现。

## 5. 请求与响应映射

`build_provider_request()` 根据服务端 allowlist 和固定注册表构造请求。所有
请求带固定 `User-Agent`、`Accept: application/json` 和短时授权租约。请求对象的
`repr` 不显示 headers 或 body，公开摘要只显示 URL、header 名称和 body 字节数。

`map_provider_records()` 将四类 provider 记录映射为证据层统一结构：

```json
{
  "record_type": "ces_metric",
  "source": "CES",
  "source_id": "provider-record-id",
  "event_time": "2026-11-18T08:00:00Z",
  "payload": {},
  "provider_record_id": "provider-record-id",
  "redaction_fields": []
}
```

离线夹具：

```text
backend/fixtures/readonly/provider-contract-v1.json
```

夹具明确写入 `fixture_only=true` 和 `live_verified=false`。测试断言的
`S1-readonly` 或标准化记录只证明代码边界，不代表采集到真实云数据。

## 6. 分页与错误归一化

每类来源支持各自的游标字段，但统一输出：

```python
ReadPage(
    records=(...),
    next_cursor=None,
    bytes_estimate=1234,
    provider_request_id="...",
    request_count=1,
)
```

归一化错误码：

| 条件 | 错误码 | 是否重试 |
| --- | --- | --- |
| `401/403` | `permission_denied` | 否 |
| `429` | `rate_limited` | 是，受重试预算限制 |
| `5xx` | `provider_unavailable` | 是，受重试预算限制 |
| 客户端超时 | `timeout` | 是，受重试预算限制 |
| 重复游标 | `pagination_cursor_repeated` | 否 |
| 非法 JSON / records 字段 | `malformed_response` | 否 |
| 单记录无法映射 | `malformed_record` | 否 |
| 超过响应字节上限 | `response_too_large` | 否 |

重试次数计入实际请求数；Transport 会把总请求预算和每页实际尝试数合并检查。
任一来源失败仍保留其他来源的有效记录，并由批次标记 `partial`；真实来源失败
不会回填 Mock 数据。

## 7. 脱敏和大小限制

- provider payload 在形成统一证据前经过统一敏感文本和字段值脱敏。
- 被改动的顶层字段写入 `redaction_fields`。
- provider 请求 ID 和错误文本限制长度，并移除授权值、密码、token 和 secret。
- `ReadHttpRequest`、`ReadHttpResponse` 的 `repr` 不显示 headers/body。
- `YUNMAI_REAL_READ_MAX_RESPONSE_BYTES` 默认 `262144`，同时传给外部执行器，
  使执行器能在物化响应体之前限制读取；客户端收到后再次检查实际字节数。
- 现有每来源总字节、记录数、页数和总请求数预算继续生效。

## 8. 客户端工厂

`ReadOnlyClientFactory()` 初始为空：

```python
factory = ReadOnlyClientFactory()
factory.build()  # {}
factory.build_client("ces_metric")
# ClientNotRegisteredError
```

只有显式调用 `register_provider_contracts()`，并提供外部
`ReadHttpExecutor`、`ReadCredentialProvider` 和非空凭据引用后，工厂才会构建
四类客户端。工厂本身不读取环境变量、不打开网络、不申请凭据，也不改动
`CapabilityManifest`。

因此“客户端代码存在”不会导致 S1 自动启用。S1 仍必须同时通过：

- 执行模式、只读/禁写、MaaS 关闭门禁。
- 授权引用、身份模式、凭据引用。
- 完整 allowlist 和查询预算。
- 四类 adapter、真实 identity resolver 和真实 Transport。

## 9. 验证

```powershell
python scripts\run_tests.py
python scripts\step08_contract.py
python scripts\build.py
```

第 8 步新增 14 项离线契约测试，覆盖 endpoint 固定性、凭据缺失、四类映射、
分页、429/5xx/超时、部分失败、脱敏、大小限制、重复游标、工厂默认关闭和
未注册阻断。

真实联网 smoke 尚未执行。前置材料和严格流程见
[受控 smoke runbook](step08-controlled-smoke-runbook.md)。
