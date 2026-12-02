# 数据模型

`init.sql` 用于华为云 RDS MySQL 8.0，`init_sqlite.sql` 用于零费用离线演示。两者均包含业务字段和 schema `005`；MySQL 使用外键、UTF-8、微秒时间与 JSON 类型，SQLite 使用约束等价的本地类型。

## 故障闭环

1. `incidents` 保存事件主记录和乐观版本号。
2. `incident_events` 是不可由业务接口修改的审计时间线。
3. `diagnoses` 保存 Agent 的假设、置信度与观测摘要。
4. `evidence` 保存脱敏证据摘要与 SHA-256 校验和；大对象不得直接塞入 RDS，应写入受控 OBS，并以 URI/清单记录引用。
5. `approvals` 要求变更单、申请人、审批人、到期时间和决策备注。
6. `recoveries` 只接受已批准审批，并以 `idempotency_key` 唯一约束防止重复变更。
7. `health_probes` 仅用于写后读再删除的短事务健康探测。

## 第 2 步诊断数据

1. `simulation_injections` 保存离线模拟批次、变更锚点和清洗计数。
2. `simulation_telemetry` 保存清洗后的 CES/LTS/AOM/CTS 记录、来源编号和 SHA-256。
3. `diagnostic_runs` 保存诊断状态、变更前后窗口、标准根因、置信度和完整结果摘要。
4. `diagnostic_alerts` 保存按稳定指纹聚合后的告警、出现时段、次数和缓存去重结果。
5. `diagnostic_evidence` 保存 CES/LTS/AOM/CTS 四类脱敏证据及校验和。

## 第 3 步处置与演练数据

1. `remediation_plans` 保存诊断到处置的关联、离线 Agent 评估、影响范围、模拟动作、回滚方法、验证门槛、申请人与审批关联。一个 `diagnostic_run_id` 只生成一个处置方案。
2. `recovery_drills` 保存 dry-run/模拟执行状态、执行人、请求摘要、幂等键、演练前后模拟快照、合成指标、回滚结果和独立验证矩阵。
3. `incidents.status` 使用显式生命周期；`incident_events` 为每次状态转换、审批、复核、证据固化和恢复结果追加审计事件。
4. `approvals.status` 包含 `pending / approved / rejected / expired`；申请人、审批人和执行人保持职责分离。
5. `recovery_drills.idempotency_key` 唯一，数据库约束是缓存幂等占位之后的最终保护。

`schema_versions` 第 3 步使用版本 `003`，第 6 步使用版本 `004`，第 7 步使用版本 `005`。模拟重置只删除第 2 步模拟/诊断表，不删除事件、诊断、审批、处置、演练和通用证据集合记录，避免丢失审计事实。

## 全新环境初始化

SQLite：

```powershell
python scripts\migrate.py --config config.example.yaml
```

MySQL：先由数据库管理员在专用空 schema 中执行 `init.sql`，再使用应用配置执行显式迁移。迁移脚本会补齐旧版 `004` 表缺少的 `005` 列，并在已完整初始化的新环境上执行幂等校验：

```text
mysql --host <rds-private-host> --user <migration-user> -p <db> < db/init.sql
python scripts/migrate.py --config config.example.yaml
```

应用启动只校验 schema，不自动执行 DDL。真实 RDS 密码必须由 Secret 注入，不能写入 SQL、配置示例、命令行历史或提交包。

更完整的字段与状态说明见 [诊断闭环与受控恢复](../docs/remediation-and-recovery.md)。

## 第 6 步证据契约与迁移

1. schema `004` 新增 `evidence_collections` 和 `evidence_collection_records`，保存来源无关的标准化证据批次、来源类型、数据保真度、调用次数、费用事实和 SHA-256。
2. 表结构不会在应用启动时自动修改。首次运行和升级必须执行 `python scripts\migrate.py`。
3. 应用启动只执行 `validate_schema()`，校验 schema 版本、关键表和关键字段；缺失时拒绝启动。
4. 当前唯一默认 Transport 是 `OfflineMockTransport`，写入两张表的仍是 `offline_synthetic` 数据。

## 第 7 步只读证据协议

1. schema `005` 为证据集合增加授权引用、请求人、策略快照、窗口、来源结果和部分失败状态。
2. 证据记录增加 provider record ID、检索时间、归一化校验和、脱敏字段与截断标记。
3. 已有 `004` 表通过显式迁移增量补列，不需要删除业务记录。
4. 真实只读 Transport 默认不注册；未注册时 S1 启动阻断。
5. 部分失败会保存逐来源错误码与脱敏信息，不使用 Mock 补齐。

## RDS 上线前检查

- 由数据库管理员在专用 schema 执行 `init.sql`，应用账户只授予 DML 与必要序列权限，不授予 DDL。
- 将应用安全组加入 RDS 白名单；私网访问，不开放公网地址。
- 建议开启自动备份、错误日志、慢 SQL 与审计日志；保存期限按竞赛预算和合规要求确定。
- 恢复动作仍由受控执行器完成，本表只记录审批和结果，不把凭据写入数据库。

