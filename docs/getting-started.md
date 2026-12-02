# 安装、运行与使用

## 环境要求

- Python `3.11+`；仓库已在 Python `3.14.6` 完成本地验收，容器基线为 Python `3.12`。
- 默认路径只使用 Python 标准库、SQLite 与内存缓存，无需 `pip install`。
- Windows 可使用 PowerShell；Linux/macOS 使用相同 Python 命令。
- 无头浏览器验收可选，要求 Microsoft Edge 和 DevTools 调试端口可用。

## 首次运行

在仓库根目录执行：

```powershell
python scripts\migrate.py --config config.example.yaml
python scripts\run_tests.py
python backend\main.py --config config.example.yaml
```

然后访问 <http://127.0.0.1:8080>。健康接口：

```powershell
Invoke-RestMethod http://127.0.0.1:8080/api/health | ConvertTo-Json -Depth 8
```

成功时 `status=healthy`，数据库和缓存均完成一次写后读探测，MaaS
`network_call=false`。

## 配置

默认配置为 [config.example.yaml](../config.example.yaml)。本地覆盖时：

```powershell
Copy-Item .env.example .env
```

`.env` 已被忽略，禁止提交。常用变量：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `YUNMAI_EXECUTION_MODE` | `s0_offline` | 仅默认离线模式可直接运行 |
| `YUNMAI_ALLOW_REAL_READS` | `false` | S0 必须为 false |
| `YUNMAI_ALLOW_REAL_WRITES` | `false` | 当前版本始终拒绝 |
| `YUNMAI_DB_DRIVER` | `sqlite` | 可选 `mysql`，需真实资源授权 |
| `YUNMAI_SQLITE_PATH` | `./data/yunmai.db` | 相对仓库根目录 |
| `YUNMAI_CACHE_DRIVER` | `memory` | 可选 `redis`，需真实资源授权 |
| `YUNMAI_MAAS_ENABLED` | `false` | 默认关闭 |

## 控制台演示

1. 打开控制台，确认顶部出现 `SIMULATED DATA`、`REAL ACTIONS 0`、`MaaS 0 calls`。
2. 选择 `app-release-regression` 或 `rds-slow-query`。
3. 点击“一键完成完整演示”，观察事件、六节点 Agent、四类证据、Top-3 根因、
   独立审批、dry-run、恢复与验证。
4. 将验证配置改为 `residual_anomaly` 重跑，展示独立验证失败和
   `ROLLED BACK`。
5. 切换 `390 × 844` 视口展示移动端单列布局。

## 命令行演示

两类故障正常闭环：

```powershell
python scripts\demo_recovery.py `
  --scenario both `
  --verification-profile normal `
  --output evidence\step03-demo-runs.json
```

残留异常回滚：

```powershell
python scripts\demo_recovery.py `
  --scenario rds-slow-query `
  --verification-profile residual_anomaly `
  --output evidence\step03-demo-rollback.json
```

重置和注入：

```powershell
python scripts\simulate_fault.py reset
python scripts\simulate_fault.py reset-and-inject --scenario rds-slow-query
```

## 常见问题

- `Yunmai startup blocked ... missing_versions=005`：先执行显式迁移，应用不会自动建表。
- `No module named pymysql/redis`：只有改用真实 MySQL/Redis 时才安装
  `requirements-real.txt`；默认离线路径不需要。
- Edge 路径不匹配：给 `scripts\headless_ui_check.py` 传入 `--edge`。
- 修改 `.env.example` 后测试失败：示例必须保持 S0、真实读写关闭和密钥为空。

