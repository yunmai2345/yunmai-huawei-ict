# Demo 材料

## 已纳入材料

- `yunmai-huawei-ict-promotion-cloud-20261124.pptx`：12 页云端验收版，
  已更新真实 Demo、RDS/Redis、87 项测试和剩余人工事项。
- `yunmai-huawei-ict-promotion-20261118.pptx`：原始 12 页宣传方案，保留用于对比。
- `云脉_华为ICT创新赛宣传方案_20261118.pptx`：原始中文文件名 PPT。
- `shot-list.md`：演示视频与截图清单。
- `recording-script.md`：3 分 30 秒录制脚本和口播稿。
- `../evidence/step05-*.png`、`step06-*.png`：桌面与移动端控制台截图。
- `../evidence/*ui-check.json`：无头 Edge 验收机器结果。
- `../evidence/cloud-deployment-cockpit-*.png`：真实华为云 Demo 验收截图。
- `../evidence/codearts/`：真实 CodeArts 平台留痕和脱敏截图。

## 推荐播放顺序

1. PPT 封面与业务问题。
2. 控制台初始状态和 `SIMULATED DATA` 横幅。
3. 应用发布回归场景：六 Agent、四类证据、Top-3 根因。
4. 独立审批、dry-run、模拟恢复和验证通过。
5. RDS 慢查询场景：残留异常导致独立验证失败并自动回滚。
6. 安全与成本边界：S0、真实动作 0、MaaS 0、费用 ¥0。
7. 结尾说明真实云能力为受控扩展，不是已发生的生产执行。

## 表述边界

录制和答辩中必须明确：

- CES/LTS/AOM/CTS 数据为本地合成数据。
- Endpoint 契约夹具不是真实在线 API 验证。
- Header 身份角色是测试桩，不是生产 IAM。
- 恢复动作只作用于模拟状态，不会重启真实容器、修改 RDS 或执行 SQL。
- CodeArts 客户端 UI 留痕仍为人工待办。

