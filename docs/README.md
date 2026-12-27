# VRstaff 文档

这里按初次了解、验证能力和参与开发三条路径组织文档。架构与不变量以仓库当前代码和测试为准，历史方案保存在 archive 中。

## 开始使用

- [本地与演示环境](quickstart.md)：依赖、启动、合成演示数据和降级条件。
- [架构说明](architecture.md)：四层边界、领域包与关键决策理由。
- [动作安全](../specs/safety-spec.md)与[权限规约](../specs/auth-permissions-spec.md)：审批、领域闸、联锁与数据范围。
- [工作台设计系统](workbench-design.md)：语义 token、页面模板与六域导航。

## 验证能力

- [评测与验证](evaluation.md)：动作守门、包黄金集、本体对照与独立评审套件的四套口径，以及只报不否决的指标。
- [质量闭环规约](../specs/agent-quality-loop-spec.md)：出口六检、注入端到端守卫、黄金集 v2 与独立评审套件的行为契约。
- [实施台账](baseline/slice1-implementation-status.md)：每个阶段已经实现什么、还有什么没有验证。
- [守卫台账](baseline/guard-ledger.md)：关键不变量及对应测试。
- [开源发布检查](release-checklist.md)：真实截图、链接、能力表述与社区入口。

尚未验证不等于通过。真实模型、向量检索和可选图谱查询各有自己的配置前提，相关报告必须保留运行环境和降级说明。

## 参与开发

- [贡献指南](../CONTRIBUTING.md)
- [安全策略](../SECURITY.md)
- [支持入口](../SUPPORT.md)
- [架构决策记录](adr/)
- [工程经验](lessons/)

## 教学与历史

L1–L5 渐进课程见 [LEARN.md](../LEARN.md)。已退役架构和旧版界面记录只保存在 [archive](archive/README.md)，不能作为当前实现依据。
