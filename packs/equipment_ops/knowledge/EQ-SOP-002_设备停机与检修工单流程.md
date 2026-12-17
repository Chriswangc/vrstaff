# EQ-SOP-002 设备停机与检修工单流程

文档编号：EQ-SOP-002
版本：v1.0
适用范围：全部纳入 EAM 台账的生产设备

## 1. 工单发起

1.1 设备出现高温、高振动或泄漏等异常时，由诊断结论触发检修工单（`create_work_order`）。
1.2 检修工单类型包括：计划检修、故障检修、临时停机。
1.3 优先级分为 P1（紧急，立即处置）、P2（优先，4 小时内响应）、P3（普通，2 个工作日内响应）。

## 2. 审批与执行

2.1 停机检修（`shutdown_for_maintenance`）与工单创建属于外部动作，需经值班负责人审批。
2.2 审批通过后执行动作前，须重新核对设备当前状态与领域约束；等待审批期间设备状态可能发生变化。
2.3 动作执行后须进行执行后复核：比对设备实际状态与契约声明的期望后置条件。

## 3. 状态语义

3.1 设备状态包括：running（运行）、standby（备用）、fault（故障）、maintenance（检修中）、decommissioned（停用）。
3.2 合法转移：
- running → maintenance（停机检修）
- running → fault（故障）
- fault → maintenance（故障转检修）
- maintenance → standby（检修完成转备用）
- standby → running（启动）
- standby → maintenance（备用转检修）

## 4. 证据索引

- 工单与审批：EQ-SOP-002 §2
- 设备状态机：EQ-SOP-002 §3
