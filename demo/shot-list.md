# 演示视频与截图清单

## 已有静态截图

| 文件 | 画面 | 用途 |
| --- | --- | --- |
| `evidence/step06-cockpit-initial.png` | 初始驾驶舱、双场景、模拟横幅 | 开场与整体结构 |
| `evidence/step06-cockpit-resolved.png` | 正常闭环 `EXECUTED / VERIFIED / RESOLVED` | 正向恢复证明 |
| `evidence/step06-cockpit-rolled-back.png` | 残留异常 `ROLLED BACK` | 独立验证失败回滚证明 |
| `evidence/step06-cockpit-mobile.png` | `390 × 844` 移动端单列 | 响应式与可访问性 |
| `evidence/step03-console-initial.png` | 早期闭环控制台初始态 | 演进证据 |
| `evidence/step03-console-final.png` | 早期闭环最终态 | 演进证据 |

关联机器证据：

- `evidence/step06-ui-check.json`
- `evidence/step05-ui-check.json`
- `evidence/step03-demo-runs.json`
- `evidence/step03-demo-rollback.json`

## 建议录制截图

录制时按以下顺序补拍，文件名建议写到 `evidence/video/`：

| 序号 | 建议文件 | 内容 | 必须可见 |
| --- | --- | --- | --- |
| 01 | `01-ppt-cover.png` | PPT 封面 | 项目名、团队、日期 |
| 02 | `02-cockpit-initial.png` | 控制台首屏 | `SIMULATED DATA`、双场景 |
| 03 | `03-agents.png` | 六节点 Agent | 五类专家与主控 |
| 04 | `04-four-evidence.png` | 四类证据卡 | CES/LTS/AOM/CTS |
| 05 | `05-root-causes.png` | Top-3 根因 | 支持信号和反证 |
| 06 | `06-approval.png` | 独立审批 | 申请人与审批人不同 |
| 07 | `07-normal-resolved.png` | 正常恢复 | `VERIFIED`、`RESOLVED` |
| 08 | `08-residual-rollback.png` | 残留异常 | `ROLLED BACK` |
| 09 | `09-cost-safety.png` | 安全与成本信息 | 真实动作 0、MaaS 0、¥0 |
| 10 | `10-mobile.png` | 390×844 移动端 | 单列布局、无横向滚动 |

截图要求：

- 使用真实运行页面，不拼接、不伪造云控制台状态。
- 不出现浏览器账号头像、Cookie、内部 URL、真实资源 ID 或桌面路径。
- 保留顶部模拟横幅和底部安全状态条。
- 视频 1080p、30fps 即可；页面文字最小字号保持可读。

