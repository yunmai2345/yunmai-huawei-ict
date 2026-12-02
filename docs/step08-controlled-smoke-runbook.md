# 第 8 步：真实只读 smoke 受控 Runbook

## 1. 当前状态

状态：`NOT_AUTHORIZED / NOT_RUN`

当前账户余额为 0，未授权真实资源，未提供可用云凭据；因此禁止执行任何真实
CES/LTS/AOM/CTS smoke，也禁止连接 RDS/Redis、调用 MaaS、创建付费资源或执行
真实动作。

本 Runbook 只是联网前材料准备和执行顺序，不构成联网、费用或资源授权。

## 2. 执行角色

真实 smoke 开始前必须指定并在变更单中留名：

- 变更负责人：确认范围、时间窗和停止条件。
- 只读身份负责人：创建最小权限 OIDC principal 和短时凭据租约。
- 证据审计人：核对请求 ID、响应大小、脱敏和结果保真度。
- 费用确认人：确认账户余额和可能的查询费用。
- 安全审批人：确认网络出口、资源 allowlist 和数据处理边界。

执行人和审批人不能由同一个未复核身份自动兼任。

## 3. 联网前授权材料清单

以下材料必须全部齐备，缺一项即停止，不允许临时扩大范围：

1. 书面授权编号、批准人、执行人、起止时间和撤销方式。
2. 明确的华为云项目 ID、授权地域和账号归属；不要在聊天或普通文档中粘贴
   长期凭据。
3. CES、LTS、AOM、CTS 四类目标资源的完整 allowlist，包括 alias、资源 ID、
   必要属性与各自所属来源；先保存到本地
   `config/read-only-allowlist.local.json`，该文件不提交。
4. 只读身份模式、OIDC principal、Secret Manager 凭据引用和租约时长。
5. 每类服务所需的最小只读权限清单，以及可以证明写权限未授予的 IAM 证据。
6. 四个固定 endpoint 的出口 DNS/TLS/代理白名单；禁止使用请求中传入的任意
   host。
7. 服务 API 版本、实际路径、查询方法、分页字段、响应字段和错误码的在线
   核验记录；必须更新 `live_verified=true` 的独立证据，不能沿用离线夹具声明。
8. 单次时间窗口、页数、记录数、单响应字节、每来源字节、总请求、超时和
   重试上限；申请值不得超过默认安全上限时的书面理由和批准。
9. 账户余额、代金券、查询可能产生的费用、费用上限和停止阈值。
10. 告警接收人、审计日志保留位置、证据脱敏规则和数据保留期限。
11. 预期正常结果、允许的部分失败、必须立即停止的错误类型。
12. 明确确认 MaaS 关闭、真实写开关关闭、真实动作关闭、资源创建关闭。

## 4. 本地预演门禁

真实 smoke 前只执行本地离线检查：

```powershell
python scripts\run_tests.py
python scripts\step08_contract.py
python scripts\build.py
```

要求：

- 全部测试通过，构建状态 `passed`。
- 默认能力为 `S0-offline`，`network_read_enabled=false`。
- 默认客户端工厂 `registered_kinds=[]`。
- 离线夹具 `fixture_only=true`、`live_verified=false`。
- 真实云请求、MaaS、动作、资源和费用都记录为 0。

本地预演通过不等于真实 smoke 获准。

## 5. 启封条件

只有变更负责人、只读身份负责人、费用确认人和安全审批人共同给出书面确认后，
执行人才能：

1. 临时配置 `s1_readonly`。
2. 设置 `allow_real_reads=true`、`allow_real_writes=false`、
   `maas_enabled=false`。
3. 写入授权编号、真实身份模式和只读凭据引用，不写入明文 token。
4. 启用本地 allowlist 和最小请求预算。
5. 启动应用前确认 capability preflight 没有 blocker，并显示
   `S1-readonly`、`network_read_enabled=true`、`real_actions_enabled=false`。

任何 blocker、空注册表、身份不一致、凭据错误或 allowlist 不完整都必须失败
关闭。不得从 S1 静默回退到 S0，也不得用 Mock 结果补齐。

## 6. 分级 smoke 顺序

### Smoke 0：只读能力与身份

- 验证真实 principal 已认证、与配置身份模式一致、与凭据引用一致。
- 不发起四类证据请求。
- 保存 capability、身份类型、授权引用和 blocker 快照；不保存 token。

### Smoke 1：单来源、单请求

建议顺序：CES → LTS → AOM → CTS。

每次只请求一个来源和一个 allowlist alias，时间窗优先 5 分钟，页数 1，
总请求 1。每次请求后停止并核对：

- HTTP 状态与归一化错误码。
- provider request ID。
- 实际请求次数、响应字节和记录数。
- 是否出现额外重试。
- 证据是否已脱敏、是否明确标记 `real_readonly`。

### Smoke 2：四来源合并

- 先使用单页小窗口。
- 总请求不超过书面批准值。
- 任一来源失败时保持 `partial`，不得回填 Mock。
- 审核四个来源的状态、provider request ID 和总字节数。

### Smoke 3：分页

- 仅在 Smoke 2 通过且书面批准分页时执行。
- 检查游标变化、重复游标、页数、实际尝试数和 provider request ID 连续性。
- 重复游标、无上限分页或响应大小异常立即停止。

## 7. 立即停止条件

出现任一情况立即停止并恢复 `s0_offline` 配置：

- 余额或费用授权不足，或出现未批准费用。
- 身份不是批准 principal，凭据租约过期或要求扩大权限。
- 401/403、allowlist 不匹配、endpoint/redirect 偏离固定注册表。
- 连续 429、5xx、超时超过书面预算。
- 响应超过大小上限、JSON/字段结构不符、分页游标重复或无限续页。
- 返回原始密码、token、Authorization、AK/SK 或未脱敏业务敏感数据。
- 任何真实写请求、MaaS、资源创建或真实动作出现。
- 请求数量/时间窗口与批准不一致。

停止后不得自行重试扩大权限；记录请求 ID、错误码、时间和预算事实，交由变更
负责人和只读身份负责人决定下一步。

## 8. 完成后证据

真实 smoke 完成后另建 `evidence/step08-readonly-smoke-*.md` 和机器 JSON，
至少包括：

- 授权引用、执行时间、环境和 principal 类型，不含 secret。
- 四类接口与 API 契约版本、在线核验结果。
- 每来源请求数、实际尝试数、状态、记录数、字节数、provider request ID。
- 时间窗口和预算消耗。
- 脱敏字段计数和响应大小限制结果。
- 部分失败/空结果语义。
- 真实动作 0、MaaS 0、资源变更 0、实际费用。
- 停止/回滚结果与审计人签署。

只有真实外部响应、请求 ID 和授权证据齐全时，才能把结果称为真实云 smoke；
离线 provider 夹具和单元测试不得这样表述。
